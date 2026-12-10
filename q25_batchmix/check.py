
"""公开检查：功能 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条参照同时比对。"""
import array
import math
import random
import threading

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


_INF = float("inf")


def exact(batches):
    """第二条参照：先摊成取值数组再整体精确蒸馏（与只读参照算法不同）。"""
    vals = array.array("d")
    c1 = c2 = c4 = 0
    skip = {}
    for blob in batches:
        size = len(blob)
        if size < 8:
            raise ValueError(40002)
        cnt = int.from_bytes(blob[0:4], "little")
        flags = int.from_bytes(blob[4:8], "little")
        w = flags & 0xFF
        if w != 0 and w != 1 and w != 2 and w != 4:
            raise ValueError(40003)
        if flags & 0xFFFFFF00:
            raise ValueError(40004)
        if w == 0:
            if cnt or size != 8:
                raise ValueError(40005)
            skip[40006] = skip.get(40006, 0) + 1
            continue
        if (size - 8) % w or cnt != (size - 8) // w or cnt > 262144:
            raise ValueError(40005)
        body = blob[8:]
        if w == 1:
            vals.extend(b / 255.0 for b in body)
            c1 += cnt
        elif w == 2:
            vals.extend(v / 65535.0 for v in memoryview(body).cast("H"))
            c2 += cnt
        else:
            mv = memoryview(body).cast("f")
            for v in mv:
                if v != v or v == _INF or v == -_INF:
                    raise ValueError(40007)
                vals.append(float(v))
            c4 += cnt
    n = len(vals)
    if not n:
        return {"n": 0, "by_width": [0, 0, 0], "sum": 0.0, "mean": 0.0,
                "m2": 0.0, "skip": skip}
    total = math.fsum(vals)
    mean = total / n
    m2 = math.fsum((x - mean) * (x - mean) for x in vals)
    return {"n": n, "by_width": [c1, c2, c4], "sum": total, "mean": mean,
            "m2": m2, "skip": skip}


class _Replay(object):
    """可重复遍历的重放视图（同一份数据可被再次遍历）。"""

    def __init__(self, blobs):
        self._blobs = blobs

    def __len__(self):
        return len(self._blobs)

    def __iter__(self):
        return iter(self._blobs)


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    if got.get("n") != exp["n"]:
        fail("%s n=%r 期望 %r" % (tag, got.get("n"), exp["n"]))
    if list(got.get("by_width") or []) != exp["by_width"]:
        fail("%s by_width=%r 期望 %r" % (tag, got.get("by_width"), exp["by_width"]))
    for k in ("sum", "mean", "m2"):
        try:
            g = float(got.get(k))
        except (TypeError, ValueError):
            fail("%s %s 不是数值" % (tag, k))
        if abs(g - exp[k]) > REL * max(abs(exp[k]), 1e-300):
            fail("%s %s=%r 期望 %r" % (tag, k, g, exp[k]))


def both(blobs, tag):
    exp = exact(blobs)
    core.reset_stats()
    got = core.accumulate(_Replay(blobs))
    verify(got, exp, tag + "/整体重算")
    verify(got, witness.accumulate(list(blobs)), tag + "/只读参照")
    st = core.stats()
    if st.get("skip") != {k: v for k, v in exp["skip"].items() if v}:
        fail("%s 跳过计数 %r 期望 %r" % (tag, st.get("skip"), exp["skip"]))


def shuffled(blobs, seed):
    out = list(blobs)
    random.Random(seed).shuffle(out)
    return out


