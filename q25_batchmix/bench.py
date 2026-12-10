
import time

import cases
import core


def main():
    for case in ("mix", "int8", "int16", "f32", "marker", "cancel", "subnormal"):
        blobs = cases.streams(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.accumulate(blobs)
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s batches=%d n=%d by_width=%s skip=%r ms=%.3f sum=%.17g "
              "mean=%.17g m2=%.17g"
              % (case, len(blobs), got["n"], got["by_width"], st["skip"], dt,
                 got["sum"], got["mean"], got["m2"]))
    blobs = cases.streams("bulk", 12)
    best = 0.0
    n = 0
    for _ in range(3):
        t0 = time.perf_counter()
        got = core.accumulate(blobs)
        dt = time.perf_counter() - t0
        n = got["n"]
        rate = n / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("bulk n=%d elements_per_s=%.0f" % (n, best))
    print("done")


if __name__ == "__main__":
    main()
