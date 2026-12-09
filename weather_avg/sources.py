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
import re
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
    """BBC Weather 집계 예보(10일, 1시간 간격). 강수량(mm) 미제공 → 기온/습도/풍속만 기여.

    summary 의 최저/최고는 06시~다음날 05시 기준이라 다른 사이트(0~24시)와 기준이 달라
    사용하지 않고, 일별 값은 시간별 값에서 0~24시 기준으로 산출한다.
    """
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


# ---------------------------------------------------------------- tenki.jp (HTML)
_TAG = re.compile(r"<[^>]+>")
_NUM = re.compile(r"-?\d+(?:\.\d+)?")


def _section(text: str, start_marker: str, end_marker: str) -> str:
    """start_marker ~ end_marker 구간만 잘라 반환(전체 HTML 트리 파싱 없음). 없으면 ValueError."""
    i = text.index(start_marker)
    return text[i:text.index(end_marker, i)]


def _cells(row_html: str) -> list:
    return [_TAG.sub("", c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S)]


def _first_num(s):
    m = _NUM.search(s or "")
    return float(m.group()) if m else None


def _infer_date(month: int, day: int, today: date) -> date:
    """연도 없는 'M月D日' → 오늘 기준 가장 가까운 연도(12월→1월 넘어감 처리)."""
    y = today.year
    if month < today.month - 6:
        y += 1
    elif month > today.month + 6:
        y -= 1
    return date(y, month, day)


class TenkiSource(Source):
    """tenki.jp 세계 날씨(서울): 오늘 + 주간 7일 일별 최고/최저기온, 습도, 풍속. 강수량(mm) 없음."""
    name = "tenki.jp"
    site = "tenki.jp"

    def requests(self):
        yield Request("https://tenki.jp/world/5/89/47108/", {"User-Agent": _BROWSER_UA})

    def parse(self, idx, text, g):
        today = datetime.fromtimestamp(g.tb.start_epoch, KST).date()
        # 오늘 예보 블록
        m = re.search(r'class="world-table-today-date-time" datetime="(\d{4}-\d{2}-\d{2})', text)
        if m:
            sec = _section(text, 'class="world-forecast-entry-table"', "</table>")
            vals = dict(re.findall(r"<th>([^<:]+)</th><th>:</th><td[^>]*>(-?[\d.]+)", re.sub(r"\s*\n\s*", "", sec)))
            g.set_daily(date.fromisoformat(m.group(1)),
                        tmax=_f(vals.get("最高気温")), tmin=_f(vals.get("最低気温")),
                        hum=_f(vals.get("平均湿度")), wind=_f(vals.get("平均風速")))
        # 주간 표
        sec = _section(text, 'class="forecast-point-week"', "</table>")
        rows = re.findall(r"<tr>(.*?)</tr>", sec, re.S)
        dates, temps, hums, winds = [], [], [], []
        for r in rows:
            th = _TAG.sub("", (re.search(r"<th[^>]*>(.*?)</th>", r, re.S) or [None, ""])[1])
            if th.startswith("日付"):
                dates = [_infer_date(int(a), int(b), today) for a, b in re.findall(r"(\d+)月(\d+)日", r)]
            elif th.startswith("気温"):
                temps = [(re.search(r'high-temp">(-?\d+)', c), re.search(r'low-temp">(-?\d+)', c))
                         for c in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
            elif th.startswith("湿度"):
                hums = [_first_num(c) for c in _cells(r)]
            elif th.startswith("風速"):
                winds = [_first_num(c) for c in _cells(r)]
        if not dates:
            raise ValueError("tenki.jp 주간 표에서 날짜를 찾지 못함")
        for i, d in enumerate(dates):
            hi, lo = _at(temps, i) or (None, None)
            g.set_daily(d, tmax=_f(hi.group(1)) if hi else None, tmin=_f(lo.group(1)) if lo else None,
                        hum=_at(hums, i), wind=_at(winds, i))


# ---------------------------------------------------------------- Naver 날씨 (페이지 내장 JSON, 기상청 자료)
def _rain_mm(v):
    """'0.0' → 0.0, '~1'(1mm 미만) → 0.5, 'a~b' → 중간값, 'a~' → a, '-' → None."""
    if v is None:
        return None
    if not isinstance(v, str):
        return _f(v)
    v = v.strip().replace("mm", "")
    if not v or v == "-":
        return None
    if "~" in v:
        a, b = (_f(x) if x else None for x in v.split("~", 1))
        if a is None and b is not None:
            return b / 2
        if a is not None and b is not None:
            return (a + b) / 2
        return a
    return _f(v)


def _embedded_list(text: str, key: str, dec=json.JSONDecoder()):
    """HTML 안의 '"key":[...]' 배열만 그 위치에서 디코드(페이지 전체 파싱 없음)."""
    m = re.search(r'"%s"\s*:\s*' % re.escape(key), text)
    if m is None:
        raise KeyError(key)
    return dec.raw_decode(text, m.end())[0]


class NaverSource(Source):
    """네이버 날씨(서울 중구 을지로1가, 기상청 동네예보): 시간별 약 2~3일 + 주간 10일 최고/최저."""
    name = "Naver"
    site = "weather.naver.com"
    REGION = "09140104"

    def requests(self):
        yield Request(f"https://weather.naver.com/today/{self.REGION}", {"User-Agent": _BROWSER_UA})

    def parse(self, idx, text, g):
        for h in _embedded_list(text, "domesticHourlyFcastList"):
            ymdh = h["aplYmdt"]                                  # 'YYYYMMDDHH' (KST)
            e = datetime(int(ymdh[:4]), int(ymdh[4:6]), int(ymdh[6:8]), int(ymdh[8:10]), tzinfo=KST).timestamp()
            g.set_point(e, _f(h.get("tmpr")), _f(h.get("humd")), _f(h.get("windSpd")),
                        _rain_mm(h.get("oneHourRainAmt")))
        for w in _embedded_list(text, "domesticWeeklyFcastList"):
            ymd = w["aplYmd"]
            g.set_daily(date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8])),
                        tmin=_f(w.get("minTmpr")), tmax=_f(w.get("maxTmpr")))


_BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


# ---------------------------------------------------------------- 미구현
class PendingSource(Source):
    def __init__(self, name: str, site: str, why: str) -> None:
        self.name, self.site, self._why = name, site, why

    def requests(self):
        raise SkipSource(self._why)


def default_sources() -> list[Source]:
    return [
        YrSource(), BbcSource(), AccuWeatherSource(), WeatherComSource(), WindySource(),
        TenkiSource(), NaverSource(),
        PendingSource("Meteo-France", "meteofrance.com",
                      "미구현: 공개 API 없음(페이지 세션 토큰으로 내부 API 호출 필요 → 사용 보류)"),
    ]
