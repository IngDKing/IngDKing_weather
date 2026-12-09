"""테스트용 합성 응답(실제 사이트 데이터 아님). 각 API의 문서상 형식을 흉내낸다."""
import json
from datetime import datetime, timedelta, timezone

from weather_avg.model import KST

NOW = datetime(2026, 12, 9, 9, 30, tzinfo=KST)          # 고정 기준시각
START_UTC = datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc)  # = 09:00 KST


def temp_at(h):  # 단순 일주기
    return 2.0 + 5.0 * ((h % 24) / 23.0)


def yr_json(hours=216):
    ts = []
    for i in range(hours):
        t = START_UTC + timedelta(hours=i)
        step = 1 if i < 60 else 6
        if i % step:
            continue
        data = {"instant": {"details": {"air_temperature": temp_at(i), "relative_humidity": 60.0,
                                        "wind_speed": 3.0}}}
        if step == 1:
            data["next_1_hours"] = {"details": {"precipitation_amount": 0.5}}
        else:
            data["next_6_hours"] = {"details": {"precipitation_amount": 3.0}}
        ts.append({"time": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "data": data})
    return json.dumps({"type": "Feature", "properties": {"timeseries": ts}})


def bbc_json(days=14):
    fcs = []
    for d in range(days):
        day = (NOW + timedelta(days=d)).date()
        reports = [{"localDate": day.isoformat(), "timeslot": f"{h:02d}:00", "temperatureC": 10,
                    "humidity": 80, "windSpeedKph": 36, "precipitationProbabilityInPercent": 10}
                   for h in range(0, 24, 1 if d < 2 else 3)]
        fcs.append({"detailed": {"reports": reports},
                    "summary": {"report": {"localDate": day.isoformat(), "minTempC": 0, "maxTempC": 12}}})
    return json.dumps({"forecasts": fcs})


def windy_json(points=80):
    base_ms = int(START_UTC.timestamp() * 1000)
    ts = [base_ms + i * 3 * 3600 * 1000 for i in range(points)]
    return json.dumps({"ts": ts, "units": {"temp-surface": "K", "past3hprecip-surface": "m"},
                       "temp-surface": [283.15] * points, "rh-surface": [50.0] * points,
                       "wind_u-surface": [3.0] * points, "wind_v-surface": [4.0] * points,
                       "past3hprecip-surface": [0.003] * points})


def accu_hourly_json():
    return json.dumps([{"DateTime": (NOW.replace(minute=0) + timedelta(hours=i + 1)).isoformat(),
                        "Temperature": {"Value": 4.0, "Unit": "C"}, "RelativeHumidity": 70,
                        "Wind": {"Speed": {"Value": 18.0, "Unit": "km/h"}},
                        "TotalLiquid": {"Value": 0.2, "Unit": "mm"}} for i in range(12)])


def accu_daily_json(days=5):
    out = []
    for d in range(days):
        dt = (NOW + timedelta(days=d)).replace(hour=7, minute=0)
        out.append({"Date": dt.isoformat(), "Temperature": {"Minimum": {"Value": -1.0}, "Maximum": {"Value": 8.0}},
                    "Day": {"TotalLiquid": {"Value": 1.0}, "RelativeHumidity": {"Average": 60},
                            "Wind": {"Speed": {"Value": 10.8}}},
                    "Night": {"TotalLiquid": {"Value": 2.0}, "RelativeHumidity": {"Average": 80},
                              "Wind": {"Speed": {"Value": 7.2}}}})
    return json.dumps({"DailyForecasts": out})


def wcom_hourly_json(hours=48):
    base = int(START_UTC.timestamp()) + 3600
    return json.dumps({"validTimeUtc": [base + i * 3600 for i in range(hours)],
                       "temperature": [5] * hours, "relativeHumidity": [55] * hours,
                       "windSpeed": [7.2] * hours, "qpf": [0.1] * hours})


def wcom_daily_json(days=15):
    base = int(datetime(2026, 12, 9, 7, tzinfo=KST).timestamp())
    tmax = [None] + [9] * (days - 1)      # 실제 API처럼 오늘 최고는 null일 수 있음
    return json.dumps({"validTimeUtc": [base + d * 86400 for d in range(days)],
                       "temperatureMax": tmax, "temperatureMin": [-2] * days, "qpf": [1.5] * days,
                       "daypart": [{"relativeHumidity": [60, 80] * days, "windSpeed": [14.4, 7.2] * days}]})
