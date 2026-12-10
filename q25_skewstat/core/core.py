
"""分片统计汇总（现象：分片号与档位在边界那一格时时此时彼，八档计数与分片合计对不上）。

一条样本是 12 字节：[分片号 u16 LE][档码 u8][标志 u8][取值 f64 LE]。
分片号 0..63 为有效分片，档码 0..7 对应八个统计档，标志 0 为正常样本。
返回 {"samples", "shards", "bins", "total", "max_shard", "digest"}：计入样本数、
触达分片数、八档计数（长度 8 的列表）、取值合计、单分片最大合计（没有样本时
取 0.0）、各分片计数的 crc32 异或。
错误码：40001 档码大于 7、40002 标志位大于 2、40003 取值含 NaN 或无穷、
40004 分片号小于上一条计入样本的分片号，以上为致命型；40005 标志为 1 的标记
样本、40006 标志为 2 的补位样本、40007 分片号不小于 64 为跳过型，整条丢弃并
继续。同一条样本命中多条时按编号从小到大取第一条；尾部残字节直接丢弃。

实现要点：
- rollup 只持有 O(64) 的固定状态（八档计数 + 64 个分片的计数/补偿求和），
  不缓存任何样本，任意粒度切分、乱序... 注意：流内分片号必须不降序（契约），
  切分本身只改变字节边界，不改变记录顺序。
- 跨片段只保留至多 11 字节的半条样本（carry），下一片到达时拼成当前一条；
  输入是单个大片段时零拷贝直接在原缓冲上按 12 字节推进。
- 合计采用 Neumaier 补偿求和（全局 + 每分片各一份），在病态抵消数值下与
  math.fsum 高精度参照的相对差远小于 1e-12。
- 每次调用的统计状态全部在栈上；模块级 _STATS 只累计调用次数与跳过条数，
  带锁更新，保证八线程并发调用结果互不影响。
"""

import math
import struct
import threading
import zlib
from array import array

_BANDS = 8
_SHARDS = 64
_REC_SIZE = 12

# 预编译解包器，避免每条样本重复解析格式串。
_UNPACK_DOUBLE = struct.Struct("<d").unpack_from
_PACK_SHARD_COUNT = struct.Struct("<HI").pack

_INF = math.inf
_NEG_INF = -math.inf
_U32_MASK = 0xFFFFFFFF

# 错误编号（与只读参照、check.py 完全一致）。
E_BAND = 40001
E_FLAG = 40002
E_VALUE = 40003
E_SHARD_ROLLBACK = 40004
E_MARKER = 40005
E_PADDING = 40006
E_SHARD_RANGE = 40007

_STATS = {"calls": 0, "skip": {}}
_STATS_LOCK = threading.Lock()


def reset_stats():
    """清空模块计数器：调用次数与各跳过型编号的条数。"""
    with _STATS_LOCK:
        _STATS["calls"] = 0
        _STATS["skip"] = {}


def stats():
    """返回本模块计数器：调用次数与跳过型编号各自的条数（副本）。"""
    with _STATS_LOCK:
        snapshot = dict(_STATS)
        snapshot["skip"] = dict(_STATS["skip"])
    return snapshot


def _count_skip(code):
    with _STATS_LOCK:
        skip = _STATS["skip"]
        skip[code] = skip.get(code, 0) + 1


def rollup(chunks):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。

    按片段连续推进；跨片段只留当前不足一条的残字节。致命畸形抛
    ValueError(错误编号)；跳过型整条丢弃并在模块 stats 中计数，随后继续。
    """
    with _STATS_LOCK:
        _STATS["calls"] += 1

    # ---- 固定规模状态：与样本数、片段数无关 ----
    bins = [0] * _BANDS
    shard_count = array("I", [0]) * _SHARDS
    shard_sum = array("d", [0.0]) * _SHARDS   # 每分片 Neumaier 主和
    shard_corr = array("d", [0.0]) * _SHARDS  # 每分片补偿项

    total = 0.0       # 全局 Neumaier 主和
    total_corr = 0.0  # 全局补偿项
    last_shard = -1   # 上一条【计入】样本的分片号；跳过样本不推进时间线
    samples = 0

    # 跨片段残留的半条样本（长度恒 < 12）。
    carry = bytearray()

    def accept(buf, off):
        """处理 buf[off:off+12] 一条完整样本；致命畸形直接抛出。"""
        nonlocal total, total_corr, last_shard, samples

        band = buf[off + 2]
        if band >= _BANDS:
            raise ValueError(E_BAND)

        flag = buf[off + 3]
        if flag > 2:
            raise ValueError(E_FLAG)

        value = _UNPACK_DOUBLE(buf, off + 4)[0]
        if value != value or value == _INF or value == _NEG_INF:
            raise ValueError(E_VALUE)

        shard = buf[off] | (buf[off + 1] << 8)
        if shard < last_shard:
            raise ValueError(E_SHARD_ROLLBACK)

        # 命中多条时按错误编号从小到大：40004 已在上面判定，
        # 随后依次是 40005 标记、40006 补位、40007 越界分片。
        if flag == 1:
            _count_skip(E_MARKER)
            return
        if flag == 2:
            _count_skip(E_PADDING)
            return
        if shard >= _SHARDS:
            _count_skip(E_SHARD_RANGE)
            return

        # ---- 计入：推进分片时间线与全部六项统计的原料 ----
        last_shard = shard
        samples += 1
        bins[band] += 1
        shard_count[shard] += 1

        # 每分片 Neumaier 补偿求和（病态抵消下仍保持高精度）。
        s = shard_sum[shard]
        c = shard_corr[shard]
        t = s + value
        if abs(s) >= abs(value):
            c = c + (s - t) + value
        else:
            c = c + (value - t) + s
        shard_sum[shard] = t
        shard_corr[shard] = c

        # 全局 Neumaier 补偿求和。
        tg = total + value
        if abs(total) >= abs(value):
            total_corr = total_corr + (total - tg) + value
        else:
            total_corr = total_corr + (value - tg) + total
        total = tg

    for chunk in chunks:
        if not chunk:
            continue
        chunk_len = len(chunk)
        pos = 0

        if carry:
            need = _REC_SIZE - len(carry)
            if chunk_len < need:
                # 本片还不足以补齐当前一条：整体并入 carry，继续等下一片。
                carry.extend(chunk)
                continue
            # 用 carry（至多 11 字节）+ 本片前 need 字节拼成当前一条。
            record = bytearray(carry)
            record.extend(chunk[:need])
            carry.clear()
            accept(record, 0)
            pos = need

        # 本片剩余部分按 12 字节定长连续推进（大片段零拷贝）。
        while pos + _REC_SIZE <= chunk_len:
            accept(chunk, pos)
            pos += _REC_SIZE

        # 本片尾部不足 12 字节的残字节留到下一片；流结束时按约定丢弃。
        tail_len = chunk_len - pos
        if tail_len:
            carry.extend(chunk[pos:])

    # ---- 汇总分片摘要：触达数、crc32 异或 digest、单分片最大合计 ----
    digest = 0
    shards = 0
    best = None
    for shard in range(_SHARDS):
        count = shard_count[shard]
        if count == 0:
            continue
        shards += 1
        digest ^= zlib.crc32(_PACK_SHARD_COUNT(shard, count))
        shard_total = shard_sum[shard] + shard_corr[shard]
        if best is None or shard_total > best:
            best = shard_total

    return {
        "samples": samples,
        "shards": shards,
        "bins": bins,
        "total": total + total_corr,
        "max_shard": 0.0 if best is None else best,
        "digest": digest & _U32_MASK,
    }
