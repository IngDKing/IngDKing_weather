import io
import math
import unittest

from weather_avg.engine import Engine
from weather_avg.model import P, T, TMAX
from weather_avg.report import write_report
from weather_avg.sources import Source
from tests import fixtures as fx
from tests.harness import FakeFetcher, fixture_map, make_engine


class EngineTest(unittest.TestCase):
    def test_full_run_averages(self):
        e = make_engine(FakeFetcher(fixture_map()))
        e.run_once(fx.NOW)
        st = {s.name: s.state for s in e.status}
        self.assertEqual([k for k, v in st.items() if v == "ok"],
                         ["yr.no", "BBC", "AccuWeather", "weather.com", "Windy", "tenki.jp", "Naver"])
        self.assertEqual(st["Meteo-France"], "skip")
        # 오늘 15시(slot 15): yr, BBC, Accu, weather.com, Windy, Naver 기여(tenki는 일별만)
        v, n = e.agg.hourly(15, T)
        self.assertEqual(n, 6)
        self.assertAlmostEqual(v, (fx.temp_at(6) + 10 + 4 + 5 + 10 + 3) / 6)
        v, n = e.agg.hourly(15, P)              # BBC 강수량 미제공, Naver 15시='0.0'
        self.assertEqual(n, 5)
        self.assertAlmostEqual(v, (0.5 + 0.2 + 0.1 + 1.0 + 0.0) / 5)
        self.assertEqual(e.agg.hourly(30, T)[1], 5)   # 내일 06시: Accu(12h) 범위 밖
        v, n = e.agg.daily(1, TMAX)              # 내일 최고: 7개 사이트 전부
        self.assertEqual(n, 7)

    def test_isolation_bad_json_and_memoryerror(self):
        texts = fixture_map()
        texts[("BBC", 0)] = "{not json"
        texts[("Windy", 0)] = '{"no_ts": 1}'
        e = make_engine(FakeFetcher(texts))

        class Boom(Source):
            name = "boom"

            def requests(self):
                raise MemoryError

        e.sources.append(Boom())
        e.run_once(fx.NOW)
        st = {s.name: (s.state, s.detail) for s in e.status}
        self.assertEqual(st["BBC"][0], "error")
        self.assertIn("JSON", st["BBC"][1])
        self.assertIn("구조", st["Windy"][1])
        self.assertEqual(st["boom"], ("error", "메모리 부족"))
        self.assertEqual(st["yr.no"][0], "ok")
        self.assertEqual(e.ok_count, 5)

    def test_report_sections(self):
        e = make_engine(FakeFetcher(fixture_map()))
        e.run_once(fx.NOW)
        out = io.StringIO()
        write_report(e, out)
        s = out.getvalue()
        for k in ("[기간 요약]", "[일별]", "[시간별]", " 1일", " 3일", " 7일", "10일", "14일", "23시"):
            self.assertIn(k, s)
        self.assertNotIn("\n   08시", s.split("[시간별]")[1].split("--")[1])   # 지난 시간 생략
        out = io.StringIO()
        write_report(e, out, period=3, hourly_days=1)
        self.assertEqual(out.getvalue().count("\n-- "), 1)

    def test_no_sources_report(self):
        e = Engine(FakeFetcher({}), [])
        e.run_once(fx.NOW)
        out = io.StringIO()
        write_report(e, out)
        self.assertIn("사용 가능한 소스가 없어", out.getvalue())


if __name__ == "__main__":
    unittest.main()
