"""반복 실행 메모리 누수 테스트(오프라인)."""
import gc
import io
import threading
import tracemalloc
import unittest

from weather_avg.http import BoundedFetcher
from weather_avg.report import write_report
from tests import fixtures as fx
from tests.harness import FakeFetcher, fixture_map, make_engine
from tests.localserver import LocalServer, direct_opener, fd_count

WARMUP, ITER = 200, 1000
LIMIT = 16 * 1024     # 안정화 후 측정 창에서 허용 증가량


def _measure(step, warmup, iters):
    """추적을 켠 상태로 warmup 창을 돈 뒤(1회성 버퍼 재할당·캐시 안정화),
    다음 iters 창 동안의 증가량만 측정 → 지속적 증가(누수)만 검출."""
    tracemalloc.start()
    try:
        for _ in range(warmup):
            step()
        gc.collect()
        base = tracemalloc.get_traced_memory()[0]
        tracemalloc.reset_peak()
        for _ in range(iters):
            step()
        gc.collect()
        cur, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return cur - base, peak - base


class LeakTest(unittest.TestCase):
    def test_engine_report_loop(self):
        e = make_engine(FakeFetcher(fixture_map()))
        out = io.StringIO()

        def step():
            e.run_once(fx.NOW)
            out.seek(0); out.truncate()
            write_report(e, out)

        growth, peak = _measure(step, WARMUP, ITER)
        print(f"\n[leak] engine+report x{ITER}: growth={growth} B, peak-over-base={peak / 1024:.0f} KiB")
        self.assertLess(growth, LIMIT)
        self.assertEqual(gc.garbage, [])

    def test_http_pipeline_loop(self):
        routes = {f"/{n}/{i}": t.encode() for (n, i), t in fixture_map().items()}
        with LocalServer(routes) as srv, BoundedFetcher(opener=direct_opener(), retries=0) as f:
            e = make_engine(f, srv.base)
            out = io.StringIO()

            def step():
                e.run_once(fx.NOW)
                assert e.ok_count == 5, [(s.name, s.detail) for s in e.status]
                out.seek(0); out.truncate()
                write_report(e, out, hourly_days=1)

            for _ in range(10):
                step()
            fd0, th0 = fd_count(), threading.active_count()
            growth, peak = _measure(step, 400, 200)   # urllib 내부 캐시 안정화(약 400회) 후 측정
            fd1, th1 = fd_count(), threading.active_count()
        print(f"\n[leak] http pipeline x200: growth={growth} B, peak-over-base={peak / 1024:.0f} KiB, "
              f"fd {fd0}->{fd1}, threads {th0}->{th1}")
        self.assertLess(growth, LIMIT)
        self.assertLessEqual(fd1 - fd0, 2)
        self.assertLessEqual(th1 - th0, 2)


if __name__ == "__main__":
    unittest.main()
