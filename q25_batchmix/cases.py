
"""混精度批构造（按种子生成；验收侧另有未公开的畸形构造）。

一个批是 [元素个数 u32 LE][标志 u32 LE][载荷]。标志低 8 位是元素宽度，取
1/2/4；0 表示标记批（元素个数为 0、无载荷），更高位必须为零。
宽度 1：每元素 1 字节无符号整数，取值 = 字节值 / 255；
宽度 2：每元素 2 字节小端无符号整数，取值 = 整数 / 65535；
宽度 4：每元素 4 字节小端单精度浮点，取值 = 该浮点。
"""
import random
import struct
import sys

PUBLIC = ("mix", "int8", "int16", "f32", "small", "many", "cancel",
          "subnormal", "huge", "marker", "bulk", "empty", "scale")

if sys.byteorder != "little":
    raise RuntimeError("本机不是小端")


def batch(w, payload, flags=None, cnt=None):
    f = w if flags is None else flags
    n = len(payload) // w if cnt is None else cnt
    return struct.pack("<II", n, f) + payload


def enc8(count, seed):
    rnd = random.Random(seed)
    return bytes(rnd.randrange(256) for _ in range(count))


def enc16(count, seed):
    rnd = random.Random(seed)
    return struct.pack("<%dH" % count, *[rnd.randrange(65536) for _ in range(count)])


def encf(vals):
    return struct.pack("<%df" % len(vals), *vals)


def streams(case="mix", seed=7):
    """返回批序列（可直接重放遍历）。"""
    rnd = random.Random(seed)
    if case == "empty":
        return []
    if case == "small":
        return [batch(1, enc8(3, seed)), batch(2, enc16(2, seed + 1)),
                batch(4, encf([1.5, -2.25]))]
    if case == "int8":
        return [batch(1, enc8(64, seed + i)) for i in range(8)]
    if case == "int16":
        return [batch(2, enc16(64, seed + i)) for i in range(8)]
    if case == "f32":
        return [batch(4, encf([rnd.uniform(-4.0, 4.0) for _ in range(64)]))
                for _ in range(8)]
    if case == "mix":
        out = []
        for i in range(24):
            w = (1, 2, 4, 2)[i % 4]
            if w == 1:
                out.append(batch(1, enc8(48, seed + i)))
            elif w == 2:
                out.append(batch(2, enc16(48, seed + i)))
            else:
                out.append(batch(4, encf([rnd.uniform(-3.0, 3.0) for _ in range(48)])))
        return out
    if case == "many":
        return [batch(2, enc16(8, seed + i)) for i in range(512)]
    if case == "marker":
        out = []
        for i in range(10):
            out.append(batch(4, encf([rnd.uniform(-1.0, 1.0)] * 3)))
            if i % 3 == 0:
                out.append(struct.pack("<II", 0, 0))
        out.append(struct.pack("<II", 0, 0))
        return out
    if case == "cancel":
        vals = [1e30, 1.0, -1e30, 3.75, 1e-30, -1e-30, 2.5, -2.5]
        return [batch(4, encf(vals)),
                batch(4, encf([-1e30, 1.0, 1e30, -3.0])),
                batch(1, enc8(16, seed + 5))]
    if case == "subnormal":
        tiny = [1e-45, -1e-45, 3e-44, -3e-44, 1e-40, -1e-40]
        return [batch(4, encf(tiny)),
                batch(4, encf([2.0, -2.0, 5e-324, -5e-324]))]
    if case == "huge":
        big = [3.0e38, -3.0e38, 1.5e38, -1.5e38, 1e30, -1e30]
        return [batch(4, encf(big)), batch(4, encf([-3.0e38, 3.0e38, 1.0]))]
    if case == "bulk":
        out = []
        for i in range(12):
            w = (1, 2, 4)[i % 3]
            if w == 1:
                out.append(batch(1, enc8(128, seed + i)))
            elif w == 2:
                out.append(batch(2, enc16(128, seed + i)))
            else:
                out.append(batch(4, encf([rnd.gauss(0.0, 1.0) for _ in range(128)])))
        return out
    if case == "scale":
        out = []
        for i in range(8):
            out.append(batch(4, encf([rnd.gauss(0.0, 1.0) for _ in range(1024)])))
        return out
    raise ValueError(case)


def big(count, wide=True, seed=3):
    """大档语料：按 262144 元素一片切片，便于压到 4 MB。"""
    rnd = random.Random(seed)
    out = []
    left = count
    while left:
        k = min(262144, left)
        if wide:
            out.append(batch(4, encf([rnd.gauss(0.0, 1.0) for _ in range(k)])))
        else:
            out.append(batch(1, enc8(k, seed + len(out))))
        left -= k
    return out
