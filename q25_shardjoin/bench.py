
import time

import cases
import core


def main():
    for case in ("uniform", "rounds", "skew", "disjoint", "single", "tomb"):
        lb, rb = cases.pair(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.join(lb, rb)
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s blocks=%d/%d shards=%d dropped=%d deepest=%d skip=%r ms=%.3f "
              "total=%.17g digest=%08x"
              % (case, len(lb), len(rb), got["shards"], got["dropped"],
                 got["deepest"], st["skip"], dt, got["total"], got["digest"]))
    lb = [cases.side(1200, 12)]
    rb = [cases.side(1200, 13)]
    best = 0.0
    for _ in range(3):
        t0 = time.perf_counter()
        core.join(lb, rb)
        dt = time.perf_counter() - t0
        rate = 2400 / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("bulk records=2400 records_per_s=%.0f" % best)
    print("done")


if __name__ == "__main__":
    main()
