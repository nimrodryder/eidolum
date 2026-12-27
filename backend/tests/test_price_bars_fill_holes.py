"""Pure tests for scripts/price_bars_fill_holes_2026_12 (plan rule)."""
import importlib.util
import os
import unittest
from datetime import date, timedelta

_p = os.path.join(os.path.dirname(__file__), "..", "scripts", "price_bars_fill_holes_2026_12.py")
_spec = importlib.util.spec_from_file_location("fill_holes", _p)
fh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fh)


def _days(a, n):
    out, d = [], a
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


class PlanKeyTest(unittest.TestCase):
    def setUp(self):
        self.days = _days(date(2026, 11, 2), 30)
        self.hole = self.days[13]
        self.y = ({d: 100.0 + i for i, d in enumerate(self.days)}, [])

    def stored(self, scale=1.0, skip=()):
        return {d: c * scale for d, c in self.y[0].items() if d != self.hole and d not in skip}

    def test_fill_at_yahoo_scale(self):
        k, c, _ = fh.plan_key("A", self.hole, self.stored(), True, self.y)
        self.assertEqual((k, c), ("fill", 113.0))

    def test_neighbours_on_another_scale_hold(self):
        k, c, why = fh.plan_key("A", self.hole, self.stored(3.0), True, self.y)
        self.assertEqual(k, "hold")
        self.assertIn("off-scale", why)

    def test_one_side_missing_holds(self):
        after = [d for d in self.days if d > self.hole]
        k, _, _ = fh.plan_key("A", self.hole, self.stored(skip=after), True, self.y)
        self.assertEqual(k, "hold")

    def test_not_a_hole_or_no_excluded_row_or_no_yahoo_day(self):
        s = self.stored()
        s[self.hole] = 1.0
        self.assertEqual(fh.plan_key("A", self.hole, s, True, self.y)[0], "hold")
        self.assertEqual(fh.plan_key("A", self.hole, self.stored(), False, self.y)[0], "hold")
        y2 = ({d: c for d, c in self.y[0].items() if d != self.hole}, [])
        self.assertEqual(fh.plan_key("A", self.hole, self.stored(), True, y2)[0], "hold")
        self.assertEqual(fh.plan_key("A", self.hole, self.stored(), True, None)[0], "hold")

    def test_yahoo_split_after_the_day_is_multiplied_back(self):
        # Yahoo shows the series divided by 3 (split after the window): traded() undoes it
        y = ({d: c / 3 for d, c in self.y[0].items()}, [(date(2027, 1, 5), 3.0)])
        k, c, _ = fh.plan_key("A", self.hole, self.stored(), True, y)
        self.assertEqual(k, "fill")
        self.assertAlmostEqual(c, 113.0, places=3)

    def test_agree(self):
        self.assertTrue(fh.agree(32.0, 32.28))
        self.assertFalse(fh.agree(48.08, 32.28))
        self.assertIsNone(fh.agree(1.0, None))
        self.assertFalse(fh.agree(None, 5.0))


if __name__ == "__main__":
    unittest.main()


_p2 = os.path.join(os.path.dirname(__file__), "..", "scripts", "price_bars_yahoo_align_2026_12.py")
import sys as _sys  # noqa: E402
_sys.path.insert(0, os.path.dirname(_p2))
_spec2 = importlib.util.spec_from_file_location("yahoo_align", _p2)
ya = importlib.util.module_from_spec(_spec2)
_spec2.loader.exec_module(ya)


class AlignPlanTest(unittest.TestCase):
    def test_only_bars_more_than_3pct_off_and_inside_the_range(self):
        days = _days(date(2026, 1, 5), 20)
        ys = ({d: 10.0 for d in days}, [])
        stored = {d: 10.0 for d in days}
        stored[days[3]] = 25.0       # x2.5 off
        stored[days[4]] = 10.2       # 2% off: kept
        stored[days[19]] = 30.0      # off but outside the range
        rows = ya.plan_rows(stored, ys, days[0], days[18])
        self.assertEqual([r[0] for r in rows], [days[3]])
        self.assertEqual(rows[0][2], 10.0)

    def test_day_without_yahoo_is_left(self):
        days = _days(date(2026, 1, 5), 5)
        ys = ({d: 10.0 for d in days if d != days[2]}, [])
        stored = {d: 25.0 for d in days}
        self.assertNotIn(days[2], [r[0] for r in ya.plan_rows(stored, ys, days[0], days[-1])])
