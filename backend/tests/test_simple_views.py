"""Simple-mode home picks and stock verdict (2026-12).

Pins the rules: only best experts (alpha > 0 on the alpha board) count, a top
pick needs at least MIN_AGREEING_EXPERTS on the same side, a verdict needs a
two-thirds majority, and the open-call query keeps the visibility filters.
Mocked Session and board, no real database.
"""
import os
import sys
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers import simple_views as sv


BOARD = [
    {"id": 1, "name": "Ann", "slug": "ann", "alpha": 6.0},
    {"id": 2, "name": "Bob", "slug": "bob", "alpha": 4.0},
    {"id": 3, "name": "Cy", "slug": "cy", "alpha": 2.0},
    {"id": 4, "name": "Neg", "slug": "neg", "alpha": -1.0},  # trails the market
]


def _db(calls, names=None):
    captured = []
    db = MagicMock()

    def _execute(stmt, params=None):
        sql = str(stmt)
        captured.append({"sql": sql, "params": params or {}})
        res = MagicMock()
        if "ticker_sectors" in sql:
            res.fetchall.return_value = list((names or {}).items())
        else:
            res.fetchall.return_value = calls
        return res

    db.execute.side_effect = _execute
    return db, captured


def _c(fid, ticker, direction, target=None):
    return (fid, ticker, direction, target, datetime(2026, 11, 20))


class TestSimpleViews(unittest.TestCase):
    def setUp(self):
        sv._cache.clear()
        self.p = patch("routers.leaderboard._alpha_leaderboard_cached", return_value=BOARD)
        self.p.start()

    def tearDown(self):
        self.p.stop()

    def test_best_experts_only_beat_market(self):
        self.assertEqual(set(sv.best_experts(MagicMock())), {1, 2, 3})

    def test_open_call_query_filters(self):
        db, captured = _db([])
        sv.build_top_picks(db)
        sql = captured[0]["sql"]
        self.assertIn("p.outcome = 'pending'", sql)
        self.assertIn("source_timestamp_seconds IS NULL", sql)
        self.assertEqual(sorted(captured[0]["params"]["fids"]), [1, 2, 3])
        self.assertEqual(captured[0]["params"]["days"], sv.OPEN_CALL_DAYS)

    def test_top_picks_need_two_agreeing_experts(self):
        calls = [
            _c(1, "NVDA", "bullish", 200), _c(2, "NVDA", "bullish", 220), _c(3, "NVDA", "bullish", None),
            _c(1, "TGT", "bearish", 100), _c(2, "TGT", "bearish", 110),
            _c(3, "AAPL", "bullish", 250),                                # only one expert
            _c(1, "PYPL", "bullish"), _c(2, "PYPL", "bearish"),           # split
        ]
        db, _ = _db(calls, {"NVDA": "NVIDIA"})
        out = sv.build_top_picks(db)
        tickers = [p["ticker"] for p in out["picks"]]
        self.assertEqual(tickers, ["NVDA", "TGT"])
        nvda = out["picks"][0]
        self.assertEqual((nvda["verdict"], nvda["agree"], nvda["total"]), ("up", 3, 3))
        self.assertEqual(nvda["avg_target"], 210.0)
        self.assertEqual(nvda["company_name"], "NVIDIA")
        self.assertEqual([e["name"] for e in nvda["experts"]], ["Ann", "Bob", "Cy"])
        self.assertEqual(out["picks"][1]["verdict"], "down")

    def test_ticker_verdict_majority_and_split(self):
        db, captured = _db([_c(1, "NVDA", "bullish", 200), _c(2, "NVDA", "bullish", 240),
                            _c(3, "NVDA", "bearish", 150)])
        out = sv.build_ticker_verdict(db, "nvda")
        self.assertEqual(captured[0]["params"]["ticker"], "NVDA")
        self.assertEqual((out["verdict"], out["up"], out["down"]), ("up", 2, 1))
        self.assertEqual(out["avg_target"], 220.0)     # majority side only
        self.assertEqual(out["calls"][0]["expert"]["name"], "Ann")

        sv._cache.clear()
        db, _ = _db([_c(1, "X", "bullish"), _c(2, "X", "bearish")])
        out = sv.build_ticker_verdict(db, "X")
        self.assertEqual(out["verdict"], "split")
        self.assertIsNone(out["avg_target"])

    def test_no_calls_no_verdict(self):
        db, _ = _db([])
        out = sv.build_ticker_verdict(db, "ZZZ")
        self.assertIsNone(out["verdict"])
        self.assertEqual(out["calls"], [])


if __name__ == "__main__":
    unittest.main()
