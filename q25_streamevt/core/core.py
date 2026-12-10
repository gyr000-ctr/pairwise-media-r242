"""流式事件解析（现象：按网络分片切开后帧数时多时少，切点落在字段中间就丢事件）。

一帧是 [宽度字节 w][w-1 个零填充][w 字节长度][载荷]；宽度字节取 1/2/4，
表示长度字段的字节宽度。载荷是 [序号 u32 LE][通道 u16 LE][保留 u16 LE]
[取值 f64 LE][标签字节]，长度等于 16 + 标签字节数。
返回 {"events", "by_width", "gaps", "tag_digest", "value_sum"}：计入事件数、
1/2/4 字节宽度各自的事件数、序号缺口总数、各帧标签字节 crc32 的异或、取值之和。
错误码：40001 宽度字节不属于 1/2/4、40002 填充字节非零、40003 长度小于 16 或
大于 2048、40004 保留字段非零、40005 取值含 NaN 或无穷、40006 序号小于上一条
计入事件的序号，以上为致命型；40007 通道号不小于 4 或标签字节含零为跳过型，
整帧作废并继续。同一帧命中多条时按编号从小到大取第一条。
输入结束时不足一帧的尾部字节直接丢弃，不报错。
"""

import math
import struct
import zlib

_MINLEN = 16
_MAXLEN = 2048

_INF = float("inf")
_NINF = float("-inf")

_UNPACK_D = struct.Struct("<d").unpack_from

_INVALID_W = (1, 2, 4)

_STATS = {"bytes": 0, "staging": 0, "frames": 0, "skip": {}}


def reset_stats():
    _STATS["bytes"] = 0
    _STATS["staging"] = 0
    _STATS["frames"] = 0
    _STATS["skip"] = {}


def stats():
    """返回本模块计数器：已消费字节数、暂存峰值字节数、帧数与跳过计数。"""
    d = dict(_STATS)
    d["skip"] = dict(_STATS["skip"])
    return d


def _fsum_add(partials, x):
    """把 x 精确并入 partials（与 math.fsum 同一 Shewchuk 展开算法）。"""
    if x == 0.0:
        return
    i = 0
    for y in partials:
        if abs(x) < abs(y):
            x, y = y, x
        hi = x + y
        lo = y - (hi - x)
        if lo:
            partials[i] = lo
            i += 1
        x = hi
    partials[i:] = [x]


def _fsum_finish(partials):
    """把精确展开重新求和，逐位复现 math.fsum 的舍入。"""
    n = len(partials)
    if n == 0:
        return 0.0
    hi = partials[n - 1]
    n -= 1
    lo = 0.0
    while n > 0:
        x = hi
        y = partials[n - 1]
        hi = x + y
        yr = hi - x
        lo = y - yr
        if lo != 0.0:
            break
        n -= 1
    if n > 0 and ((lo < 0.0 and partials[n - 1] < 0.0)
                  or (lo > 0.0 and partials[n - 1] > 0.0)):
        y = lo * 2.0
        x = hi + y
        if y == x - hi:
            hi = x
    return hi


def _header_need(stage, s):
    """给定非空暂存区，返回 (need, w, hs, ln)；need=-1 表示头部未齐。"""
    w = stage[0]
    if w != 1 and w != 2 and w != 4:
        raise ValueError(40001)
    hs = w << 1
    if s < hs:
        return hs, w, hs, -1
    for t in range(1, w):
        if stage[t]:
            raise ValueError(40002)
    ln = int.from_bytes(stage[w:hs], "little")
    if ln < _MINLEN or ln > _MAXLEN:
        raise ValueError(40003)
    return hs + ln, w, hs, ln


