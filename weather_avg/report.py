"""텍스트 리포트. 스트림에 한 줄씩 기록(전체 문자열 누적 없음)."""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from .engine import Engine
from .model import DAYS, DHUM, DPRECIP, DWIND, H, KST, P, T, TMAX, TMIN, W

PERIODS = (1, 3, 7, 10, 14)
_WD = "월화수목금토일"
_NAN4 = (float("nan"),) * 4
_STATE = {"ok": "정상", "skip": "건너뜀", "error": "실패", "empty": "자료없음"}


def _v(x: float, w: int = 5, p: int = 1) -> str:
    return f"{'-':>{w}}" if math.isnan(x) else f"{x:{w}.{p}f}"


def _d(cur: float, prev: float) -> str:
    if math.isnan(cur) or math.isnan(prev):
        return "(   - )"
    return f"({cur - prev:+5.1f})"


def write_report(e: Engine, out, period: int | None = None, hourly_days: int | None = None) -> None:
    tb, agg = e.tb, e.agg
    w = out.write
    gen = (e.generated_at or datetime.now(KST)).astimezone(KST)
    w(f"=== 서울 기상 예측 (사이트 평균) | 생성 {gen:%Y-%m-%d %H:%M} KST ===\n")
    w("[소스]\n")
    for s in e.status:
        extra = f"시간 {s.hours}h, 일 {s.days}일" if s.state == "ok" else s.detail
        w(f"  {s.name:<13}{_STATE.get(s.state, s.state):<5} {extra}\n")
    if e.ok_count == 0:
        w("!! 사용 가능한 소스가 없어 예측값을 계산할 수 없습니다.\n")
        return

    periods = PERIODS if period is None else (period,)
    max_days = max(periods)
    w("\n[기간 요약]  기온 °C | 강수 mm(합계) | 습도 % | 풍속 m/s\n")
    w("  기간   최저   최고   평균   강수합  습도  풍속  자료일수\n")
    for n in periods:
        tmin, tmax = math.inf, -math.inf
        st = ct = 0.0
        sp = sh = sw = 0.0
        cp = ch = cw = 0
        days_with = 0
        for d in range(n):
            a, _ = agg.daily(d, TMIN)
            b, _ = agg.daily(d, TMAX)
            p, _ = agg.daily(d, DPRECIP)
            hh, _ = agg.daily(d, DHUM)
            ww, _ = agg.daily(d, DWIND)
            if not all(math.isnan(x) for x in (a, b, p, hh, ww)):
                days_with += 1
            if not math.isnan(a):
                tmin = min(tmin, a)
            if not math.isnan(b):
                tmax = max(tmax, b)
            if not math.isnan(p):
                sp += p; cp += 1
            if not math.isnan(hh):
                sh += hh; ch += 1
            if not math.isnan(ww):
                sw += ww; cw += 1
            for s in range(d * 24, d * 24 + 24):
                t, _ = agg.hourly(s, T)
                if not math.isnan(t):
                    st += t; ct += 1
        nan = float("nan")
        w(f"  {n:>2}일 {_v(tmin if tmin != math.inf else nan, 6)} {_v(tmax if tmax != -math.inf else nan, 6)}"
          f" {_v(st / ct if ct else nan, 6)} {_v(sp if cp else nan, 7)} {_v(sh / ch if ch else nan, 5, 0)}"
          f" {_v(sw / cw if cw else nan, 5)}  {days_with}/{n}\n")

    w("\n[일별]  (n=기여 사이트 수: 최저/최고/강수)\n")
    w("  날짜         최저   최고    강수  습도  풍속  n\n")
    for d in range(min(max_days, DAYS)):
        day = tb.start_date + timedelta(days=d)
        a, na = agg.daily(d, TMIN)
        b, nb = agg.daily(d, TMAX)
        p, np_ = agg.daily(d, DPRECIP)
        hh, _ = agg.daily(d, DHUM)
        ww, _ = agg.daily(d, DWIND)
        w(f"  {day:%m-%d}({_WD[day.weekday()]}) {_v(a, 6)} {_v(b, 6)} {_v(p, 7)} {_v(hh, 5, 0)}"
          f" {_v(ww, 5)}  {na}/{nb}/{np_}\n")

    hd = max_days if hourly_days is None else max(0, min(hourly_days, max_days))
    if hd:
        w("\n[시간별]  값(직전 시간 대비 변화량) | n=기온/습도/풍속/강수 기여 사이트 수\n")
    prev = [float("nan")] * 4                     # 재사용 리스트
    for d in range(hd):
        day = tb.start_date + timedelta(days=d)
        w(f"-- {day:%Y-%m-%d}({_WD[day.weekday()]})  시각  기온°C        습도%         풍속m/s       강수mm\n")
        any_line = False
        for hr in range(24):
            s = d * 24 + hr
            vals = [agg.hourly(s, m) for m in (T, H, W, P)]
            if s < tb.now_slot or all(n == 0 for _, n in vals):
                prev[:] = _NAN4                   # 표시하지 않은 시간과는 변화량 비교 안 함
                continue
            any_line = True
            parts = [f"{_v(v)}{_d(v, prev[i])}" for i, (v, _) in enumerate(vals)]
            ns = "/".join(str(n) for _, n in vals)
            w(f"   {hr:02d}시  " + "  ".join(parts) + f"  n={ns}\n")
            prev[:] = [v for v, _ in vals]
        if not any_line:
            w("   (시간별 자료 없음)\n")
