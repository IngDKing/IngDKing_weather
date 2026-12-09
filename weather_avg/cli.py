"""명령행 진입점.

  python -m weather_avg                      # 1/3/7/10/14일 전체, 시간별은 14일 모두
  python -m weather_avg --period 3           # 3일 예측만
  python -m weather_avg --hourly-days 1      # 시간별은 오늘만
  python -m weather_avg --repeat 0 --interval 1800   # 30분마다 무한 반복
"""
from __future__ import annotations

import argparse
import gc
import logging
import logging.handlers
import signal
import sys
import threading

from .engine import Engine
from .http import DEFAULT_MAX_BYTES, BoundedFetcher
from .report import PERIODS, write_report

log = logging.getLogger("weather_avg")


def _setup_logging(path: str | None, verbose: bool) -> None:
    root = logging.getLogger()
    if getattr(root, "_weather_avg_configured", False):   # 중복 핸들러 방지
        return
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    err = logging.StreamHandler(sys.stderr)
    err.setLevel(logging.INFO if verbose else logging.WARNING)
    err.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
    root.addHandler(err)
    if path:
        fh = logging.handlers.RotatingFileHandler(path, maxBytes=1 << 20, backupCount=3, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root.addHandler(fh)
    root._weather_avg_configured = True


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="weather_avg", description="서울 다중 사이트 평균 기상 예측 (텍스트)")
    p.add_argument("--period", choices=[str(x) for x in PERIODS] + ["all"], default="all")
    p.add_argument("--hourly-days", type=int, default=None, help="시간별 표를 출력할 일수(기본: 기간 전체)")
    p.add_argument("--repeat", type=int, default=1, help="실행 횟수(0=무한)")
    p.add_argument("--interval", type=float, default=1800.0, help="반복 간격(초)")
    p.add_argument("--timeout", type=float, default=15.0)
    p.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES, help="응답 1건 최대 바이트")
    p.add_argument("--log", default="weather_avg.log", help="로그 파일(빈 문자열이면 파일 로그 없음)")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    _setup_logging(args.log or None, args.verbose)
    period = None if args.period == "all" else int(args.period)
    stop = threading.Event()
    old = signal.signal(signal.SIGTERM, lambda *_: stop.set())
    rc = 0
    try:
        with BoundedFetcher(max_bytes=args.max_bytes, timeout=args.timeout) as fetcher:
            eng = Engine(fetcher)
            n = 0
            while not stop.is_set():
                eng.run_once()
                write_report(eng, sys.stdout, period, args.hourly_days)
                sys.stdout.flush()
                rc = 0 if eng.ok_count else 2
                n += 1
                if args.repeat and n >= args.repeat:
                    break
                gc.collect()
                stop.wait(args.interval)
    except KeyboardInterrupt:
        log.warning("사용자 중단")
        rc = 130
    except MemoryError:
        log.critical("메모리 부족으로 종료")
        rc = 3
    except Exception:  # 예기치 못한 오류: 기록 후 안전 종료
        log.exception("예기치 못한 오류로 종료")
        rc = 1
    finally:
        signal.signal(signal.SIGTERM, old)
        logging.shutdown()
    return rc
