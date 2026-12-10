
import time

import cases
import core


def main():
    for case in ("tiny", "boundary", "jitter", "gaps", "markers", "padded",
                 "horizon", "numeric"):
        raw, k = cases.stream(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.rollup(cases.split(raw, "whole"))
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s bytes=%d samples=%d shards=%d skip=%r ms=%.3f total=%.17g "
              "max=%.17g bins=%s"
              % (case, len(raw), got["samples"], got["shards"], st["skip"], dt,
                 got["total"], got["max_shard"], got["bins"]))
    raw, k = cases.stream("long", 12)
    best = 0.0
    for _ in range(3):
        t0 = time.perf_counter()
        core.rollup(cases.split(raw, "whole"))
        dt = time.perf_counter() - t0
        rate = (len(raw) // 12) / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("long samples=%d samples_per_s=%.0f" % (len(raw) // 12, best))
    print("done")


if __name__ == "__main__":
    main()
