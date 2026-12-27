"""2026-12-27: a day fetched late, after a split, must land at the same scale
as its neighbours (SITM 3:1 on 12-07 was stored at a third of its price from
August; XAIR/FEMY/UPLD/OPAD jumped on 2026-06-01, the backfill start)."""
import ast
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import jobs.price_bars_daily_increment as inc  # noqa: E402
from services.price_store import scale_agrees  # noqa: E402

BACKEND = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
SPLIT_DAY = date(2026, 12, 7)   # 3:1
TRUE_CLOSE = {date(2026, 11, 18): 402.0, date(2026, 11, 19): 405.0, date(2026, 11, 20): 361.0}


class FakeFeed:
    """Grouped-daily feed as Massive serves it: 'adjusted=true' divides a day
    by every split between that day and the request; 'false' is the traded
    price of the day."""

    def __init__(self, asked_on):
        self.asked_on = asked_on
        self.params = []

    def get(self, url, params=None, timeout=None):
        self.params.append(dict(params or {}))
        day = date.fromisoformat(url.rstrip("/").split("/")[-1])
        c = TRUE_CLOSE[day]
        if (params or {}).get("adjusted") == "true" and day < SPLIT_DAY <= self.asked_on:
            c = c / 3.0
        return _Resp({"results": [{"T": "SITM", "o": c, "h": c, "l": c, "c": c, "v": 1}]})


class _Resp:
    status_code = 200

    def __init__(self, js):
        self._js = js

    def json(self):
        return self._js


class LateDayKeepsTheScale(unittest.TestCase):
    def _fetch(self, day, asked_on):
        feed = FakeFeed(asked_on)
        old = inc.httpx.get
        inc.httpx.get = feed.get
        try:
            status, bars = inc._fetch_day(day)
        finally:
            inc.httpx.get = old
        self.assertEqual(status, "ok")
        return bars[0]["close"], feed.params[0]

    def test_day_fetched_after_a_later_split_matches_its_neighbours(self):
        on_time, _ = self._fetch(date(2026, 11, 18), asked_on=date(2026, 11, 19))
        late, params = self._fetch(date(2026, 11, 19), asked_on=date(2026, 12, 20))
        self.assertEqual(params.get("adjusted"), "false")
        self.assertAlmostEqual(late, 405.0)          # the traded price, not 135
        self.assertLess(abs(late / on_time - 1), 0.05)

    def test_a_day_fetched_on_time_is_unchanged(self):
        c, _ = self._fetch(date(2026, 11, 20), asked_on=date(2026, 11, 21))
        self.assertAlmostEqual(c, 361.0)


class StoredScaleGuard(unittest.TestCase):
    stored = {"2026-11-16": 398.0, "2026-11-17": 401.0, "2026-11-18": 402.0}

    def test_history_adjusted_as_of_today_is_refused(self):
        fetched = {d: c / 3.0 for d, c in self.stored.items()}
        fetched.update({"2026-11-19": 135.0, "2026-11-20": 120.3})
        ok, why = scale_agrees(fetched, self.stored)
        self.assertFalse(ok)
        self.assertIn("other scale", why)

    def test_history_at_the_stored_scale_fills_the_gap(self):
        fetched = dict(self.stored)
        fetched.update({"2026-11-19": 405.0, "2026-11-20": 361.0})
        self.assertEqual(scale_agrees(fetched, self.stored), (True, ""))

    def test_no_common_day_compares_the_nearest_close(self):
        self.assertFalse(scale_agrees({"2026-11-20": 120.3}, self.stored)[0])
        self.assertTrue(scale_agrees({"2026-11-20": 361.0}, self.stored)[0])

    def test_nothing_stored_nearby_is_written(self):
        self.assertTrue(scale_agrees({"2026-11-20": 120.3}, {"2026-01-02": 300.0})[0])
        self.assertTrue(scale_agrees({"2026-11-20": 120.3}, {})[0])


class NoAdjustedFetchInAPriceBarsWriter(unittest.TestCase):
    def test_writers_never_ask_for_adjusted_prices(self):
        # Files that write price_bars and fetch bars from a feed. A new writer
        # that asks for adjusted prices fails here (2026-12-27 lesson).
        bad = []
        for root, _dirs, files in os.walk(BACKEND):
            if "tests" in root.split(os.sep) or "scripts" in root.split(os.sep):
                continue
            for f in files:
                if not f.endswith(".py"):
                    continue
                path = os.path.join(root, f)
                src = open(path, encoding="utf-8", errors="ignore").read()
                if "INTO price_bars" not in src:
                    continue
                for node in ast.walk(ast.parse(src)):
                    if isinstance(node, ast.Dict):
                        for k, v in zip(node.keys, node.values):
                            if (isinstance(k, ast.Constant) and k.value == "adjusted"
                                    and isinstance(v, ast.Constant) and str(v.value).lower() == "true"):
                                bad.append(f"{os.path.relpath(path, BACKEND)}:{node.lineno}")
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
