"""分片去重连接（现象：分块各连一遍再相加就与整体对不上，重复轮次把合计算重了）。

一条记录是 16 字节：[分片号 u16 LE][轮次 u32 LE][标志 u16 LE][取值 f64 LE]。
分片号 0..51 为有效分片，52..63 为保留分片段；标志 0 为正常记录，1 为墓碑记录。
同一分片会带着不同轮次重复上报，同一分片内轮次互不相同；每个分片只认轮次最大
的那一条作为该分片的局部合计，两侧按分片相乘后跨分片求和。

输入是两侧各自的字节片段序列（任意切分，切点可落在 16 字节记录中间）。
本实现按字节流顺序吞入片段，用至多 15 字节的进位缓冲跨片段拼出完整记录，
片段之间不残留半条记录；所有聚合状态都是固定 52 槽的紧凑定长数组，
内存只与分片数有关，与记录数/切块数无关。重放次序只影响记录到达顺序，
而每个分片始终保留严格最大轮次对应的取值（同轮次先到者胜，与只读参照一致），
故结果与切分方式和重放次序无关。

返回 {"shards", "total", "dropped", "deepest", "digest"}：命中分片数、乘积合计
（math.fsum 精确归约，与第二条参照逐位一致）、被覆盖条数（两侧合计，
每分片计 count-1）、单分片最大覆盖次数（max(count-1)）、各命中分片与两侧
最大轮次打包后 crc32 的异或。

错误码：40001 单侧完整记录槽数超过 262144、40002 取值含 NaN 或无穷、
40003 标志位大于 1、40004 分片号不小于 64，以上为致命型，抛 ValueError(code)
并终止本次调用；40005 分片号落在 52..63 的保留分片段、40006 墓碑记录、
40007 尾部残字节为跳过型，整条丢弃并继续，计数汇入 stats()["skip"]。
同一条记录命中多条时按编号从小到大取第一条（扫描顺序即
40002→40003→40004→40005→40006，槽数上限 40001 在每个槽位解码前判定）。
"""

import array
import math
import struct
import threading
import zlib
from fractions import Fraction

_SHARDS = 64          # 分片号空间 0..63
_VALID = 52           # 有效分片 0..51，52..63 为保留分片段
_LIMIT = 262144       # 单侧完整记录槽数上限（超过即 40001）
_MASK32 = 0xFFFFFFFF

_REC = struct.Struct("<HIHd")   # 16 字节记录：shard u16 / round u32 / flag u16 / value f64
_PACK = struct.Struct("<HII")   # 摘要打包：shard u16 / left round u32 / right round u32
_REC_SIZE = _REC.size          # 16
_INF = float("inf")
_NINF = float("-inf")

# 模块级统计：reset_stats 清零，stats 返回副本。锁保护多线程并发调用下的计数。
_STATS_LOCK = threading.Lock()
_STATS = {"calls": 0, "skip": {}}


def reset_stats():
    """清零调用次数与跳过计数。"""
    with _STATS_LOCK:
        _STATS["calls"] = 0
        _STATS["skip"] = {}


def stats():
    """返回本模块计数器：调用次数与跳过型编号各自的条数（副本）。"""
    with _STATS_LOCK:
        d = dict(_STATS)
        d["skip"] = dict(_STATS["skip"])
    return d


def _new_side_state():
    """每侧一份定长紧凑状态：计数 / 最大轮次 / 最大轮次对应取值，各 52 槽。"""
    return (
        array.array("I", [0]) * _VALID,   # 有效正常记录条数（同时表示分片是否出现）
        array.array("I", [0]) * _VALID,   # 已见最大轮次
        array.array("d", [0.0]) * _VALID,  # 最大轮次那条记录的取值
    )


def _apply_record(buf, o, cnt, best_rnd, best_val, skip):
    """解码并裁决一条位于 buf[o:o+16] 的完整记录，就地更新单侧状态。

    致命畸形抛 ValueError(错误码)；跳过型畸形累加 skip 后返回。
    校验顺序与两条参照一致：数值 → 标志 → 分片号 → 保留段 → 墓碑。
    """
    shard, rnd, flag, val = _REC.unpack_from(buf, o)

    # 40002：NaN（自身不等）或 ±无穷
    if val != val or val == _INF or val == _NINF:
        raise ValueError(40002)

    # 40003：标志位大于 1（0 正常，1 墓碑）
    if flag > 1:
        raise ValueError(40003)

    # 40004：分片号超出 0..63 空间
    if shard >= _SHARDS:
        raise ValueError(40004)

    # 40005：保留分片段 52..63，整条跳过
    if shard >= _VALID:
        skip[40005] = skip.get(40005, 0) + 1
        return

    # 40006：墓碑记录，整条跳过（不参与轮次/取值/计数）
    if flag:
        skip[40006] = skip.get(40006, 0) + 1
        return

    # 正常记录：计数 +1；仅当轮次严格更大时覆盖局部合计（同轮次先到者胜）。
    c = cnt[shard]
    if c == 0 or rnd > best_rnd[shard]:
        best_rnd[shard] = rnd
        best_val[shard] = val
    cnt[shard] = c + 1


