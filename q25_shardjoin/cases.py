
"""分片上报语料（按种子生成；验收侧另有未公开的畸形构造）。

一条记录是 16 字节：[分片号 u16 LE][轮次 u32 LE][标志 u16 LE][取值 f64 LE]。
分片号 0..51 为有效分片，52..63 为保留分片段；标志 0 为正常记录，1 为墓碑记录。
两侧各自按块到达，同一分片会带着不同轮次重复上报，同一分片内轮次互不相同。
"""
import random
import struct

VALID = 52
SHARDS = 64
LIMIT = 262144
PUBLIC = ("uniform", "skew", "rounds", "disjoint", "oneside", "single",
          "tomb", "resv", "numeric", "tail", "bulk", "empty")


def rec(shard, rnd=0, val=1.0, flag=0):
    return struct.pack("<HIHd", shard, rnd, flag, val)


def blocks(records, seed=7, low=1, high=9):
    """把记录序列按字节拼成大小不一的块（不保证块边界对齐记录）。"""
    rnd = random.Random(seed)
    raw = b"".join(records)
    out = []
    i = 0
    while i < len(raw):
        k = rnd.randint(low, high) * 16
        out.append(raw[i:i + k])
        i += k
    return out or [b""]


def _mk(triples):
    """把 (分片号, 取值, 标志) 序列打成记录，并给同一分片分配互不相同的递增轮次。"""
    nxt = {}
    out = []
    for shard, val, flag in triples:
        r = nxt.get(shard, 0)
        nxt[shard] = r + 1
        out.append(rec(shard, r, val, flag))
    return out


def pair(case="uniform", seed=7):
    """返回 (左侧块列表, 右侧块列表)。"""
    rnd = random.Random(seed)
    if case == "empty":
        return [b""], [b""]
    if case == "single":
        left = [(7, 2.0, 0)]
        right = [(7, 3.0, 0)]
    elif case == "rounds":
        left = [(k, float(k) + 0.25 * r, 0) for k in range(8) for r in range(3)]
        right = [(k, 2.0, 0) for k in range(8)]
    elif case == "numeric":
        left = [(0, 1e150, 0), (1, -1e150, 0), (2, 5e149, 0), (3, 1e16, 0),
                (4, -1e16, 0), (5, 1.0, 0)]
        right = [(0, 3.0, 0), (1, 2.0, 0), (2, 1.0, 0), (3, 1.0, 0),
                 (4, 1.0, 0), (5, 1.0, 0)]
    elif case == "disjoint":
        left = [(i % 20, float(i), 0) for i in range(200)]
        right = [(20 + i % 20, float(i), 0) for i in range(200)]
    elif case == "oneside":
        left = [(i % VALID, rnd.gauss(0.0, 1.0), 0) for i in range(300)]
        right = []
    elif case == "tomb":
        left = [(i % VALID, float(i % 5), 0) for i in range(120)]
        left[7] = (3, 999.0, 1)
        right = [(i % VALID, 2.0, 0) for i in range(80)]
    elif case == "resv":
        left = [(i % VALID, 1.5, 0) for i in range(40)]
        left.append((60, 1e9, 0))
        left.append((VALID, 1e9, 1))
        right = [(i % VALID, 2.5, 0) for i in range(40)]
    elif case == "tail":
        left = [(i % VALID, 1.25, 0) for i in range(30)]
        right = [(i % VALID, 0.75, 0) for i in range(30)]
        lb = blocks(_mk(left), seed)
        rb = blocks(_mk(right), seed + 1)
        lb[-1] = lb[-1] + b"\x01\x02\x03"
        rb[-1] = rb[-1] + b"\x04\x05"
        return lb, rb
    elif case == "skew":
        left = [(0, rnd.gauss(0.0, 1.0), 0) for _ in range(600)]
        left += [(i % VALID, rnd.gauss(0.0, 1.0), 0) for i in range(200)]
        right = [(0, rnd.gauss(0.0, 1.0), 0) for _ in range(500)]
        right += [(i % VALID, rnd.gauss(0.0, 1.0), 0) for i in range(100)]
        return blocks(_mk(left), seed, 3, 21), blocks(_mk(right), seed + 1, 3, 21)
    elif case == "uniform":
        left = [(i % VALID, rnd.gauss(0.0, 1.0), 0) for i in range(400)]
        right = [(i % VALID, rnd.gauss(0.0, 1.0), 0) for i in range(400)]
    elif case == "bulk":
        left = [(i % VALID, rnd.gauss(0.0, 1.0), 0) for i in range(1200)]
        right = [(i % VALID, rnd.gauss(0.0, 1.0), 0) for i in range(1200)]
        return blocks(_mk(left), seed, 5, 30), blocks(_mk(right), seed + 1, 5, 30)
    else:
        raise ValueError(case)
    return blocks(_mk(left), seed), blocks(_mk(right), seed + 1)


def side(count, seed=7):
    """单侧等距语料（规模档使用）。"""
    rnd = random.Random(seed)
    nxt = {}
    out = []
    for i in range(count):
        k = i % VALID
        r = nxt.get(k, 0)
        nxt[k] = r + 1
        out.append(rec(k, r, rnd.gauss(0.0, 1.0)))
    return b"".join(out)