def main():
    # 一、功能：各类批形态 × 各种重放次序，六项输出逐项一致
    for case in ("mix", "int8", "int16", "f32", "small", "many", "marker"):
        blobs = cases.streams(case, 7)
        exp = exact(blobs)
        for tag, order in (("原序", blobs), ("反序", list(reversed(blobs))),
                           ("乱序2", shuffled(blobs, 2)),
                           ("乱序23", shuffled(blobs, 23)),
                           ("视图", [memoryview(b) for b in blobs])):
            verify(core.accumulate(_Replay(order)), exp, "%s/%s" % (case, tag))
        if case not in ("many",):
            verify(core.accumulate(_Replay(blobs)), witness.accumulate(list(blobs)),
                   "%s/只读参照" % case)

    # 二、空输入与纯标记批
    for blobs in ([b""], [b"\x00" * 5], [b"\x00" * 4]):
        try:
            core.accumulate(_Replay(blobs))
            fail("短批未报错")
        except ValueError as e:
            if not e.args or e.args[0] != 40002:
                fail("短批错误码 %r 期望 40002" % (e.args[:1],))
    verify(core.accumulate(_Replay([])),
           {"n": 0, "by_width": [0, 0, 0], "sum": 0.0, "mean": 0.0, "m2": 0.0},
           "空序列")
    marks = [cases.batch(4, cases.encf([2.0])), b"\x00" * 8]
    core.reset_stats()
    got = core.accumulate(_Replay(marks))
    if got["n"] != 1:
        fail("标记批被算进元素数：%r" % (got,))
    if core.stats().get("skip") != {40006: 1}:
        fail("标记批跳过计数 %r 期望 1" % (core.stats().get("skip"),))

    # 三、精度：极端尺度、近抵消、次正规、单精度上限
    for case in ("cancel", "subnormal", "huge"):
        blobs = cases.streams(case, 9)
        for tag, order in (("原序", blobs), ("反序", list(reversed(blobs)))):
            both(order, "%s/%s" % (case, tag))

    # 四、边界与畸形：逐类唯一错误编号，坏批之后仍可继续
    good = cases.streams("mix", 5)
    bad = [
        (40001, [b"\x00" * 8] * 65537),
        (40002, [b"\x00\x00\x00"]),
        (40003, [cases.batch(4, cases.encf([1.0]), flags=3)]),
        (40003, [cases.batch(1, b"\x01", flags=9)]),
        (40004, [cases.batch(1, b"\x01", flags=0x101)]),
        (40005, [cases.batch(1, b"\x01", cnt=2)]),
        (40005, [(3).to_bytes(4, "little") + b"\x00" * 4]),
        (40005, [cases.batch(2, b"\x01\x02\x03")]),
        (40005, [cases.batch(4, cases.encf([1.0]), cnt=5)]),
        (40007, [cases.batch(4, cases.encf([float("nan")]))]),
        (40007, [cases.batch(4, cases.encf([float("inf")]))]),
        (40007, [cases.batch(4, cases.encf([float("-inf"), 1.0]))]),
    ]
    for code, blobs in bad:
        try:
            core.accumulate(_Replay(blobs))
            fail("畸形批 %d 未报错" % code)
        except ValueError as e:
            if not e.args or e.args[0] != code:
                fail("畸形批错误码 %r 期望 %d" % (e.args[:1], code))
        except Exception as e:  # noqa: BLE001
            fail("畸形批抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))
    verify(core.accumulate(_Replay(good)), exact(good), "坏批之后复算")

    # 五、资源：4 KB / 1 MB / 4 MB 三档，新增内存峰值与规模无关
    for name, blobs in (("4KB", cases.big(1024, wide=False, seed=11)),
                        ("1MB", cases.big(262144, wide=True, seed=12)),
                        ("4MB", cases.big(1048576, wide=True, seed=13))):
        got, peak = peak_of(lambda: core.accumulate(_Replay(blobs)))
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        exp = exact(blobs)
        verify(got, exp, "资源/" + name)

    # 六、性能：与只读参照比吞吐，且规模放大 10 倍后每元素耗时涨幅 ≤10%
    perf = cases.streams("bulk", 21)
    tb, tn = best_pair(lambda: witness.accumulate(list(perf)),
                       lambda: core.accumulate(_Replay(perf)))
    verify(core.accumulate(_Replay(perf)), exact(perf), "性能档")
    verify(core.accumulate(_Replay(perf)), witness.accumulate(list(perf)),
           "性能档/只读参照")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.3f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    s1 = cases.big(8192, wide=True, seed=31)
    s10 = cases.big(81920, wide=True, seed=32)
    core.accumulate(_Replay(s1))
    core.accumulate(_Replay(s10))
    t_small, t_big = per_unit_pair(lambda: core.accumulate(_Replay(s1)),
                                   lambda: core.accumulate(_Replay(s10)),
                                   8192, 81920, reps=15)
    no_drop(t_small, t_big, "每元素")

    # 七、稳定性：8 线程并发结果与单线程一致
    docs = []
    for case in ("mix", "int8", "f32", "cancel"):
        blobs = cases.streams(case, 41)
        docs.append((blobs, exact(blobs)))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                blobs, exp = docs[(k + r) % len(docs)]
                verify(core.accumulate(_Replay(shuffled(blobs, k + 1))), exp,
                       "并发%d" % k)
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
    for blobs, exp in docs:
        verify(core.accumulate(_Replay(blobs)), exp, "并发后复算")

    # 八、工具链
    import bench
    bench.main()
    print("OK batchmix")
    sys.exit(0)


if __name__ == "__main__":
    main()