def parse(chunks):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。"""
    stage = bytearray()          # 跨片段只保留当前一帧
    stag_peak = 0
    consumed = 0

    n = c1 = c2 = c4 = gaps = 0
    prev = -1
    digest = 0
    partials = []
    skipped = 0

    for chunk in chunks:
        if type(chunk) is not bytes and type(chunk) is not bytearray:
            chunk = bytes(chunk)
        L = len(chunk)
        if not L:
            continue
        consumed += L
        mv = memoryview(chunk)
        pos = 0
        s = len(stage)

        # ---- 先把上一片段遗留的半帧补齐 ----
        while s:
            avail = L - pos
            if avail <= 0:
                break
            need, w, hs, ln = _header_need(stage, s)
            if ln < 0:                       # 仅头部未齐
                take = need - s
                if take > avail:
                    take = avail
                stage.extend(mv[pos:pos + take])
                pos += take
                s += take
                if s < need:
                    break
                continue                     # 头部齐了，重算整帧需求
            take = need - s
            if take > avail:
                take = avail
            stage.extend(mv[pos:pos + take])
            pos += take
            s += take
            if s < need:
                break
            # 暂存区恰含一整帧
            if stage[hs + 6] or stage[hs + 7]:
                raise ValueError(40004)
            val = _UNPACK_D(stage, hs + 8)[0]
            if val != val or val == _INF or val == _NINF:
                raise ValueError(40005)
            seq = int.from_bytes(stage[hs:hs + 4], "little")
            if seq < prev:
                raise ValueError(40006)
            chan = stage[hs + 4] | (stage[hs + 5] << 8)
            tag = bytes(stage[hs + 16:s])
            if chan >= 4 or tag.find(b"\x00") >= 0:
                skipped += 1
            else:
                if prev >= 0:
                    gaps += seq - prev - 1
                prev = seq
                digest ^= zlib.crc32(tag)
                _fsum_add(partials, val)
                n += 1
                if w == 1:
                    c1 += 1
                elif w == 2:
                    c2 += 1
                else:
                    c4 += 1
            stage.clear()
            s = 0

        # ---- 片段内顺序推进，不留拷贝 ----
        while pos < L:
            w = mv[pos]
            if w == 1:
                hs = 2
                if pos + 2 > L:
                    stage.extend(mv[pos:])
                    pos = L
                    break
                ln = mv[pos + 1]
            else:
                if w != 2 and w != 4:
                    raise ValueError(40001)
                hs = w << 1
                if pos + hs > L:
                    stage.extend(mv[pos:])
                    pos = L
                    break
                if w == 2:
                    if mv[pos + 1]:
                        raise ValueError(40002)
                    ln = mv[pos + 2] | (mv[pos + 3] << 8)
                else:
                    if mv[pos + 1] or mv[pos + 2] or mv[pos + 3]:
                        raise ValueError(40002)
                    ln = (mv[pos + 4] | (mv[pos + 5] << 8)
                          | (mv[pos + 6] << 16) | (mv[pos + 7] << 24))
            if ln < _MINLEN or ln > _MAXLEN:
                raise ValueError(40003)
            o = pos + hs
            end = o + ln
            if end > L:
                stage.extend(mv[pos:])
                pos = L
                break
            if mv[o + 6] or mv[o + 7]:
                raise ValueError(40004)
            val = _UNPACK_D(mv, o + 8)[0]
            if val != val or val == _INF or val == _NINF:
                raise ValueError(40005)
            seq = (mv[o] | (mv[o + 1] << 8) | (mv[o + 2] << 16)
                   | (mv[o + 3] << 24))
            if seq < prev:
                raise ValueError(40006)
            chan = mv[o + 4] | (mv[o + 5] << 8)
            if chan >= 4:
                skipped += 1
            else:
                tag = bytes(mv[o + 16:end])
                if tag.find(b"\x00") >= 0:
                    skipped += 1
                else:
                    if prev >= 0:
                        gaps += seq - prev - 1
                    prev = seq
                    digest ^= zlib.crc32(tag)
                    _fsum_add(partials, val)
                    n += 1
                    if w == 1:
                        c1 += 1
                    elif w == 2:
                        c2 += 1
                    else:
                        c4 += 1
            pos = end

        st = len(stage)
        if st > stag_peak:
            stag_peak = st

    _STATS["bytes"] += consumed
    _STATS["staging"] = stag_peak
    _STATS["frames"] += n
    if skipped:
        _STATS["skip"][40007] = _STATS["skip"].get(40007, 0) + skipped

    return {"events": n, "by_width": [c1, c2, c4], "gaps": gaps,
            "tag_digest": digest & 0xFFFFFFFF,
            "value_sum": _fsum_finish(partials)}
