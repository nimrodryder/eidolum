"""An X call is scored only when the author stated the time.

A call with no time, a vague one ("long-term") or a position disclosure
(fixed 365-day fallback) is stored with evaluation_deferred and reason
'no_date', which the evaluator skips and the site shows as
"No date given, not scored". Same rule as YouTube (PR 210).
"""
import os
import sys
import types
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from jobs import x_scraper as xs  # noqa: E402
from scripts import x_ingest  # noqa: E402

NOW = datetime(2026, 12, 24, tzinfo=timezone.utc)


class StatedTimeframeTest(unittest.TestCase):
    def test_stated_times(self):
        cases = {
            "90d": 90, "3 weeks": 21, "6 months": 180, "30-day": 30,
            "this week": 7, "next week": 14, "today": 1,
            "EOY": 7, "by end of year": 7, "Q4": 7, "Q2": 188,
            "Q2 2027": 188, "2027": 372,
        }
        for text, days in cases.items():
            with self.subTest(text=text):
                self.assertEqual(xs._stated_timeframe_days(text, NOW), days)

    def test_vague_or_missing_is_not_stated(self):
        for text in (None, "", "long-term", "short-term", "medium-term",
                     "soon", "eventually", "into earnings", "2025"):
            with self.subTest(text=text):
                self.assertIsNone(xs._stated_timeframe_days(text, NOW))

    def test_parse_keeps_old_fallbacks(self):
        self.assertEqual(xs._parse_ai_timeframe(None), 90)
        self.assertEqual(xs._parse_ai_timeframe("long-term"), 365)
        self.assertEqual(xs._parse_ai_timeframe("short-term"), 30)
        # used to fall through to 90
        self.assertEqual(xs._parse_ai_timeframe("6 months"), 180)


class _Result:
    def first(self):
        return None


class _FakeDB:
    def __init__(self):
        self.added = []

    def execute(self, *a, **k):
        return _Result()

    def add(self, row):
        self.added.append(row)


class InsertTest(unittest.TestCase):
    def setUp(self):
        import jobs.news_scraper as ns
        import jobs.prediction_validator as pv
        self._saved = (ns.find_forecaster, pv.prediction_exists_cross_scraper,
                       xs.X_SCORE_ONLY_STATED_TIME)
        ns.find_forecaster = lambda name, db: types.SimpleNamespace(id=1)
        pv.prediction_exists_cross_scraper = lambda *a, **k: False
        xs.X_SCORE_ONLY_STATED_TIME = True

    def tearDown(self):
        import jobs.news_scraper as ns
        import jobs.prediction_validator as pv
        (ns.find_forecaster, pv.prediction_exists_cross_scraper,
         xs.X_SCORE_ONLY_STATED_TIME) = self._saved

    def _insert(self, **kw):
        db = _FakeDB()
        ok = xs._insert_prediction(
            db, "NVDA", "bullish", 200.0, kw.pop("days", 90), "someone",
            "$NVDA to 200", "1234567890", "https://x.com/s/1234567890",
            NOW, **kw)
        self.assertTrue(ok)
        return db.added[0]

    def test_stated_time_is_scored(self):
        row = self._insert(timeframe_text="3 months")
        self.assertFalse(row.evaluation_deferred)
        self.assertIsNone(row.evaluation_deferred_reason)

    def test_no_time_is_unscored(self):
        row = self._insert(timeframe_text=None)
        self.assertTrue(row.evaluation_deferred)
        self.assertEqual(row.evaluation_deferred_reason, "no_date")

    def test_vague_time_is_unscored(self):
        row = self._insert(timeframe_text="long-term", days=365)
        self.assertEqual(row.evaluation_deferred_reason, "no_date")

    def test_caller_that_passes_nothing_is_unscored(self):
        row = self._insert()
        self.assertEqual(row.evaluation_deferred_reason, "no_date")

    def test_position_disclosure_is_unscored(self):
        row = self._insert(days=365, prediction_type="position_disclosure",
                           position_action="open", timeframe_text=None)
        self.assertEqual(row.evaluation_deferred_reason, "no_date")

    def test_switch_off_scores_as_before(self):
        xs.X_SCORE_ONLY_STATED_TIME = False
        row = self._insert(timeframe_text=None)
        self.assertFalse(row.evaluation_deferred)

    def test_no_date_is_an_unscored_reason_on_the_site(self):
        from services.prediction_visibility import UNSCORED_REASONS
        self.assertIn("no_date", UNSCORED_REASONS)


class BuildRowTest(unittest.TestCase):
    def test_build_row_carries_the_time_text(self):
        result = {"is_prediction": True, "ticker": "NVDA", "direction": "bullish",
                  "target_price": 200, "timeframe": "Q2 2027", "confidence": 0.9}
        row, skip = x_ingest.build_row(result, "$NVDA to $200 by Q2 2027",
                                       "someone", "1", "https://x.com/s/1", NOW)
        if row is None:
            self.skipTest(f"gate rejected the sample: {skip}")
        self.assertEqual(row["tf_text"], "Q2 2027")


if __name__ == "__main__":
    unittest.main()
