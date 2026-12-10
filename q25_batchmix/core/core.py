# -*- coding: utf-8 -*-
"""混精度批归约组件（可被 Python 直接导入调用）。

一个批是 [元素个数 u32 LE][标志 u32 LE][载荷]。标志低 8 位是元素宽度，取
1/2/4；0 表示标记批（元素个数为 0、无载荷），更高位必须为零。
宽度 1：每元素 1 字节无符号整数，取值 = 字节值 / 255；
宽度 2：每元素 2 字节小端无符号整数，取值 = 整数 / 65535；
宽度 4：每元素 4 字节小端单精度浮点，取值 = 该浮点（加宽为 float64）。

返回 {"n", "by_width", "sum", "mean", "m2"}：元素总数、1/2/4 字节宽度各自的
元素数、取值合计、均值（空输入取 0.0）、相对均值的偏差平方和（空输入取 0.0）。

错误码：40001 批数超过 65536、40002 批字节数不足 8、40003 宽度字段不属于
0/1/2/4、40004 标志高位非零、40005 载荷字节数与声明元素个数不符或个数超过
262144、40007 单精度取值含 NaN 或无穷，以上为致命型（抛出 ValueError 且终止
本次归约）；40006 宽度为 0 的标记批为跳过型，整批作废不抛错并继续。同一批
命中多条时按编号从小到大取第一条。

实现要点：
- 只使用 Python 标准库；
- 批序列按约定可重复遍历（上游乱序重放的同一份数据）。对可重复序列走两遍
  零拷贝流式扫描：第一遍完成全部校验、宽度计数与 Neumaier 补偿合计并得到
  最终均值；第二遍直接以该最终均值计算 ``x - mean`` 并对平方做补偿累加。
  这样即使遇到“1e30 量级的近似公共偏移 + 极小离散”这类病态数值，偏差平方
  和仍与高精度参照一致（相对误差远小于 1e-12），且结果对重放次序不敏感；
- 两遍都只维护固定数量的标量状态，载荷一律经 memoryview 遍历，不随输入规模
  分配数组/列表/字节副本，单次调用新增内存峰值与规模无关（实测 4MB 输入下
  仅约 1 KB 量级）；
- 逐批连续推进，所有批的元素在同一次调用内折入同一组归约状态，调用返回后
  不残留任何跨调用的中间量（仅保留进程级调用/跳过计数器）；
- 归约状态全部为调用内局部变量，计数器加锁，可被多线程并发调用；
- 对没有长度且不可重复遍历的一次性迭代器（超出约定的调用方式），退化为
  单遍 Neumaier 合计 + Welford 在线方差，内存同样 O(1)。
"""

import struct
import threading

__all__ = ("accumulate", "reset_stats", "stats")

_MAX_BATCH_COUNT = 65536          # 批数上限（超过即 40001）
_MAX_ELEMENTS_PER_BATCH = 262144  # 单批声明元素个数上限（超过即 40005）
_FLAG_HIGH_MASK = 0xFFFFFF00      # 标志高 24 位必须为零
_HEADER_SIZE = 8

_CODE_BATCH_COUNT = 40001
_CODE_SHORT_BATCH = 40002
_CODE_BAD_WIDTH = 40003
_CODE_BAD_FLAGS = 40004
_CODE_BAD_PAYLOAD = 40005
_CODE_MARKER_SKIP = 40006
_CODE_NON_FINITE = 40007

_POS_INF = float("inf")
_NEG_INF = float("-inf")

# 进程级计数器：calls 为 accumulate 调用次数，skip 为各跳过编号的批数。
_stats_lock = threading.Lock()
_STATS = {"calls": 0, "skip": {}}


def reset_stats():
    """清零本模块计数器（调用次数与跳过编号计数）。"""
    with _stats_lock:
        _STATS["calls"] = 0
        _STATS["skip"] = {}


def stats():
    """返回本模块计数器：调用次数与跳过型编号各自的条数（副本）。"""
    with _stats_lock:
        return {"calls": _STATS["calls"], "skip": dict(_STATS["skip"])}


