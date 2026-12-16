"""Expert page track record (simple mode, 2026-12).

GET /forecaster/{id}/track-record gives the profile page its one number and
its expert-vs-S&P chart. The number must be the leaderboard's number, so the
tests pin the same definition: bullish calls only, 2-year window for the
headline, the ALPHA_MIN_CALLS floor (below it: no number, "not enough calls
yet"), and the same visibility filters. Mocked Session, no real database.
"""
import os
import sys
import unittest
from datetime import date
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers import forecasters as fc
from services.alpha_rank import ALPHA_MIN_CALLS, ALPHA_TABLE, ALPHA_WINDOW_DAYS


def _db(rows=None, fail=False, baseline=(0, 0, 0)):
    captured = []
    db = MagicMock()

    def _execute(stmt, params=None):
        captured.append({"sql": str(stmt), "params": params or {}})
        if fail:
            raise RuntimeError('relation "prediction_alpha_13w" does not exist')
        res = MagicMock()
        res.fetchall.return_value = rows or []
        res.fetchone.return_value = baseline
        return res

    db.execute.side_effect = _execute
    return db, captured


def _call(fid, db):
    fc._track_cache.clear()
    return fc.get_track_record.__wrapped__(request=MagicMock(), forecaster_id=fid, db=db) \
        if hasattr(fc.get_track_record, "__wrapped__") else fc.get_track_record(MagicMock(), fid, db)


def _row(day, alpha, stock, spy, recent=True):
    return (date(2026, 1, day), alpha, stock, spy, recent)


class TestTrackRecord(unittest.TestCase):
    def test_query_matches_leaderboard_definition(self):
        db, captured = _db([])
        _call(7, db)
        sql = captured[-1]["sql"]
        self.assertIn(ALPHA_TABLE, sql)
        self.assertIn("p.direction = 'bullish'", sql)
        self.assertIn(f"CURRENT_DATE - {ALPHA_WINDOW_DAYS}", sql)
        self.assertIn("p.forecaster_id = :fid", sql)
        self.assertIn("source_timestamp_seconds IS NULL", sql)  # same visibility rule
        self.assertEqual(captured[-1]["params"]["fid"], 7)

    def test_ranked_expert_gets_average_and_running_totals(self):
        rows = [_row(d + 1, 2.0, 5.0, 3.0) for d in range(ALPHA_MIN_CALLS)]
        rows.append(_row(28, 50.0, 60.0, 10.0, recent=False))  # old call: chart only
        db, _ = _db(rows)
        out = _call(1, db)
        self.assertTrue(out["ranked"])
        self.assertEqual(out["recent_calls"], ALPHA_MIN_CALLS)
        self.assertAlmostEqual(out["beat_market_pct"], 2.0)
        # The plain numbers behind it, over the same recent calls only.
        self.assertAlmostEqual(out["stock_return_pct"], 5.0)
        self.assertAlmostEqual(out["sp500_return_pct"], 3.0)
        self.assertEqual(out["total_picks"], ALPHA_MIN_CALLS + 1)
        self.assertAlmostEqual(out["profit_expert"], 5.0 * ALPHA_MIN_CALLS + 60.0)
        self.assertAlmostEqual(out["profit_market"], 3.0 * ALPHA_MIN_CALLS + 10.0)
        self.assertEqual(out["series"][-1]["expert"], out["profit_expert"])

    def test_too_few_calls_gives_no_number(self):
        rows = [_row(d + 1, 9.0, 12.0, 3.0) for d in range(ALPHA_MIN_CALLS - 1)]
        db, _ = _db(rows)
        out = _call(2, db)
        self.assertFalse(out["ranked"])
        self.assertIsNone(out["beat_market_pct"])
        self.assertIsNone(out["stock_return_pct"])
        self.assertIsNone(out["sp500_return_pct"])
        self.assertEqual(out["recent_calls"], ALPHA_MIN_CALLS - 1)
        self.assertEqual(len(out["series"]), ALPHA_MIN_CALLS - 1)

    def test_missing_table_is_not_an_error(self):
        db, _ = _db(fail=True)
        out = _call(3, db)
        self.assertFalse(out["available"])
        self.assertIsNone(out["beat_market_pct"])

    def test_long_history_is_downsampled_but_keeps_last_point(self):
        rows = [_row(1, 1.0, 2.0, 1.0) for _ in range(500)]
        db, _ = _db(rows)
        out = _call(4, db)
        self.assertLessEqual(len(out["series"]), fc._TRACK_MAX_POINTS + 2)
        self.assertAlmostEqual(out["series"][-1]["expert"], 1000.0)


class TestAlwaysUpBaseline(unittest.TestCase):
    def test_baseline_uses_same_calls_both_directions(self):
        db, captured = _db([], baseline=(40, 26, 22))
        out = _call(7, db)
        sql = next(c["sql"] for c in captured if "stock_return > 0" in c["sql"])
        self.assertIn("p.direction IN ('bullish','bearish')", sql)
        self.assertIn(f"CURRENT_DATE - {ALPHA_WINDOW_DAYS}", sql)
        self.assertIn("source_timestamp_seconds IS NULL", sql)
        self.assertEqual(out["direction_calls"], 40)
        self.assertEqual(out["direction_right_pct"], 65.0)
        self.assertEqual(out["always_up_pct"], 55.0)

    def test_baseline_hidden_below_floor(self):
        db, _ = _db([], baseline=(ALPHA_MIN_CALLS - 1, 9, 1))
        out = _call(7, db)
        self.assertIsNone(out["direction_right_pct"])
        self.assertIsNone(out["always_up_pct"])


if __name__ == "__main__":
    unittest.main()
