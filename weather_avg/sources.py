"""사이트별 어댑터: 요청 생성 + 응답 파싱 → SourceGrid.

파서는 JSON 파싱 결과를 지역변수로만 들고 있으며 함수 종료와 함께 해제된다.
키가 필요한 소스는 환경변수가 없으면 건너뛴다(SkipSource).

주의: 아래 응답 구조는 각 서비스의 공개 문서/알려진 형식을 기준으로 작성했다.
개발 환경의 네트워크 차단으로 실제 응답과 대조하지 못했다(README '검증 현황' 참고).
"""
from __future__ import annotations

import json
import math
import os
from datetime import date, datetime

from .http import Request
from .model import KST, SourceGrid

SEOUL_LAT, SEOUL_LON = 37.5665, 126.9780


class SkipSource(Exception):
    """설정 부족 등으로 이번 실행에서 건너뜀(오류 아님)."""


def _f(x):
    """숫자 또는 None."""
    if x is None or isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _kmh(x):
    v = _f(x)
    return None if v is None else v / 3.6


def _epoch_iso(s: str) -> float:
    return datetime.fromisoformat(s).timestamp()


def _kst_date_from_epoch(e: float) -> date:
    return datetime.fromtimestamp(e, KST).date()


def _mean(*vals):
    xs = [v for v in vals if v is not None]
    return sum(xs) / len(xs) if xs else None


class Source:
    name = "base"
    site = ""

    def requests(self):  # -> iterable[Request]
        raise NotImplementedError

    def parse(self, idx: int, text: str, g: SourceGrid) -> None:
        raise NotImplementedError


# ---------------------------------------------------------------- yr.no (MET Norway)
class YrSource(Source):
    """yr.no 의 예보 원천인 MET Norway Locationforecast 2.0 (약 9일, 1h→6h 간격)."""
    name = "yr.no"
    site = "api.met.no"

    def requests(self):
        contact = os.environ.get("WEATHER_AVG_CONTACT", "").strip()
        ua = "weather-avg/1.0" + (f" {contact}" if contact else "")
        yield Request(f"https://api.met.no/weatherapi/locationforecast/2.0/compact"
                      f"?lat={SEOUL_LAT:.4f}&lon={SEOUL_LON:.4f}", {"User-Agent": ua})

    def parse(self, idx, text, g):
        ts = json.loads(text)["properties"]["timeseries"]
        for item in ts:
            e = _epoch_iso(item["time"])
            data = item["data"]
            det = data["instant"]["details"]
            p1 = (data.get("next_1_hours") or {}).get("details", {}).get("precipitation_amount")
            g.set_point(e, _f(det.get("air_temperature")), _f(det.get("relative_humidity")),
                        _f(det.get("wind_speed")), _f(p1))
            if p1 is None:
                for key, hrs in (("next_6_hours", 6), ("next_12_hours", 12)):
                    pv = _f((data.get(key) or {}).get("details", {}).get("precipitation_amount"))
                    if pv is not None:
                        g.add_precip_span(e, hrs, pv)
                        break


# ---------------------------------------------------------------- BBC Weather
class BbcSource(Source):
    """BBC Weather 집계 예보(14일). 강수량(mm) 미제공 → 기온/습도/풍속만 기여."""
    name = "BBC"
    site = "weather-broker-cdn.api.bbci.co.uk"

    def requests(self):
        yield Request("https://weather-broker-cdn.api.bbci.co.uk/en/forecast/aggregated/1835848")

    def parse(self, idx, text, g):
        for fc in json.loads(text)["forecasts"]:
            for r in (fc.get("detailed") or {}).get("reports") or ():
                d, hh = r["localDate"], r["timeslot"]
                e = datetime.fromisoformat(f"{d}T{hh}").replace(tzinfo=KST).timestamp()
                g.set_point(e, _f(r.get("temperatureC")), _f(r.get("humidity")),
                            _kmh(r.get("windSpeedKph")))
            s = (fc.get("summary") or {}).get("report")
            if s and s.get("localDate"):
                g.set_daily(date.fromisoformat(s["localDate"]),
                            tmin=_f(s.get("minTempC")), tmax=_f(s.get("maxTempC")))


# ---------------------------------------------------------------- AccuWeather (공식 API)
class AccuWeatherSource(Source):
    """AccuWeather 공식 API(무료 키: 일별 5일 + 시간별 12시간). ACCUWEATHER_API_KEY 필요."""
    name = "AccuWeather"
    site = "dataservice.accuweather.com"
    LOCATION_KEY = "226081"  # Seoul

    def requests(self):
        key = os.environ.get("ACCUWEATHER_API_KEY")
        if not key:
            raise SkipSource("ACCUWEATHER_API_KEY 미설정")
        days = os.environ.get("ACCUWEATHER_DAYS", "5")
        hours = os.environ.get("ACCUWEATHER_HOURS", "12")
        base = "https://dataservice.accuweather.com/forecasts/v1"
        q = f"apikey={key}&metric=true&details=true"
        yield Request(f"{base}/hourly/{hours}hour/{self.LOCATION_KEY}?{q}")
        yield Request(f"{base}/daily/{days}day/{self.LOCATION_KEY}?{q}")

    def parse(self, idx, text, g):
        data = json.loads(text)
        if idx == 0:
            for h in data:
                g.set_point(_epoch_iso(h["DateTime"]),
                            _f((h.get("Temperature") or {}).get("Value")),
                            _f(h.get("RelativeHumidity")),
                            _kmh(((h.get("Wind") or {}).get("Speed") or {}).get("Value")),
                            _f((h.get("TotalLiquid") or {}).get("Value")))
        else:
            for dfc in data["DailyForecasts"]:
                d = datetime.fromisoformat(dfc["Date"]).astimezone(KST).date()
                t = dfc.get("Temperature") or {}
                day, night = dfc.get("Day") or {}, dfc.get("Night") or {}
                pd_ = _f((day.get("TotalLiquid") or {}).get("Value"))
                pn = _f((night.get("TotalLiquid") or {}).get("Value"))
                g.set_daily(
                    d,
                    tmin=_f((t.get("Minimum") or {}).get("Value")),
                    tmax=_f((t.get("Maximum") or {}).get("Value")),
                    precip=None if pd_ is None and pn is None else (pd_ or 0.0) + (pn or 0.0),
                    hum=_mean(_f((day.get("RelativeHumidity") or {}).get("Average")),
                              _f((night.get("RelativeHumidity") or {}).get("Average"))),
                    wind=_mean(_kmh(((day.get("Wind") or {}).get("Speed") or {}).get("Value")),
                               _kmh(((night.get("Wind") or {}).get("Speed") or {}).get("Value"))))