def _scan(chunks, cnt, best_rnd, best_val, skip):
    """顺序吞入一侧的全部片段，跨片段拼接记录，更新定长状态与跳过计数。

    进位 carry 始终是上一片段末尾不足 16 字节的残段（0..15 字节）；
    任何切块方式下解析出的记录序列都与 b"".join(chunks) 后逐条扫描完全一致。
    """
    carry = b""
    slots = 0

    for chunk in chunks:
        if carry:
            need = _REC_SIZE - len(carry)
            if len(chunk) < need:
                # 连本片段都凑不齐一条记录：全部留作进位（合计仍 < 16 字节）。
                carry = bytes(carry) + bytes(chunk)
                continue

            # 进位 + 本片段前 need 字节恰好拼成一条跨边界记录。
            slots += 1
            if slots > _LIMIT:
                raise ValueError(40001)
            head = bytes(carry) + bytes(chunk[:need])
            _apply_record(head, 0, cnt, best_rnd, best_val, skip)
            start = need
        else:
            start = 0

        length = len(chunk)
        rem = (length - start) % _REC_SIZE
        stop = length - rem

        # 片段内从 start 开始的若干条对齐记录（热路径：单次 C 结构解包）。
        for o in range(start, stop, _REC_SIZE):
            slots += 1
            if slots > _LIMIT:
                raise ValueError(40001)
            _apply_record(chunk, o, cnt, best_rnd, best_val, skip)

        # 片段末尾不足一条的残字节留到下一片段；无残字节则清空进位。
        if rem:
            carry = bytes(chunk[stop:])
        else:
            carry = b""

    # 40007：所有片段吞完后仍有尾部残字节（每侧至多计一次）。
    if carry:
        skip[40007] = skip.get(40007, 0) + 1


def _exact_total(l_val, r_val, l_cnt, r_cnt):
    """与只读参照同法：把胜出浮点视作精确有理数，逐分片相乘后精确求和再转 float。"""
    acc = Fraction(0)
    for k in range(_VALID):
        if l_cnt[k] and r_cnt[k]:
            acc += Fraction(l_val[k]) * Fraction(r_val[k])
    return float(acc)


def join(left_chunks, right_chunks):
    """吞入两侧片段序列，返回五项结果字典（详见模块文档）。

    本调用不持有跨调用状态：聚合状态全部是调用内局部对象，因此多线程并发
    调用彼此独立、结果一致；模块级统计仅在成功完成后加锁合并。
    致命畸形抛 ValueError(code) 时本次调用不更新统计，模块入口状态不受影响，
    坏输入之后可立即继续调用。
    """
    skip = {}
    l_cnt, l_rnd, l_val = _new_side_state()
    r_cnt, r_rnd, r_val = _new_side_state()

    _scan(left_chunks, l_cnt, l_rnd, l_val, skip)
    _scan(right_chunks, r_cnt, r_rnd, r_val, skip)

    shards = 0
    dropped = 0
    deepest = 0
    digest = 0

    # 第一遍：按分片号 0..51 升序（与只读参照 sorted(并集) 同序）累计五项标量
    # 中的计数与摘要；状态全在定长数组里，不产生随记录数增长的对象。
    for k in range(_VALID):
        a = l_cnt[k]
        b = r_cnt[k]
        if a > 1:
            dropped += a - 1
            covered = a - 1
            if covered > deepest:
                deepest = covered
        if b > 1:
            dropped += b - 1
            covered = b - 1
            if covered > deepest:
                deepest = covered
        if not a or not b:
            continue
        shards += 1
        digest ^= zlib.crc32(_PACK.pack(k, l_rnd[k] & _MASK32,
                                       r_rnd[k] & _MASK32))

    # 第二遍：乘积序列交给 math.fsum 做精确归约。正常语料下它与第二条参照
    # check.exact 的 fsum(乘积列表) 逐项逐位一致（同序、同 IEEE 乘积）。
    def _products():
        for k in range(_VALID):
            if l_cnt[k] and r_cnt[k]:
                yield l_val[k] * r_val[k]

    try:
        total = math.fsum(_products())
    except ValueError:
        # 病态尺度下不同分片的浮点乘积可能分别溢出成 +inf/-inf，fsum 会因
        # “-inf + inf” 抛错。此时退回与只读参照相同的 Fraction 精确有理数
        # 求和（输入浮点按其精确二进制值参与），再一次性转 float，保证
        # 病态数值与高精度参照的相对差仍在 1e-12 内。
        total = _exact_total(l_val, r_val, l_cnt, r_cnt)

    result = {
        "shards": shards,
        "total": total,
        "dropped": dropped,
        "deepest": deepest,
        "digest": digest & _MASK32,
    }

    with _STATS_LOCK:
        _STATS["calls"] += 1
        stat_skip = _STATS["skip"]
        for code, n in skip.items():
            stat_skip[code] = stat_skip.get(code, 0) + n

    return result