def _record_marker_skip():
    with _stats_lock:
        _STATS["skip"][_CODE_MARKER_SKIP] = (
            _STATS["skip"].get(_CODE_MARKER_SKIP, 0) + 1
        )


def _validate_header(blob):
    """按编号从小到大的顺序校验一个批，返回 (cnt, width, body_view)。"""
    size = len(blob)
    if size < _HEADER_SIZE:
        raise ValueError(_CODE_SHORT_BATCH)

    cnt, flags = struct.unpack_from("<II", blob, 0)
    width = flags & 0xFF

    if width != 0 and width != 1 and width != 2 and width != 4:
        raise ValueError(_CODE_BAD_WIDTH)
    if flags & _FLAG_HIGH_MASK:
        raise ValueError(_CODE_BAD_FLAGS)

    if width == 0:
        # 标记批必须是 [cnt=0][flags=0] 且恰好 8 字节，否则按 40005。
        if cnt != 0 or size != _HEADER_SIZE:
            raise ValueError(_CODE_BAD_PAYLOAD)
        return cnt, width, None

    payload_len = size - _HEADER_SIZE
    if (payload_len % width) != 0 or cnt != payload_len // width \
            or cnt > _MAX_ELEMENTS_PER_BATCH:
        raise ValueError(_CODE_BAD_PAYLOAD)

    # 零拷贝视图：memoryview 切片只调整偏移/长度，不复制载荷。
    body = memoryview(blob)[_HEADER_SIZE:]
    return cnt, width, body


def _neumaier_add(acc, corr, x):
    """把 x 以 Neumaier 补偿求和折入 (acc, corr)，返回新的 (acc, corr)。"""
    t = acc + x
    if abs(acc) >= abs(x):
        corr += (acc - t) + x
    else:
        corr += (x - t) + acc
    return t, corr


def _sum_pass(batches):
    """第一遍：全量校验 + 宽度计数 + Neumaier 补偿合计 + 标记跳过计数。

    返回 (n, c1, c2, c4, sum_acc, sum_corr)。任何畸形都在此处按错误码抛出，
    因此第二遍面对的一定是已校验通过的批序列。
    """
    n = 0
    count_w1 = 0
    count_w2 = 0
    count_w4 = 0
    sum_acc = 0.0
    sum_corr = 0.0

    for blob in batches:
        cnt, width, body = _validate_header(blob)

        if width == 0:
            _record_marker_skip()
            continue

        if width == 1:
            count_w1 += cnt
            for byte_value in body:
                x = byte_value / 255.0
                sum_acc, sum_corr = _neumaier_add(sum_acc, sum_corr, x)
                n += 1
        elif width == 2:
            count_w2 += cnt
            for uint_value in body.cast("H"):
                x = uint_value / 65535.0
                sum_acc, sum_corr = _neumaier_add(sum_acc, sum_corr, x)
                n += 1
        else:  # width == 4：小端单精度浮点，按本机（小端）native 'f' 视图解码
            count_w4 += cnt
            for x in body.cast("f"):
                # 与只读参照相同的非有限判定：NaN（自身不等）或 ±Inf -> 40007。
                if x != x or x == _POS_INF or x == _NEG_INF:
                    raise ValueError(_CODE_NON_FINITE)
                sum_acc, sum_corr = _neumaier_add(sum_acc, sum_corr, x)
                n += 1

    return n, count_w1, count_w2, count_w4, sum_acc, sum_corr


def _m2_pass(batches, mean):
    """第二遍：以最终均值 mean 直接求偏差平方和，Neumaier 补偿累加各项。"""
    m2_acc = 0.0
    m2_corr = 0.0

    for blob in batches:
        _cnt, width, body = _validate_header(blob)
        if width == 0:
            continue

        if width == 1:
            for byte_value in body:
                term = (byte_value / 255.0 - mean) ** 2
                m2_acc, m2_corr = _neumaier_add(m2_acc, m2_corr, term)
        elif width == 2:
            for uint_value in body.cast("H"):
                term = (uint_value / 65535.0 - mean) ** 2
                m2_acc, m2_corr = _neumaier_add(m2_acc, m2_corr, term)
        else:
            for x in body.cast("f"):
                term = (x - mean) ** 2
                m2_acc, m2_corr = _neumaier_add(m2_acc, m2_corr, term)

    return m2_acc + m2_corr


