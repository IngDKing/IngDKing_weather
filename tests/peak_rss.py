"""프로그램 자체 최대 RSS 측정(새 프로세스, tracemalloc 없음).
  python -m tests.peak_rss typical   # 픽스처 크기 응답
  python -m tests.peak_rss worst     # 상한(2MiB)에 가까운 응답을 실제 HTTP로 수신·파싱
"""
import io
import json
import sys

from weather_avg.http import DEFAULT_MAX_BYTES, BoundedFetcher
from weather_avg.report import write_report
from tests import fixtures as fx
from tests.harness import fixture_map, make_engine
from tests.localserver import LocalServer, direct_opener


def hwm():
    for line in open("/proc/self/status"):
        if line.startswith(("VmHWM", "VmRSS")):
            yield line.split(":")[0], int(line.split()[1])


def main(mode):
    texts = fixture_map()
    if mode == "worst":   # yr 응답을 상한 직전까지 키움(시계열 항목 반복)
        d = json.loads(texts[("yr.no", 0)])
        ts = d["properties"]["timeseries"]
        one = len(json.dumps(ts[0])) + 2
        d["properties"]["timeseries"] = ts * (int(DEFAULT_MAX_BYTES * 0.93) // one // len(ts))
        texts[("yr.no", 0)] = json.dumps(d)
        del d, ts
    sizes = {k: len(v.encode()) for k, v in texts.items()}
    routes = {f"/{n}/{i}": t.encode() for (n, i), t in texts.items()}
    del texts
    base = dict(hwm())
    with LocalServer(routes) as srv, BoundedFetcher(opener=direct_opener(), retries=0) as f:
        e = make_engine(f, srv.base)
        e.run_once(fx.NOW)
        write_report(e, io.StringIO())
        ok = e.ok_count
    after = dict(hwm())
    print(f"{mode}: 최대 응답 {max(sizes.values()) / 1024:.0f} KiB, 정상 소스 {ok}, "
          f"실행 전 RSS {base['VmRSS']} KiB → 최대 RSS(VmHWM) {after['VmHWM']} KiB "
          f"(실행 중 증가 {after['VmHWM'] - base['VmRSS']} KiB, 로컬 서버·응답 사본 포함)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "typical")
