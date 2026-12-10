
"""分片样本流构造（按种子生成；验收侧另有未公开的畸形构造）。

一条样本是 12 字节：[分片号 u16 LE][档码 u8][标志 u8][取值 f64 LE]。
分片号 0..63 为有效分片，档码 0..7 对应八个统计档，标志 0 为正常样本。
计入样本的分片号不降序到达。
"""
import random
import struct

SHARDS = 64
BANDS = 8
PUBLIC = ("tiny", "uniform", "boundary", "jitter", "gaps", "markers",
          "padded", "horizon", "numeric", "long", "bulk", "empty")


def sample(shard, band=0, val=1.0, flag=0):
    return struct.pack("<HBBd", shard, band, flag, val)


def stream(case="uniform", seed=7):
    """返回 (字节串, 名义计入样本数)。"""
    rnd = random.Random(seed)
    if case == "empty":
        return b"", 0
    parts = []
    if case == "tiny":
        parts = [sample(0, 0, 1.5), sample(0, 3, -2.5), sample(9, 7, 0.5),
                 sample(9, 1, 4.0)]
        return b"".join(parts), 4
    if case == "boundary":
        for k in range(256):
            shard = 0 if k < 128 else SHARDS - 1
            band = 0 if k % 3 else BANDS - 1
            parts.append(sample(shard, band, float(k % 7) - 3.0))
        return b"".join(parts), 256
    if case == "jitter":
        for k in range(400):
            parts.append(sample(k // 50, k % BANDS, rnd.gauss(0.0, 1.0)))
        return b"".join(parts), 400
    if case == "gaps":
        shards = (0, 5, 17, 40, 63)
        for s in shards:
            for k in range(20):
                parts.append(sample(s, k % BANDS, rnd.uniform(-1.0, 1.0)))
        return b"".join(parts), 100
    if case == "markers":
        shard = 0
        counted = 0
        for k in range(300):
            if k % 37 == 0:
                shard = min(shard + 1, SHARDS - 1)
            parts.append(sample(shard, k % BANDS, rnd.uniform(-1.0, 1.0)))
            counted += 1
            if k % 5 == 0:
                parts.append(sample(shard, k % BANDS, 99.0, flag=1))
        return b"".join(parts), counted
    if case == "padded":
        shard = 0
        counted = 0
        for k in range(300):
            if k % 41 == 0:
                shard = min(shard + 1, SHARDS - 1)
            if k % 4 == 0:
                parts.append(sample(shard, k % BANDS, 5.0, flag=2))
            else:
                parts.append(sample(shard, k % BANDS, rnd.uniform(-1.0, 1.0)))
                counted += 1
        return b"".join(parts), counted
    if case == "horizon":
        for k in range(200):
            parts.append(sample(k // 20, k % BANDS, rnd.uniform(-1.0, 1.0)))
        parts.append(sample(SHARDS + 5, 0, 1e9))
        parts.append(sample(SHARDS + 5, 3, 1e9, flag=1))
        parts.append(sample(65535, 1, 1e9))
        return b"".join(parts), 200
    if case == "numeric":
        vals = (1e150, -1e150, 5e149, 1e16, 1.0, -1e16, 5e-324, -5e-324)
        for i, v in enumerate(vals):
            parts.append(sample(i, i % BANDS, v))
        return b"".join(parts), len(vals)
    if case == "long":
        for k in range(20000):
            parts.append(sample(k // 313, k % BANDS, rnd.gauss(0.0, 1.0)))
        return b"".join(parts), 20000
    if case == "bulk":
        for k in range(512):
            parts.append(sample(k // 8, k % BANDS, 0.25 * (k % 5) - 0.5))
        return b"".join(parts), 512
    if case == "uniform":
        for k in range(4096):
            parts.append(sample(k // 64, k % BANDS, rnd.gauss(0.0, 1.0)))
        return b"".join(parts), 4096
    raise ValueError(case)


def wide(count, seed=7):
    """按需生成的等距样本流（规模档使用）。"""
    rnd = random.Random(seed)
    span = max(1, count // SHARDS + 1)
    out = []
    for k in range(count):
        out.append(sample(min(k // span, SHARDS - 1), k % BANDS,
                          rnd.gauss(0.0, 1.0)))
    return b"".join(out)


def split(data, mode="whole", seed=7, k=2):
    """把字节串切成片段列表（whole / byte / record / random）。"""
    n = len(data)
    if mode == "whole":
        return [data] if n else [b""]
    if mode == "byte":
        return [data[i:i + 1] for i in range(n)] or [b""]
    if mode == "record":
        return [data[i:i + 12] for i in range(0, n, 12)] or [b""]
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