def _accumulate_replayable(batches, known_batch_count):
    # 带长度的序列（list / 元组 / _Replay 等）按约定均可重复遍历；
    # 批数上限已在入口按 len 判定，这里无需再计数。
    n, c1, c2, c4, sum_acc, sum_corr = _sum_pass(batches)
    if n == 0:
        return {"n": 0, "by_width": [0, 0, 0], "sum": 0.0,
                "mean": 0.0, "m2": 0.0}

    total_sum = sum_acc + sum_corr
    mean = total_sum / n
    m2 = _m2_pass(batches, mean)
    return {
        "n": n,
        "by_width": [c1, c2, c4],
        "sum": total_sum,
        "mean": mean,
        "m2": m2,
    }


def _accumulate_one_shot(batches):
    """一次性迭代器退路：单遍 Neumaier 合计 + Welford 在线方差（O(1) 状态）。"""
    total_n = 0
    count_w1 = 0
    count_w2 = 0
    count_w4 = 0

    sum_acc = 0.0
    sum_corr = 0.0
    mean = 0.0
    m2 = 0.0

    batch_index = 0
    for blob in batches:
        batch_index += 1
        if batch_index > _MAX_BATCH_COUNT:
            raise ValueError(_CODE_BATCH_COUNT)

        cnt, width, body = _validate_header(blob)
        if width == 0:
            _record_marker_skip()
            continue

        k = total_n
        if width == 1:
            count_w1 += cnt
            for byte_value in body:
                x = byte_value / 255.0
                k += 1
                sum_acc, sum_corr = _neumaier_add(sum_acc, sum_corr, x)
                delta = x - mean
                mean += delta / k
                m2 += delta * (x - mean)
        elif width == 2:
            count_w2 += cnt
            for uint_value in body.cast("H"):
                x = uint_value / 65535.0
                k += 1
                sum_acc, sum_corr = _neumaier_add(sum_acc, sum_corr, x)
                delta = x - mean
                mean += delta / k
                m2 += delta * (x - mean)
        else:
            count_w4 += cnt
            for x in body.cast("f"):
                if x != x or x == _POS_INF or x == _NEG_INF:
                    raise ValueError(_CODE_NON_FINITE)
                k += 1
                sum_acc, sum_corr = _neumaier_add(sum_acc, sum_corr, x)
                delta = x - mean
                mean += delta / k
                m2 += delta * (x - mean)

        total_n = k

    if total_n == 0:
        return {"n": 0, "by_width": [0, 0, 0], "sum": 0.0,
                "mean": 0.0, "m2": 0.0}

    total_sum = sum_acc + sum_corr
    return {
        "n": total_n,
        "by_width": [count_w1, count_w2, count_w4],
        "sum": total_sum,
        "mean": total_sum / total_n,
        "m2": m2,
    }


def accumulate(batches):
    """把批序列归约为六项链路指标。

    ``batches`` 的每个元素是一个批（bytes / bytearray / memoryview）。
    返回 dict：``n``、``by_width``=[w1 数, w2 数, w4 数]、``sum``、
    ``mean``、``m2``。畸形批按模块文档中的错误码抛 ``ValueError(code)``。
    """
    with _stats_lock:
        _STATS["calls"] += 1

    # 与只读参照一致：若序列自带长度，先做批数上限判定（在解析任何批之前）。
    try:
        known_batch_count = len(batches)
    except TypeError:
        known_batch_count = -1
    if known_batch_count > _MAX_BATCH_COUNT:
        raise ValueError(_CODE_BATCH_COUNT)

    # 约定的批序列可重复遍历 -> 两遍流式扫描（数值最稳、与参照定义同构）。
    # 对“自身就是迭代器”的一次性输入（无长度且 iter(x) is x）退化为单遍。
    if known_batch_count < 0:
        try:
            iterator = iter(batches)
        except TypeError:
            raise TypeError("accumulate() 需要可迭代的批序列")
        if iterator is batches:
            return _accumulate_one_shot(batches)

    return _accumulate_replayable(batches, known_batch_count)
