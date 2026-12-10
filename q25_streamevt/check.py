
"""公开检查：功能 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条参照同时比对。"""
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


_INF = float("inf")


def exact(blob):
    """第二条参照：整块顺序扫描（不跨片暂存），同时给出跳过计数。"""
    i = 0
    L = len(blob)
    n = 0
    c1 = c2 = c4 = 0
    gaps = 0
    prev = -1
    digest = 0
    vals = []
    skip = {}
    while i < L:
        w = blob[i]
        if w != 1 and w != 2 and w != 4:
            raise ValueError(40001)
        hs = 2 * w
        if i + hs > L:
            break
        for t in range(1, w):
            if blob[i + t]:
                raise ValueError(40002)
        ln = int.from_bytes(blob[i + w:i + hs], "little")
        if ln < 16 or ln > 2048:
            raise ValueError(40003)
        if i + hs + ln > L:
            break
        o = i + hs
        if blob[o + 6] or blob[o + 7]:
            raise ValueError(40004)
        val = struct.unpack_from("<d", blob, o + 8)[0]
        if val != val or val in (_INF, -_INF):
            raise ValueError(40005)
        seq = int.from_bytes(blob[o:o + 4], "little")
        if seq < prev:
            raise ValueError(40006)
        chan = blob[o + 4] | (blob[o + 5] << 8)
        tag = blob[o + 16:o + ln]
        if chan >= 4 or 0 in tag:
            skip[40007] = skip.get(40007, 0) + 1
        else:
            if prev >= 0:
                gaps += seq - prev - 1
            prev = seq
            digest ^= zlib.crc32(tag)
            vals.append(val)
            n += 1
            if w == 1:
                c1 += 1
            elif w == 2:
                c2 += 1
            else:
                c4 += 1
        i = o + ln
    return {"events": n, "by_width": [c1, c2, c4], "gaps": gaps,
            "tag_digest": digest & 0xFFFFFFFF,
            "value_sum": __import__("math").fsum(vals), "skip": skip}


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("events", "gaps", "tag_digest"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))
    if list(got.get("by_width") or []) != exp["by_width"]:
        fail("%s by_width=%r 期望 %r" % (tag, got.get("by_width"), exp["by_width"]))
    try:
        s = float(got.get("value_sum"))
    except (TypeError, ValueError):
        fail("%s value_sum 不是数值" % tag)
    if abs(s - exp["value_sum"]) > REL * max(abs(exp["value_sum"]), 1e-300):
        fail("%s value_sum=%r 期望 %r" % (tag, s, exp["value_sum"]))


def run(parts):
    pulled = {"n": 0}

    def feed():
        for p in parts:
            pulled["n"] += 1
            yield p

    got = core.parse(feed())
    if parts and pulled["n"] != len(parts):
        fail("片段消费次数不对")
    return got


def both(blob, parts, tag):
    exp = exact(blob)
    core.reset_stats()
    got = run(parts)
    verify(got, exp, tag + "/整块重扫")
    verify(got, witness.parse(parts), tag + "/只读参照")
    st = core.stats()
    if st.get("skip") != {k: v for k, v in exp["skip"].items() if v}:
        fail("%s 跳过计数 %r 期望 %r" % (tag, st.get("skip"), exp["skip"]))
    if st.get("frames") != got["events"]:
        fail("%s 帧计数与自报不一致" % tag)


def raw_frame(w, seq, chan, val, tag, resv=0, pad=b"\x00"):
    body = struct.pack("<IHHd", seq, chan, resv, val) + bytes(tag)
    return bytes([w]) + pad * (w - 1) + len(body).to_bytes(w, "little") + body


