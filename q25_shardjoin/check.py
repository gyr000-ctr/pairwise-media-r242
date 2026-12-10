
"""公开检查：功能 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条参照同时比对。"""
import math
import random
import struct
import threading
import zlib

import cases
import core
import witness

"""公开检查公共部分：指标阈值、交错计时与峰值观测。"""
import gc
import sys
import time
import tracemalloc

REL = 1e-12
MEM_MAX = 4096
ACCEL = 20.0
DROP = 0.10


def fail(msg):
    print("FAIL %s" % msg)
    sys.exit(1)


def best_pair(a, b, reps=3):
    """参照实现与当前实现交错计时，各取最小值，抵消机器抖动。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            a()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            b()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta, tb
    finally:
        gc.enable()


def per_unit_pair(small, big, n_small, n_big, reps=9):
    """大小两档交错计时并各取最小值，返回每个单位的耗时（秒）。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            small()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            big()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta / n_small, tb / n_big
    finally:
        gc.enable()


def peak_of(fn):
    tracemalloc.start()
    tracemalloc.reset_peak()
    r = fn()
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return r, peak


def no_drop(t_small, t_big, unit="每单位"):
    if t_big > (1.0 + DROP) * t_small:
        fail("规模放大 10 倍后%s耗时从 %.1f ns 涨到 %.1f ns（超过 %.0f%%）"
             % (unit, t_small * 1e9, t_big * 1e9, DROP * 100))


_SHARDS = 64
_VALID = 52
_PACK = struct.Struct("<HII").pack
_INF = float("inf")


def _side(chunks):
    """整段拼起来再逐条扫描，返回 (最大轮次, 取值, 条数) 与跳过计数。"""
    raw = b"".join(chunks)
    cut = len(raw) - (len(raw) % 16)
    rounds = {}
    vals = {}
    cnts = {}
    skip = {}
    for o in range(0, cut, 16):
        val = struct.unpack_from("<d", raw, o + 8)[0]
        if val != val or val in (_INF, -_INF):
            raise ValueError(40002)
        flag = raw[o + 6] | (raw[o + 7] << 8)
        if flag > 1:
            raise ValueError(40003)
        shard = raw[o] | (raw[o + 1] << 8)
        if shard >= _SHARDS:
            raise ValueError(40004)
        if shard >= _VALID:
            skip[40005] = skip.get(40005, 0) + 1
            continue
        if flag:
            skip[40006] = skip.get(40006, 0) + 1
            continue
        rnd = struct.unpack_from("<I", raw, o + 2)[0]
        if shard not in cnts or rnd > rounds[shard]:
            rounds[shard] = rnd
            vals[shard] = val
        cnts[shard] = cnts.get(shard, 0) + 1
    if len(raw) % 16:
        skip[40007] = skip.get(40007, 0) + 1
    if any(c > 262144 for c in cnts.values()):
        raise ValueError(40001)
    return rounds, vals, cnts, skip


def exact(lb, rb):
    """第二条参照：两侧各自摊平归集后按分片求乘积，合计用精确求和。"""
    lr, lv, ln, skip_l = _side(lb)
    rr, rv, rn, skip_r = _side(rb)
    prods = []
    shards = 0
    dropped = 0
    deepest = 0
    digest = 0
    for k in sorted(set(ln) | set(rn)):
        a = ln.get(k, 0)
        b = rn.get(k, 0)
        if a > 1:
            dropped += a - 1
            deepest = max(deepest, a - 1)
        if b > 1:
            dropped += b - 1
            deepest = max(deepest, b - 1)
        if not a or not b:
            continue
        shards += 1
        prods.append(lv[k] * rv[k])
        digest ^= zlib.crc32(_PACK(k, lr[k] & 0xFFFFFFFF, rr[k] & 0xFFFFFFFF))
    skip = dict(skip_l)
    for k, v in skip_r.items():
        skip[k] = skip.get(k, 0) + v
    return {"shards": shards, "total": math.fsum(prods), "dropped": dropped,
            "deepest": deepest, "digest": digest & 0xFFFFFFFF, "skip": skip}


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("shards", "dropped", "deepest", "digest"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))
    try:
        g = float(got.get("total"))
    except (TypeError, ValueError):
        fail("%s total 不是数值" % tag)
    if abs(g - exp["total"]) > REL * max(abs(exp["total"]), 1e-300):
        fail("%s total=%r 期望 %r" % (tag, g, exp["total"]))


