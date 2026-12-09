"""수집 엔진: 소스를 순차 처리하고 사이트 평균을 누적한다.

Engine은 장시간 실행 시 재사용된다. 실행마다 새로 만드는 객체는
TimeBase 1개와 상태 레코드(소스 수만큼)뿐이며, 이전 실행분은 덮어써져 회수된다.
"""
from __future__ import annotations

import gc
import json
import logging
from datetime import datetime

from .http import BoundedFetcher, FetchError
from .model import Aggregator, SourceGrid, TimeBase
from .sources import SkipSource, Source, default_sources

log = logging.getLogger(__name__)


class SourceStatus:
    __slots__ = ("name", "state", "hours", "days", "detail")

    def __init__(self, name, state, hours=0, days=0, detail=""):
        self.name, self.state, self.hours, self.days, self.detail = name, state, hours, days, detail


class Engine:
    def __init__(self, fetcher: BoundedFetcher, sources: list[Source] | None = None) -> None:
        self.fetcher = fetcher
        self.sources = sources if sources is not None else default_sources()
        self.tb = TimeBase()
        self.grid = SourceGrid(self.tb)
        self.agg = Aggregator()
        self.status: list[SourceStatus] = []
        self.generated_at: datetime | None = None

    @property
    def ok_count(self) -> int:
        return sum(1 for s in self.status if s.state == "ok")

    def run_once(self, now: datetime | None = None) -> None:
        self.tb = TimeBase(now)
        self.generated_at = now
        self.agg.reset()
        self.status.clear()
        for src in self.sources:
            self.status.append(self._run_source(src))

    def _run_source(self, src: Source) -> SourceStatus:
        g = self.grid
        g.reset(self.tb)
        text = None
        try:
            for idx, req in enumerate(src.requests()):
                text = self.fetcher.fetch_text(req)
                src.parse(idx, text, g)
                text = None                      # 응답 문자열 참조 즉시 해제
            g.fill_gaps()
            hours, days = g.finalize()
            if hours == 0 and days == 0:
                return SourceStatus(src.name, "empty", detail="예보 범위 내 데이터 없음")
            self.agg.merge(g)
            return SourceStatus(src.name, "ok", hours, days)
        except SkipSource as e:
            log.info("%s skipped: %s", src.name, e)
            return SourceStatus(src.name, "skip", detail=str(e))
        except FetchError as e:
            log.warning("%s fetch failed: %s", src.name, e)
            return SourceStatus(src.name, "error", detail=str(e))
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as e:
            # json.JSONDecodeError 는 ValueError 하위. 부분 데이터는 merge 전이므로 섞이지 않음.
            kind = "JSON 오류" if isinstance(e, json.JSONDecodeError) else "응답 구조 불일치"
            log.warning("%s parse failed: %s: %r", src.name, kind, e)
            return SourceStatus(src.name, "error", detail=f"{kind}: {type(e).__name__} {e}")
        except MemoryError:
            text = None
            gc.collect()
            log.error("%s: MemoryError — 소스 건너뜀", src.name)
            return SourceStatus(src.name, "error", detail="메모리 부족")
        finally:
            text = None