# ---------------------------------------------------------------- weather.com (TWC 공식 API)
class WeatherComSource(Source):
    """The Weather Company API v3. WEATHERCOM_API_KEY 필요."""
    name = "weather.com"
    site = "api.weather.com"

    def requests(self):
        key = os.environ.get("WEATHERCOM_API_KEY")
        if not key:
            raise SkipSource("WEATHERCOM_API_KEY 미설정")
        hourly = os.environ.get("WEATHERCOM_HOURLY", "2day")
        q = f"geocode={SEOUL_LAT:.2f},{SEOUL_LON:.2f}&format=json&units=m&language=ko-KR&apiKey={key}"
        yield Request(f"https://api.weather.com/v3/wx/forecast/hourly/{hourly}?{q}")
        yield Request(f"https://api.weather.com/v3/wx/forecast/daily/15day?{q}")

    def parse(self, idx, text, g):
        d = json.loads(text)
        times = d["validTimeUtc"]
        if idx == 0:
            tt, rh, ws, qpf = (d.get(k) or () for k in ("temperature", "relativeHumidity", "windSpeed", "qpf"))
            for i, e in enumerate(times):
                g.set_point(float(e), _f(_at(tt, i)), _f(_at(rh, i)), _kmh(_at(ws, i)), _f(_at(qpf, i)))
        else:
            tmax, tmin, qpf = (d.get(k) or () for k in ("temperatureMax", "temperatureMin", "qpf"))
            dp = (d.get("daypart") or [{}])[0] or {}
            rh, ws = dp.get("relativeHumidity") or (), dp.get("windSpeed") or ()
            for i, e in enumerate(times):
                g.set_daily(_kst_date_from_epoch(float(e)),
                            tmin=_f(_at(tmin, i)), tmax=_f(_at(tmax, i)), precip=_f(_at(qpf, i)),
                            hum=_mean(_f(_at(rh, 2 * i)), _f(_at(rh, 2 * i + 1))),
                            wind=_mean(_kmh(_at(ws, 2 * i)), _kmh(_at(ws, 2 * i + 1))))


def _at(seq, i):
    return seq[i] if i < len(seq) else None


# ---------------------------------------------------------------- Windy (Point Forecast API)
class WindySource(Source):
    """Windy Point Forecast API v2 (GFS, 3h 간격 약 10일). WINDY_API_KEY 필요."""
    name = "Windy"
    site = "api.windy.com"

    def requests(self):
        key = os.environ.get("WINDY_API_KEY")
        if not key:
            raise SkipSource("WINDY_API_KEY 미설정")
        body = json.dumps({"lat": SEOUL_LAT, "lon": SEOUL_LON,
                           "model": os.environ.get("WINDY_MODEL", "gfs"),
                           "parameters": ["temp", "rh", "wind", "precip"],
                           "levels": ["surface"], "key": key}).encode()
        yield Request("https://api.windy.com/api/point-forecast/v2",
                      {"Content-Type": "application/json"}, body, "POST")

    def parse(self, idx, text, g):
        d = json.loads(text)
        units = d.get("units") or {}
        ts = d["ts"]
        tk, rh = d.get("temp-surface") or (), d.get("rh-surface") or ()
        u, v = d.get("wind_u-surface") or (), d.get("wind_v-surface") or ()
        pr = d.get("past3hprecip-surface") or ()
        t_off = -273.15 if units.get("temp-surface", "K") == "K" else 0.0
        p_mul = 1000.0 if units.get("past3hprecip-surface", "m") == "m" else 1.0
        for i, ms in enumerate(ts):
            e = ms / 1000.0
            t = _f(_at(tk, i))
            uu, vv = _f(_at(u, i)), _f(_at(v, i))
            g.set_point(e, None if t is None else t + t_off, _f(_at(rh, i)),
                        None if uu is None or vv is None else math.hypot(uu, vv))
            p = _f(_at(pr, i))
            if p is not None and i > 0:   # 직전 3시간 누적 → 앞 3시간에 분배
                g.add_precip_span(e - 3 * 3600, 3, p * p_mul)


# ---------------------------------------------------------------- 미구현(구조 미확인)
class PendingSource(Source):
    def __init__(self, name: str, site: str, why: str) -> None:
        self.name, self.site, self._why = name, site, why

    def requests(self):
        raise SkipSource(self._why)


def default_sources() -> list[Source]:
    why = "미구현: 개발 환경 네트워크 차단으로 실제 페이지/응답 구조 확인 불가"
    return [
        YrSource(), BbcSource(), AccuWeatherSource(), WeatherComSource(), WindySource(),
        PendingSource("tenki.jp", "tenki.jp", why),
        PendingSource("Meteo-France", "meteofrance.com", why),
        PendingSource("Naver", "weather.naver.com", why),
    ]
