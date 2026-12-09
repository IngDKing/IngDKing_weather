import math
import unittest

from weather_avg.model import (DAYS, DHUM, DPRECIP, HOURS, KST, NM, P, T, TMAX, TMIN, Aggregator,
                               SourceGrid, TimeBase)
from tests.fixtures import NOW


class GridTest(unittest.TestCase):
    def setUp(self):
        self.tb = TimeBase(NOW)
        self.g = SourceGrid(self.tb)

    def ep(self, slot):
        return self.tb.start_epoch + slot * 3600

    def test_timebase(self):
        self.assertEqual(self.tb.now_slot, 9)
        self.assertEqual(self.tb.slot(self.ep(25) + 1800), 25)

    def test_out_of_range_ignored(self):
        self.g.set_point(self.ep(-1), temp=1.0)
        self.g.set_point(self.ep(HOURS), temp=1.0)
        self.assertEqual(self.g.finalize(), (0, 0))

    def test_interpolation_limits(self):
        self.g.set_point(self.ep(10), temp=0.0)
        self.g.set_point(self.ep(16), temp=6.0)     # 간격 6 → 보간
        self.g.set_point(self.ep(30), temp=0.0)     # 간격 14 → 보간 안 함
        self.g.fill_gaps()
        self.assertAlmostEqual(self.g.hourly[13 * NM + T], 3.0)
        self.assertTrue(math.isnan(self.g.hourly[20 * NM + T]))

    def test_precip_span_conserves_total_and_keeps_1h(self):
        self.g.set_point(self.ep(30), precip=9.0)
        self.g.add_precip_span(self.ep(30), 6, 6.0)
        vals = [self.g.hourly[s * NM + P] for s in range(30, 36)]
        self.assertEqual(vals, [9.0, 1.0, 1.0, 1.0, 1.0, 1.0])

    def test_daily_derivation_coverage(self):
        for s in range(24, 48):                      # 내일 24시간 전체
            self.g.set_point(self.ep(s), temp=float(s - 24), hum=50.0, precip=0.5)
        for s in range(48, 58):                      # 모레 10시간만 → 산출 안 함
            self.g.set_point(self.ep(s), temp=1.0)
        hours, days = self.g.finalize()
        d = self.g.daily
        self.assertEqual((d[5 + TMIN], d[5 + TMAX], d[5 + DPRECIP], d[5 + DHUM]), (0.0, 23.0, 12.0, 50.0))
        self.assertTrue(math.isnan(d[10 + TMIN]))
        self.assertEqual((hours, days), (34, 1))

    def test_native_daily_wins(self):
        for s in range(24, 48):
            self.g.set_point(self.ep(s), temp=5.0)
        self.g.set_daily(self.tb.slot_label(24)[0], tmin=-3.0)
        self.g.finalize()
        self.assertEqual(self.g.daily[5 + TMIN], -3.0)
        self.assertEqual(self.g.daily[5 + TMAX], 5.0)

    def test_reset_reuses_buffers(self):
        h, d = self.g.hourly, self.g.daily
        self.g.set_point(self.ep(30), temp=1.0)
        self.g.reset()
        self.assertIs(self.g.hourly, h)
        self.assertIs(self.g.daily, d)
        self.assertTrue(all(math.isnan(x) for x in h))


class AggregatorTest(unittest.TestCase):
    def test_site_average_and_counts(self):
        tb = TimeBase(NOW)
        g, a = SourceGrid(tb), Aggregator()
        ep = tb.start_epoch + 30 * 3600
        g.set_point(ep, temp=10.0, precip=2.0); a.merge(g); g.reset()
        g.set_point(ep, temp=20.0); a.merge(g); g.reset()
        self.assertEqual(a.hourly(30, T), (15.0, 2))
        self.assertEqual(a.hourly(30, P), (2.0, 1))
        self.assertTrue(math.isnan(a.hourly(31, T)[0]))
        a.reset()
        self.assertEqual(a.hourly(30, T)[1], 0)


if __name__ == "__main__":
    unittest.main()
