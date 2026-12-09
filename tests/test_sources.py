import math
import os
import unittest
from unittest import mock

from weather_avg.model import DHUM, DPRECIP, DWIND, H, NM, P, T, TMAX, TMIN, W, SourceGrid, TimeBase
from datetime import date

from weather_avg.sources import (AccuWeatherSource, BbcSource, NaverSource, SkipSource, TenkiSource,
                                 WeatherComSource, WindySource, YrSource, _infer_date, _rain_mm,
                                 default_sources)
from tests import fixtures as fx


class SourceParseTest(unittest.TestCase):
    def setUp(self):
        self.tb = TimeBase(fx.NOW)
        self.g = SourceGrid(self.tb)

    def h(self, slot, m):
        return self.g.hourly[slot * NM + m]

    def test_yr(self):
        YrSource().parse(0, fx.yr_json(), self.g)
        self.g.fill_gaps()
        self.assertAlmostEqual(self.h(9, T), fx.temp_at(0))       # 00Z = 09 KST
        self.assertEqual(self.h(9, P), 0.5)
        self.assertEqual(self.h(9 + 61, P), 0.5)                   # 6h 3.0mm → 0.5/h
        self.assertFalse(math.isnan(self.h(9 + 63, T)))            # 6h 간격 보간됨

    def test_bbc_units_and_daily(self):
        BbcSource().parse(0, fx.bbc_json(), self.g)
        self.assertAlmostEqual(self.h(10, W), 10.0)                # 36 km/h → 10 m/s
        self.assertEqual(self.h(10, H), 80.0)
        self.assertTrue(math.isnan(self.h(10, P)))                 # 강수량 없음
        self.g.finalize()
        self.assertEqual((self.g.daily[TMIN], self.g.daily[TMAX]), (10.0, 10.0))  # 시간값 기준

    def test_windy_conversions(self):
        WindySource().parse(0, fx.windy_json(), self.g)
        self.assertAlmostEqual(self.h(12, T), 10.0)                # 283.15K
        self.assertAlmostEqual(self.h(12, W), 5.0)                 # hypot(3,4)
        self.assertAlmostEqual(self.h(10, P), 1.0)                 # 0.003m/3h → 1mm/h

    def test_accuweather(self):
        s = AccuWeatherSource()
        s.parse(0, fx.accu_hourly_json(), self.g)
        s.parse(1, fx.accu_daily_json(), self.g)
        self.assertAlmostEqual(self.h(10, W), 5.0)
        d = self.g.daily
        self.assertEqual((d[TMIN], d[TMAX], d[DPRECIP], d[DHUM]), (-1.0, 8.0, 3.0, 70.0))
        self.assertAlmostEqual(d[DWIND], 2.5)

    def test_weathercom_null_today_max(self):
        s = WeatherComSource()
        s.parse(0, fx.wcom_hourly_json(), self.g)
        s.parse(1, fx.wcom_daily_json(), self.g)
        self.assertTrue(math.isnan(self.g.daily[TMAX]))           # null 은 결측 유지
        self.g.finalize()
        self.assertEqual(self.g.daily[TMAX], 5.0)                  # 시간값으로 보완
        self.assertEqual(self.g.daily[5 + TMAX], 9.0)

    def test_tenki(self):
        TenkiSource().parse(0, fx.tenki_html(), self.g)
        d = self.g.daily
        self.assertEqual((d[TMIN], d[TMAX], d[DHUM], d[DWIND]), (4.0, 9.0, 71.0, 8.0))   # 오늘 블록
        self.assertEqual((d[5 + TMIN], d[5 + TMAX], d[5 + DHUM], d[5 + DWIND]), (0.0, 8.0, 60.0, 3.0))
        self.assertEqual(d[7 * 5 + TMIN], -6.0)                                          # 7일째

    def test_tenki_missing_table_raises(self):
        with self.assertRaises(ValueError):
            TenkiSource().parse(0, "<html>변경된 페이지</html>", self.g)

    def test_infer_date_year_rollover(self):
        self.assertEqual(_infer_date(1, 3, date(2026, 12, 30)), date(2027, 1, 3))
        self.assertEqual(_infer_date(12, 31, date(2027, 1, 2)), date(2026, 12, 31))

    def test_naver(self):
        NaverSource().parse(0, fx.naver_html(), self.g)
        self.assertEqual((self.h(10, T), self.h(10, H), self.h(10, W), self.h(10, P)), (3.0, 90.0, 2.0, 0.0))
        self.assertEqual(self.h(11, P), 0.5)              # '~1' → 0.5
        self.assertTrue(math.isnan(self.h(13, P)))        # '-' → 결측
        self.assertEqual(self.h(14, P), 2.5)              # '1~4' → 2.5
        self.assertEqual((self.g.daily[9 * 5 + TMIN], self.g.daily[9 * 5 + TMAX]), (-4.0, 6.0))

    def test_rain_mm(self):
        for v, exp in (("0", 0.0), ("~1", 0.5), ("30~50", 40.0), ("50~", 50.0), ("1.0mm", 1.0), (None, None), ("-", None)):
            self.assertEqual(_rain_mm(v), exp, v)

    def test_keyed_sources_skip_without_key(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            for s in (AccuWeatherSource(), WeatherComSource(), WindySource()):
                with self.assertRaises(SkipSource):
                    list(s.requests())

    def test_key_not_logged_in_short_url(self):
        from weather_avg.http import _short
        with mock.patch.dict(os.environ, {"ACCUWEATHER_API_KEY": "SECRET"}):
            url = next(iter(AccuWeatherSource().requests())).url
        self.assertNotIn("SECRET", _short(url))

    def test_default_sources_cover_all_sites(self):
        self.assertEqual(len(default_sources()), 8)


if __name__ == "__main__":
    unittest.main()
