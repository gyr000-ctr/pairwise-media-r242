
"""事件流构造（按种子生成；验收侧另有未公开的畸形构造）。

一帧是 [宽度字节 w][w-1 个零填充][w 字节长度][载荷]；宽度字节取 1/2/4，
表示长度字段的字节宽度。载荷是 [序号 u32 LE][通道 u16 LE][保留 u16 LE]
[取值 f64 LE][标签字节]，长度等于 16 + 标签字节数，取值 16..2048。
"""
import random
import struct

PUBLIC = ("w1", "w2", "w4", "mixed", "gap", "long", "numeric", "tiny",
          "resv", "bulk", "huge", "empty")


def frame(w, seq, chan, val, tag, resv=0):
    body = struct.pack("<IHHd", seq, chan, resv, val) + bytes(tag)
    assert 16 <= len(body) < (1 << (8 * w))
    return bytes([w]) + b"\x00" * (w - 1) + len(body).to_bytes(w, "little") + body


def tag_bytes(base, n):
    """非零标签字节（含零会被判为跳过型帧，这里刻意避开）。"""
    return bytes([base + (j % 0x40) for j in range(n)])


def _wide(w, want):
    """按宽度上限压一下标签长度。"""
    cap = (1 << (8 * w)) - 1 - 16
    return min(want, cap)


def stream(case="mixed", seed=7):
    """返回 (字节串, 名义帧数)。"""
    rnd = random.Random(seed)
    if case == "empty":
        return b"", 0
    parts = []
    if case in ("w1", "w2", "w4"):
        w = int(case[1])
        for i in range(30):
            n = _wide(w, 1 + (i * 7) % 60)
            parts.append(frame(w, i * 3, i % 4, rnd.gauss(0.0, 1.0),
                               tag_bytes(0x21, n)))
    elif case == "mixed":
        for i in range(36):
            w = (1, 2, 4, 2)[i % 4]
            n = _wide(w, 1 + (i * 5) % 48)
            parts.append(frame(w, i * 2, i % 4, rnd.gauss(0.0, 1.0),
                               tag_bytes(0x31, n)))
    elif case == "gap":
        seq = 0
        for i in range(48):
            w = (2, 1, 4)[i % 3]
            seq += 1 + (7 if i % 5 == 0 else 0)
            parts.append(frame(w, seq, i % 4, rnd.uniform(-2.0, 2.0),
                               tag_bytes(0x41, _wide(w, 1 + i % 9))))
    elif case == "tiny":
        parts = [frame(1, 0, 0, 1.5, b"ab"),
                 frame(2, 1, 1, -2.5, b"cde"),
                 frame(4, 1, 2, 0.5, b"")]
    elif case == "long":
        for i in range(8):
            w = (2, 4, 2)[i % 3]
            parts.append(frame(w, i, i % 4, rnd.uniform(-3.0, 3.0),
                               tag_bytes(0x50, _wide(w, 2032))))
    elif case == "numeric":
        vals = (1e150, -1e150, 5e149, 1e16, 1.0, -1e16, 5e-324, -5e-324, 1e-300)
        for i, v in enumerate(vals):
            w = (1, 2, 4)[i % 3]
            parts.append(frame(w, i, i % 4, v, tag_bytes(0x61, 1 + i)))
    elif case == "resv":
        good = frame(1, 0, 0, 1.0, b"ok")
        skipc = frame(1, 1, 5, 2.0, b"hi")
        skipz = frame(2, 1, 1, 3.0, b"a\x00b")
        parts = [good, skipc, skipz, frame(4, 2, 3, 4.0, b"zz"),
                 frame(1, 3, 0, 5.0, b"tail")]
    elif case == "bulk":
        for i in range(64):
            parts.append(frame(2, i, i % 4, 0.25, tag_bytes(0x41, 1000)))
    elif case == "huge":
        for i in range(4096):
            parts.append(frame(4, i, i % 4, 0.25, tag_bytes(0x41, 1010)))
    else:
        raise ValueError(case)
    return b"".join(parts), len(parts)


def split(data, mode="whole", seed=7, k=2):
    """把字节串切成片段列表（whole / byte / pairs / random）。"""
    n = len(data)
    if mode == "whole":
        return [data] if n else [b""]
    if mode == "byte":
        return [data[i:i + 1] for i in range(n)] or [b""]
    if mode == "pairs":
        return [data[i:i + 2] for i in range(0, n, 2)] or [b""]
    if mode == "random":
        rnd = random.Random(seed)
        cuts = sorted(rnd.sample(range(1, n), min(k, max(n - 1, 0)))) if n > 1 else []
        out = []
        prev = 0
        for c in cuts:
            out.append(data[prev:c])
            prev = c
        out.append(data[prev:])
        return out
    raise ValueError(mode)