def resplit(lb, rb, mode, seed=11):
    def one(chunks):
        raw = b"".join(chunks)
        if mode == "whole":
            return [raw] if raw else [b""]
        if mode == "byte":
            return [raw[i:i + 1] for i in range(len(raw))] or [b""]
        if mode == "record":
            return [raw[i:i + 16] for i in range(0, len(raw), 16)] or [b""]
        if mode == "random":
            return cases.blocks([raw[i:i + 16] for i in range(0, len(raw), 16)],
                                seed, 1, 5)
        raise ValueError(mode)
    return one(lb), one(rb)


def reorder(chunks, seed):
    """把同一批片段换序重放。"""
    out = list(chunks)
    random.Random(seed).shuffle(out)
    return out or [b""]


def main():
    # 一、功能：各类两侧形态 × 四类切块 × 重放次序，五项输出逐项一致
    for case in ("single", "rounds", "disjoint", "oneside", "tomb", "resv",
                 "tail", "uniform"):
        lb, rb = cases.pair(case, 7)
        exp = exact(lb, rb)
        for mode in ("whole", "byte", "record", "random"):
            nl, nr = resplit(lb, rb, mode)
            verify(core.join(nl, nr), exp, "%s/%s" % (case, mode))
        if case != "tail":
            verify(core.join(reorder(lb, 3), reorder(rb, 4)), exp, "%s/换序" % case)
        verify(core.join(lb, rb), witness.join(lb, rb), "%s/只读参照" % case)

    # 二、空输入与单侧为空
    if core.join([b""], [b""]) != {"shards": 0, "total": 0.0, "dropped": 0,
                                   "deepest": 0, "digest": 0}:
        fail("空输入结果不对")
    lb, rb = cases.pair("oneside", 5)
    got = core.join(lb, rb)
    if got["shards"] != 0 or got["total"] != 0.0:
        fail("单侧为空的匹配数不是 0：%r" % (got,))
    verify(got, exact(lb, rb), "单侧为空")

    # 三、去重语义：高轮次覆盖旧值，覆盖条数与最大覆盖次数逐项可查
    lb = [cases.rec(5, 0, 1.0), cases.rec(5, 7, 4.0), cases.rec(5, 3, 2.0)]
    rb = [cases.rec(5, 0, 10.0), cases.rec(5, 2, 30.0)]
    got = core.join([b"".join(lb)], [b"".join(rb)])
    exp = exact([b"".join(lb)], [b"".join(rb)])
    verify(got, exp, "覆盖语义")
    if got["total"] != 120.0 or got["dropped"] != 3 or got["deepest"] != 2:
        fail("覆盖语义算错：%r" % (got,))

    # 四、精度：1e150 尺度混排、近抵消、次正规
    for case in ("numeric",):
        lb, rb = cases.pair(case, 9)
        for mode in ("whole", "byte", "random"):
            nl, nr = resplit(lb, rb, mode, seed=3)
            verify(core.join(nl, nr), exact(nl, nr), case + "/" + mode)
            verify(core.join(nl, nr), witness.join(nl, nr), case + "/参照")
    lb = [cases.rec(0, 0, 1e16), cases.rec(1, 0, -1e16), cases.rec(2, 0, 1.0)]
    rb = [cases.rec(0, 0, 1.0), cases.rec(1, 0, 1.0), cases.rec(2, 0, 1.0)]
    got = core.join([b"".join(lb)], [b"".join(rb)])
    if got["total"] != 1.0:
        fail("近抵消合计 %r 期望 1.0" % (got["total"],))
    lb = [cases.rec(2, 0, 5e-324), cases.rec(3, 0, -5e-324)]
    rb = [cases.rec(2, 0, 1.0), cases.rec(3, 0, 1.0)]
    verify(core.join([b"".join(lb)], [b"".join(rb)]), exact([b"".join(lb)],
                                                           [b"".join(rb)]), "次正规")

    # 五、边界与畸形：逐类唯一错误编号，坏输入之后仍可继续
    good = cases.pair("uniform", 5)
    bad = [
        (40002, [cases.rec(1, 0, float("nan"))], [cases.rec(1, 0, 1.0)]),
        (40002, [cases.rec(1, 0, 1.0)], [cases.rec(1, 0, float("inf"))]),
        (40002, [cases.rec(1, 0, float("-inf"))], [cases.rec(1, 0, 1.0)]),
        (40003, [cases.rec(1, 0, 1.0, flag=2)], [cases.rec(1, 0, 1.0)]),
        (40004, [cases.rec(80, 0, 1.0)], [cases.rec(1, 0, 1.0)]),
        (40004, [cases.rec(1, 0, 1.0)], [cases.rec(64, 0, 1.0)]),
    ]
    for code, lb_, rb_ in bad:
        for parts in ((lb_, rb_), ([b"".join(lb_)], [b"".join(rb_)]),
                      ([x[i:i + 1] for x in lb_ for i in range(len(x))],
                       [x[i:i + 1] for x in rb_ for i in range(len(x))])):
            try:
                core.join(parts[0], parts[1])
                fail("畸形记录 %d 未报错" % code)
            except ValueError as e:
                if not e.args or e.args[0] != code:
                    fail("畸形记录错误码 %r 期望 %d" % (e.args[:1], code))
            except Exception as e:  # noqa: BLE001
                fail("畸形记录抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))
    verify(core.join(good[0], good[1]), exact(good[0], good[1]), "坏记录之后复算")

    # 六、跳过型：保留分片段、墓碑、尾部残字节逐类计数
    lb = [cases.rec(1, 0, 1.0), cases.rec(60, 0, 1.0), cases.rec(2, 0, 1.0, flag=1)]
    rb = [cases.rec(1, 0, 2.0)]
    core.reset_stats()
    got = core.join([b"".join(lb) + b"\x09\x09"], [b"".join(rb)])
    st = core.stats()
    if got["shards"] != 1 or got["total"] != 2.0:
        fail("跳过型记录的连接结果不对：%r" % (got,))
    want = {40005: 1, 40006: 1, 40007: 1}
    if st.get("skip") != want:
        fail("跳过型计数 %r 期望 %r" % (st.get("skip"), want))

    # 七、资源：4 KB / 1 MB / 4 MB 三档（两侧合计），新增内存峰值与记录数无关
    for name, n in (("4KB", 128), ("1MB", 32768), ("4MB", 131072)):
        lb_ = [cases.side(n, 21)]
        rb_ = [cases.side(n, 22)]
        got, peak = peak_of(lambda: core.join(lb_, rb_))
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        verify(got, exact(lb_, rb_), "资源/" + name)

    # 八、性能：与只读参照比吞吐，且规模放大 10 倍后每条耗时涨幅 ≤10%
    pl = [cases.side(1500, 31)]
    pr = [cases.side(1500, 32)]
    tb, tn = best_pair(lambda: witness.join(pl, pr), lambda: core.join(pl, pr))
    verify(core.join(pl, pr), exact(pl, pr), "性能档")
    verify(core.join(pl, pr), witness.join(pl, pr), "性能档/只读参照")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.3f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    s1l, s1r = [cases.side(80, 41)], [cases.side(80, 42)]
    s10l, s10r = [cases.side(800, 41)], [cases.side(800, 42)]
    core.join(s1l, s1r)
    core.join(s10l, s10r)
    t_small, t_big = per_unit_pair(lambda: core.join(s1l, s1r),
                                   lambda: core.join(s10l, s10r),
                                   160, 1600, reps=21)
    no_drop(t_small, t_big, "每条")

    # 九、稳定性：8 线程并发结果与单线程一致
    docs = []
    for case in ("uniform", "rounds", "skew", "tomb"):
        lb, rb = cases.pair(case, 41)
        docs.append((lb, rb, exact(lb, rb)))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                lb, rb, exp = docs[(k + r) % len(docs)]
                nl, nr = resplit(lb, rb, "random", seed=k + 2)
                verify(core.join(nl, nr), exp, "并发%d" % k)
        except SystemExit:
            errors.append("线程 %d 断言失败" % k)
        except Exception as e:  # noqa: BLE001
            errors.append("线程 %d 抛 %r" % (k, e))

    threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        fail("并发不一致: " + errors[0])
    for lb, rb, exp in docs:
        verify(core.join(*resplit(lb, rb, "record")), exp, "并发后复算")

    # 十、工具链
    import bench
    bench.main()
    print("OK shardjoin")
    sys.exit(0)


if __name__ == "__main__":
    main()