def main():
    # 一、功能：三种宽度与混排流 × 四类切分，六项输出逐项一致
    for case in ("w1", "w2", "w4", "mixed", "gap"):
        raw, _k = cases.stream(case, 7)
        exp = exact(raw)
        for mode, k in (("whole", 0), ("byte", 0), ("pairs", 0), ("random", 2),
                        ("random", 5), ("random", 23)):
            parts = cases.split(raw, mode, seed=k, k=k)
            got = run(parts)
            verify(got, exp, "%s/%s%d" % (case, mode, k))
            verify(got, witness.parse(cases.split(raw, mode, seed=k, k=k)),
                   "%s/%s%d" % (case, mode, k))

    # 二、同一实例连续处理三种宽度，切换后状态复位
    for case in ("w1", "w4", "w2", "mixed", "numeric"):
        raw, _k = cases.stream(case, 13)
        exp = exact(raw)
        verify(run(cases.split(raw, "whole")), exp, case + "/连续1")
        verify(run(cases.split(raw, "byte")), exp, case + "/连续2")
        verify(run(cases.split(raw, "pairs")), exp, case + "/连续3")

    # 三、任意切分等价：短流枚举全部两个切点
    raw, _k = cases.stream("tiny", 19)
    exp = exact(raw)
    n = len(raw)
    for i in range(n + 1):
        for j in range(i, n + 1):
            verify(run([raw[:i], raw[i:j], raw[j:]]), exp, "切点(%d,%d)" % (i, j))

    # 四、精度：极端尺度、近抵消、次正规
    for case in ("numeric", "resv"):
        raw, _k = cases.stream(case, 9)
        for mode in ("whole", "byte", "random"):
            both(raw, cases.split(raw, mode, seed=3, k=4), case + "/" + mode)

    # 五、边界与畸形：逐类唯一错误编号，坏流之后仍可继续
    good = cases.stream("w2", 5)[0]
    bad = [
        (40001, b"\x03" + raw_frame(1, 1, 1, 1.0, b"a")[1:]),
        (40001, b"\x00" + raw_frame(1, 1, 1, 1.0, b"a")[1:]),
        (40001, b"\x07\x00"),
        (40002, raw_frame(2, 1, 1, 1.0, b"a", pad=b"\x01")),
        (40002, raw_frame(4, 1, 1, 1.0, b"a", pad=b"\x00\x00\xff")),
        (40003, bytes([1, 0, 0x0F]) + b"\x00" * 8),
        (40003, bytes([2, 0, 0x01, 0x08]) + b"\x00" * 8),
        (40003, bytes([4, 0, 0, 0, 0x00, 0x08, 0x01, 0x00]) + b"\x00" * 8),
        (40004, raw_frame(2, 1, 1, 1.0, b"t", resv=1)),
        (40005, raw_frame(2, 1, 1, float("nan"), b"t")),
        (40005, raw_frame(4, 1, 1, float("inf"), b"t")),
        (40005, raw_frame(1, 1, 1, float("-inf"), b"t")),
        (40006, raw_frame(1, 9, 1, 1.0, b"t") + raw_frame(1, 8, 1, 1.0, b"u")),
    ]
    for code, chunk in bad:
        for parts in ([chunk], [chunk[i:i + 1] for i in range(len(chunk))]):
            try:
                core.parse(parts)
                fail("畸形帧 %d 未报错" % code)
            except ValueError as e:
                if not e.args or e.args[0] != code:
                    fail("畸形帧错误码 %r 期望 %d" % (e.args[:1], code))
            except Exception as e:  # noqa: BLE001
                fail("畸形帧抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))
    verify(run(cases.split(good, "byte")), exact(good), "坏帧之后复算")

    # 六、尾部截断：任意前缀都只丢弃尾部残帧，不报错
    raw, _k = cases.stream("mixed", 21)
    for cut in (0, 1, 2, 5, 11, 13, 17, len(raw) - 1, len(raw)):
        verify(run([raw[:cut]]), exact(raw[:cut]), "截断%d" % cut)

    # 七、资源：4 KB / 1 MB / 4 MB 三档，新增内存峰值与暂存峰值
    small = cases.stream("w1", 3)[0][:4096]
    mid = cases.stream("bulk", 4)[0][:1 << 20]
    bulk = cases.stream("huge", 5)[0][:4 << 20]
    for name, blob in (("4KB", small), ("1MB", mid), ("4MB", bulk)):
        core.reset_stats()
        got, peak = peak_of(lambda: core.parse([blob]))
        st = core.stats()
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        if st.get("staging", 0) > MEM_MAX:
            fail("%s 暂存峰值 %d 字节超过 %d" % (name, st["staging"], MEM_MAX))
        if st.get("bytes", 0) != len(blob):
            fail("%s 已消费字节 %r != %d" % (name, st.get("bytes"), len(blob)))
        verify(got, exact(blob), "资源/" + name)

    # 八、性能：与只读参照比吞吐，且规模放大 10 倍后每字节耗时涨幅 ≤10%
    perf = b"".join(cases.frame(2, i, i % 4, 0.5, cases.tag_bytes(0x41, 1000))
                    for i in range(64))
    perf10 = b"".join(cases.frame(2, i, i % 4, 0.5, cases.tag_bytes(0x41, 1000))
                      for i in range(640))
    tb, tn = best_pair(lambda: witness.parse([perf]), lambda: core.parse([perf]))
    verify(core.parse([perf]), exact(perf), "性能档")
    verify(core.parse([perf]), witness.parse([perf]), "性能档/只读参照")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.3f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    core.parse([perf])
    core.parse([perf10])
    t_small, t_big = per_unit_pair(lambda: core.parse([perf]),
                                   lambda: core.parse([perf10]), len(perf),
                                   len(perf10), reps=15)
    no_drop(t_small, t_big, "每字节")

    # 九、稳定性：8 线程并发结果与单线程一致
    docs = []
    for case in ("w1", "w2", "w4", "mixed"):
        raw, _k = cases.stream(case, 41)
        docs.append((raw, exact(raw)))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                raw, exp = docs[(k + r) % len(docs)]
                verify(run(cases.split(raw, "random", seed=k + 1, k=7)), exp,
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
    for raw, exp in docs:
        verify(run(cases.split(raw, "byte")), exp, "并发后复算")

    # 十、工具链
    import bench
    bench.main()
    print("OK streamevt")
    sys.exit(0)


if __name__ == "__main__":
    main()
