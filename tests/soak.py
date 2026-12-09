"""장시간 반복 실행 테스트.  python -m tests.soak --seconds 600

실제 HTTP 경로(로컬 서버 + gzip + BoundedFetcher)로 전체 파이프라인을 반복하며
RSS / tracemalloc / fd / 스레드 수를 주기적으로 기록한다.
"""
import argparse
import gc
import io
import threading
import time
import tracemalloc

from weather_avg.http import BoundedFetcher
from weather_avg.report import write_report
from tests import fixtures as fx
from tests.harness import fixture_map, make_engine
from tests.localserver import LocalServer, direct_opener, fd_count


def rss_kib():
    with open("/proc/self/status") as fh:
        for line in fh:
            if line.startswith(("VmRSS", "VmHWM")) and line.startswith("VmRSS"):
                return int(line.split()[1])


def hwm_kib():
    with open("/proc/self/status") as fh:
        for line in fh:
            if line.startswith("VmHWM"):
                return int(line.split()[1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=120)
    ap.add_argument("--sample", type=float, default=None)
    a = ap.parse_args()
    sample = a.sample or max(a.seconds / 10, 1)
    routes = {f"/{n}/{i}": t.encode() for (n, i), t in fixture_map().items()}
    rows = []
    with LocalServer(routes) as srv, BoundedFetcher(opener=direct_opener(), retries=0) as f:
        e = make_engine(f, srv.base)
        out = io.StringIO()
        tracemalloc.start()
        t0 = nxt = time.monotonic()
        n = 0
        while True:
            e.run_once(fx.NOW)
            if e.ok_count != 5:
                raise SystemExit(f"source failure at iter {n}: {[(s.name, s.detail) for s in e.status]}")
            out.seek(0); out.truncate()
            write_report(e, out)
            n += 1
            now = time.monotonic()
            if now >= nxt or now - t0 >= a.seconds:
                gc.collect()
                cur, peak = tracemalloc.get_traced_memory()
                rows.append((now - t0, n, rss_kib(), cur // 1024, peak // 1024, fd_count(), threading.active_count()))
                r = rows[-1]
                print(f"t={r[0]:6.0f}s iter={r[1]:6d} RSS={r[2]:6d}KiB traced={r[3]:5d}KiB "
                      f"traced_peak={r[4]:5d}KiB fd={r[5]} threads={r[6]}", flush=True)
                nxt = now + sample
                if now - t0 >= a.seconds:
                    break
        tracemalloc.stop()
    first, last = rows[1] if len(rows) > 1 else rows[0], rows[-1]
    print(f"\n반복 {n}회, RSS {first[2]}→{last[2]} KiB (Δ{last[2] - first[2]:+d}), "
          f"traced {first[3]}→{last[3]} KiB, 최대 RSS(VmHWM) {hwm_kib()} KiB, gc.garbage={len(gc.garbage)}")


if __name__ == "__main__":
    main()
