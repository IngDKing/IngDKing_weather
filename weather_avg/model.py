"""고정 크기 그리드와 사이트 평균 누적기.

모든 버퍼는 생성 시 1회 할당되고 reset()으로 재사용된다(재할당 없음).
"""
from __future__ import annotations

import math
from array import array
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9), "KST")
DAYS = 14
HOURS = DAYS * 24

# 시간별 지표
T, H, W, P = 0, 1, 2, 3          # 기온 °C, 습도 %, 풍속 m/s, 강수량 mm/h
NM = 4
# 일별 지표
TMIN, TMAX, DPRECIP, DHUM, DWIND = 0, 1, 2, 3, 4
ND = 5

NAN = float("nan")
_isnan = math.isnan

MAX_INTERP_GAP_H = 6             # 순간값 선형보간 최대 간격
MIN_DAY_COVERAGE = 18            # 일별 기온/습도/풍속 산출 최소 시간 수
MIN_DAY_PRECIP_COVERAGE = 21     # 일별 강수 합계 산출 최소 시간 수


class TimeBase:
    """오늘 00:00 KST 기준 슬롯 계산."""

    __slots__ = ("start_date", "start_ordinal", "start_epoch", "now_slot")

    def __init__(self, now: datetime | None = None) -> None:
        now = (now or datetime.now(KST)).astimezone(KST)
        self.start_date = now.date()
        self.start_ordinal = self.start_date.toordinal()
        self.start_epoch = datetime(now.year, now.month, now.day, tzinfo=KST).timestamp()
        self.now_slot = int((now.timestamp() - self.start_epoch) // 3600)

    def slot(self, epoch: float) -> int:
        return int((epoch - self.start_epoch) // 3600)

    def day_index(self, d: date) -> int:
        return d.toordinal() - self.start_ordinal

    def slot_label(self, slot: int) -> tuple[date, int]:
        return date.fromordinal(self.start_ordinal + slot // 24), slot % 24


class SourceGrid:
    """소스 1개분 스테이징 버퍼. 소스 간 재사용."""

    __slots__ = ("tb", "hourly", "daily", "_h_tpl", "_d_tpl")

    def __init__(self, tb: TimeBase) -> None:
        self.tb = tb
        self._h_tpl = array("d", [NAN]) * (HOURS * NM)
        self._d_tpl = array("d", [NAN]) * (DAYS * ND)
        self.hourly = array("d", self._h_tpl)
        self.daily = array("d", self._d_tpl)

    def reset(self, tb: TimeBase | None = None) -> None:
        if tb is not None:
            self.tb = tb
        self.hourly[:] = self._h_tpl     # 제자리 복사, 새 배열 없음
        self.daily[:] = self._d_tpl

    # ---- 입력 ----
    def set_point(self, epoch: float, temp=None, hum=None, wind=None, precip=None) -> None:
        s = self.tb.slot(epoch)
        if 0 <= s < HOURS:
            b = s * NM
            h = self.hourly
            if temp is not None:
                h[b + T] = temp
            if hum is not None:
                h[b + H] = hum
            if wind is not None:
                h[b + W] = wind
            if precip is not None:
                h[b + P] = precip

    def add_precip_span(self, start_epoch: float, hours: int, amount: float) -> None:
        """구간(start ~ start+hours) 강수 총량을 시간당 균등 분배. 1h 값이 이미 있으면 유지."""
        if hours <= 0 or amount is None:
            return
        per = amount / hours
        s0 = self.tb.slot(start_epoch)
        h = self.hourly
        for s in range(max(s0, 0), min(s0 + hours, HOURS)):
            i = s * NM + P
            if _isnan(h[i]):
                h[i] = per

    def set_daily(self, d: date, tmin=None, tmax=None, precip=None, hum=None, wind=None) -> None:
        di = self.tb.day_index(d)
        if 0 <= di < DAYS:
            b = di * ND
            dl = self.daily
            for idx, v in ((TMIN, tmin), (TMAX, tmax), (DPRECIP, precip), (DHUM, hum), (DWIND, wind)):
                if v is not None:
                    dl[b + idx] = v

    # ---- 후처리 ----
    def fill_gaps(self, max_gap: int = MAX_INTERP_GAP_H) -> None:
        """기온/습도/풍속의 짧은 결측을 선형보간(추가 메모리 없음)."""
        h = self.hourly
        for m in (T, H, W):
            prev_s = -1
            for s in range(HOURS):
                v = h[s * NM + m]
                if _isnan(v):
                    continue
                if prev_s >= 0 and 1 < s - prev_s <= max_gap:
                    pv = h[prev_s * NM + m]
                    span = s - prev_s
                    for k in range(1, span):
                        h[(prev_s + k) * NM + m] = pv + (v - pv) * k / span
                prev_s = s

    def finalize(self) -> tuple[int, int]:
        """시간값으로 빠진 일별값 산출. (시간 커버리지, 일 커버리지) 반환."""
        h, dl = self.hourly, self.daily
        now_slot = self.tb.now_slot
        hours_cov = 0
        for s in range(HOURS):
            b = s * NM
            if not (_isnan(h[b]) and _isnan(h[b + 1]) and _isnan(h[b + 2]) and _isnan(h[b + 3])):
                hours_cov += 1
        for d in range(DAYS):
            lo, hi = d * 24, d * 24 + 24
            avail = hi - max(lo, now_slot)
            if avail <= 0:
                continue
            if avail < 24:   # 오늘(남은 시간만): 예보가 다음 정시부터 시작하므로 1시간 허용
                need = need_p = max(1, avail - 1)
            else:
                need, need_p = MIN_DAY_COVERAGE, MIN_DAY_PRECIP_COVERAGE
            tmin, tmax = math.inf, -math.inf
            nt = nh = nw = np_ = 0
            sh = sw = sp = 0.0
            for s in range(lo, hi):
                b = s * NM
                v = h[b + T]
                if not _isnan(v):
                    nt += 1
                    if v < tmin:
                        tmin = v
                    if v > tmax:
                        tmax = v
                v = h[b + H]
                if not _isnan(v):
                    nh += 1; sh += v
                v = h[b + W]
                if not _isnan(v):
                    nw += 1; sw += v
                v = h[b + P]
                if not _isnan(v):
                    np_ += 1; sp += v
            b = d * ND
            if nt >= need and _isnan(dl[b + TMIN]):
                dl[b + TMIN] = tmin
            if nt >= need and _isnan(dl[b + TMAX]):
                dl[b + TMAX] = tmax
            if nh >= need and _isnan(dl[b + DHUM]):
                dl[b + DHUM] = sh / nh
            if nw >= need and _isnan(dl[b + DWIND]):
                dl[b + DWIND] = sw / nw
            if np_ >= need_p and _isnan(dl[b + DPRECIP]):
                dl[b + DPRECIP] = sp
        days_cov = 0
        for d in range(DAYS):
            b = d * ND
            if any(not _isnan(dl[b + i]) for i in range(ND)):
                days_cov += 1
        return hours_cov, days_cov


class Aggregator:
    """사이트 평균 누적기(합/개수). 고정 크기, reset()으로 재사용."""

    __slots__ = ("h_sum", "h_cnt", "d_sum", "d_cnt", "_hz", "_hzc", "_dz", "_dzc")

    def __init__(self) -> None:
        self._hz = array("d", [0.0]) * (HOURS * NM)
        self._hzc = array("H", [0]) * (HOURS * NM)
        self._dz = array("d", [0.0]) * (DAYS * ND)
        self._dzc = array("H", [0]) * (DAYS * ND)
        self.h_sum = array("d", self._hz)
        self.h_cnt = array("H", self._hzc)
        self.d_sum = array("d", self._dz)
        self.d_cnt = array("H", self._dzc)

    def reset(self) -> None:
        self.h_sum[:] = self._hz
        self.h_cnt[:] = self._hzc
        self.d_sum[:] = self._dz
        self.d_cnt[:] = self._dzc

    def merge(self, g: SourceGrid) -> None:
        hs, hc, src = self.h_sum, self.h_cnt, g.hourly
        for i in range(HOURS * NM):
            v = src[i]
            if not _isnan(v):
                hs[i] += v
                hc[i] += 1
        ds, dc, dsrc = self.d_sum, self.d_cnt, g.daily
        for i in range(DAYS * ND):
            v = dsrc[i]
            if not _isnan(v):
                ds[i] += v
                dc[i] += 1

    def hourly(self, slot: int, m: int) -> tuple[float, int]:
        i = slot * NM + m
        n = self.h_cnt[i]
        return (self.h_sum[i] / n, n) if n else (NAN, 0)

    def daily(self, day: int, m: int) -> tuple[float, int]:
        i = day * ND + m
        n = self.d_cnt[i]
        return (self.d_sum[i] / n, n) if n else (NAN, 0)
