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


def _db(calls, names=None, everyone=None):
    captured = []
    db = MagicMock()

    def _execute(stmt, params=None):
        sql = str(stmt)
        captured.append({"sql": sql, "params": params or {}})
        res = MagicMock()
        if "ticker_sectors" in sql:
            res.fetchall.return_value = list((names or {}).items())
        elif "FILTER (WHERE direction" in sql:
            res.fetchall.return_value = [(t, u, d) for t, (u, d) in (everyone or {}).items()]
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

    def test_best_experts_need_30_up_calls(self):
        board = BOARD + [{"id": 5, "name": "Firm", "slug": "firm", "alpha": 15.5, "alpha_calls": 16},
                         {"id": 6, "name": "Long", "slug": "long", "alpha": 3.0, "alpha_calls": 30}]
        with patch("routers.leaderboard._alpha_leaderboard_cached", return_value=board) as m:
            self.assertEqual(set(sv.best_experts(MagicMock())), {1, 2, 3, 6})
            self.assertEqual(m.call_args.kwargs.get("min_predictions"), sv.BEST_MIN_CALLS)

    def test_best_experts_need_half_right(self):
        board = BOARD + [{"id": 7, "name": "Low", "slug": "low", "alpha": 8.7, "alpha_calls": 46, "accuracy_rate": 44.6},
                         {"id": 8, "name": "Even", "slug": "even", "alpha": 2.0, "alpha_calls": 40, "accuracy_rate": 50.0}]
        with patch("routers.leaderboard._alpha_leaderboard_cached", return_value=board):
            self.assertEqual(set(sv.best_experts(MagicMock())), {1, 2, 3, 8})

    def test_best_experts_need_30_checked_calls(self):
        # Live 2026-12-16: 98 up calls on returns but 15 checked calls behind
        # the accuracy. Top-ranked needs 30 of both, so no name needs a warning.
        board = BOARD + [{"id": 9, "name": "Fool", "slug": "fool", "alpha": 6.7, "alpha_calls": 98,
                          "accuracy_rate": 60.0, "evaluated_predictions": 15},
                         {"id": 10, "name": "Svan", "slug": "svan", "alpha": 4.5, "alpha_calls": 61,
                          "accuracy_rate": 60.5, "evaluated_predictions": 215},
                         {"id": 11, "name": "Edge", "slug": "edge", "alpha": 4.0, "alpha_calls": 40,
                          "accuracy_rate": 55.0, "scored_count": 30}]
        with patch("routers.leaderboard._alpha_leaderboard_cached", return_value=board):
            self.assertEqual(set(sv.best_experts(MagicMock())), {1, 2, 3, 10, 11})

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


class TestVideoCheck(unittest.TestCase):
    def setUp(self):
        sv._cache.clear()

    def test_youtube_id_forms(self):
        vid = "dQw4w9WgXcQ"
        for url in [f"https://www.youtube.com/watch?v={vid}", f"https://youtu.be/{vid}?t=30",
                    f"https://m.youtube.com/watch?feature=share&v={vid}", f"https://www.youtube.com/shorts/{vid}",
                    f"https://youtube.com/live/{vid}", vid]:
            self.assertEqual(sv.youtube_id(url), vid, url)
        self.assertIsNone(sv.youtube_id("https://example.com/watch?v=abc"))
        self.assertIsNone(sv.youtube_id(""))

    def test_not_tracked(self):
        db = MagicMock()
        res = MagicMock(); res.fetchone.return_value = None; res.fetchall.return_value = []
        db.execute.return_value = res
        self.assertEqual(sv.build_video_check(db, "dQw4w9WgXcQ")["status"], "not_tracked")

    def test_found_dedupes_calls(self):
        db = MagicMock()
        video = (5, 9, "My picks", datetime(2026, 11, 1))
        calls = [(1, 9, "NVDA", "bullish", 200, datetime(2026, 11, 1), "pending"),
                 (2, 9, "NVDA", "bullish", 210, datetime(2026, 11, 1), "pending"),
                 (3, 9, "TGT", "bearish", None, datetime(2026, 11, 1), "hit")]
        def _execute(stmt, params=None):
            sql = str(stmt); res = MagicMock()
            if "FROM videos WHERE youtube_id" in sql and "predictions" not in sql:
                res.fetchone.return_value = video
            elif "FROM forecasters" in sql:
                res.fetchone.return_value = (9, "Meet Someone", None, None)
            else:
                res.fetchall.return_value = calls
            return res
        db.execute.side_effect = _execute
        out = sv.build_video_check(db, "dQw4w9WgXcQ")
        self.assertEqual(out["status"], "found")
        self.assertEqual(out["expert"]["slug"], "meet-someone")
        self.assertEqual([(c["ticker"], c["direction"]) for c in out["calls"]], [("NVDA", "up"), ("TGT", "down")])


if __name__ == "__main__":
    unittest.main()


class TestSimpleStocks(unittest.TestCase):
    def setUp(self):
        sv._cache.clear()
        self.p = patch("routers.leaderboard._alpha_leaderboard_cached", return_value=BOARD)
        self.p.start()

    def tearDown(self):
        self.p.stop()

    def test_stocks_list_verdicts_and_everyone_line(self):
        calls = [
            _c(1, "NVDA", "bullish", 200), _c(2, "NVDA", "bullish", 220), _c(3, "NVDA", "bearish"),
            _c(1, "TGT", "bearish", 100), _c(2, "TGT", "bearish", 110),
            _c(1, "PYPL", "bullish"), _c(2, "PYPL", "bearish"),
            _c(3, "AAPL", "bullish", 250),                     # one expert: left out
        ]
        db, captured = _db(calls, {"NVDA": "NVIDIA"},
                           everyone={"NVDA": (39, 11), "TGT": (3, 1)})
        out = sv.build_stocks(db)
        by = {s["ticker"]: s for s in out["stocks"]}
        self.assertEqual(set(by), {"NVDA", "TGT", "PYPL"})
        self.assertEqual(out["stocks"][0]["ticker"], "NVDA")       # most covered first
        self.assertEqual((by["NVDA"]["verdict"], by["NVDA"]["up"], by["NVDA"]["down"]), ("up", 2, 1))
        self.assertEqual(by["NVDA"]["avg_target"], 210.0)
        self.assertEqual(by["NVDA"]["company_name"], "NVIDIA")
        self.assertEqual(by["NVDA"]["everyone"], {"up": 39, "down": 11, "total": 50, "up_pct": 78})
        self.assertEqual(by["TGT"]["verdict"], "down")
        self.assertEqual(by["PYPL"]["verdict"], "split")
        self.assertIsNone(by["PYPL"]["avg_target"])
        self.assertIsNone(by["PYPL"]["everyone"])
        self.assertEqual(out["counts"], {"up": 1, "down": 1, "split": 1})
        everyone_sql = [c for c in captured if "FILTER (WHERE direction" in c["sql"]][0]
        self.assertIn("p.outcome = 'pending'", everyone_sql["sql"])
        self.assertIn("source_timestamp_seconds IS NULL", everyone_sql["sql"])
        self.assertNotIn("fids", everyone_sql["params"])           # everyone, not only the best

    def test_ticker_verdict_has_everyone_line(self):
        db, _ = _db([_c(1, "NVDA", "bullish", 200)], everyone={"NVDA": (3, 1)})
        out = sv.build_ticker_verdict(db, "nvda")
        self.assertEqual(out["everyone"]["up_pct"], 75)

    def test_everyone_rounding_and_empty(self):
        self.assertIsNone(sv._everyone((0, 0)))
        self.assertEqual(sv._everyone((1, 2))["up_pct"], 33)


class TestBestExpertsNow(unittest.TestCase):
    """GET /api/simple/best-experts-now: every stock a best expert has an
    open call on, nothing cut, with sector and the experts' own numbers."""

    def setUp(self):
        sv._cache.clear()
        board = [dict(r, platform="institutional", rank=i + 1, accuracy_rate=60.0,
                      evaluated_predictions=40, alpha_calls=30, hits=22, nears=4, misses=14)
                 for i, r in enumerate(BOARD)]
        self.p = patch("routers.leaderboard._alpha_leaderboard_cached", return_value=board)
        self.p.start()

    def tearDown(self):
        self.p.stop()

    def _db(self, calls):
        db = MagicMock()

        def _execute(stmt, params=None):
            sql = str(stmt)
            res = MagicMock()
            if "ticker_sectors" in sql:
                res.fetchall.return_value = [("NVDA", "NVIDIA", "Technology"),
                                             ("XOM", "Exxon", "CRUDE PETROLEUM & NATURAL GAS"),
                                             ("PYPL", "PayPal", "some label nobody can place")]
            elif "FILTER (WHERE direction" in sql:
                res.fetchall.return_value = [("NVDA", 30, 3)]
            elif "MAX(p.prediction_date)" in sql:
                res.scalar.return_value = datetime(2026, 6, 22, 14, 0)
            else:
                res.fetchall.return_value = calls
            return res

        db.execute.side_effect = _execute
        return db

    def test_keeps_single_expert_down_and_split_stocks(self):
        calls = [
            _c(2, "NVDA", "bullish"), _c(1, "NVDA", "bullish"),
            _c(3, "XOM", "bearish"),                          # one expert only
            _c(1, "PYPL", "bullish"), _c(2, "PYPL", "bearish"),
            _c(4, "ZZZ", "bullish"),                          # not a best expert
        ]
        out = sv.build_best_experts_now(self._db(calls))
        by = {s["ticker"]: s for s in out["stocks"]}
        self.assertEqual(set(by), {"NVDA", "XOM", "PYPL"})
        nv = by["NVDA"]
        self.assertEqual((nv["up"], nv["down"], nv["verdict"], nv["sector"]), (2, 0, "up", "Technology"))
        self.assertEqual([c["expert_id"] for c in nv["calls"]], [1, 2])  # best first
        self.assertEqual(nv["calls"][0]["date"][:10], "2026-11-20")
        self.assertEqual(nv["everyone"]["up_pct"], 91)
        self.assertEqual(by["XOM"]["verdict"], "down")
        # Raw SEC labels are turned into Eidolum's sector names, so the
        # plug-in's sector filter finds the stock.
        self.assertEqual(by["XOM"]["sector"], "Energy")
        self.assertEqual(by["PYPL"]["verdict"], "split")
        self.assertIsNone(by["PYPL"]["sector"])
        self.assertEqual(out["best_expert_count"], 3)
        ann = next(e for e in out["experts"] if e["id"] == 1)
        self.assertEqual((ann["platform"], ann["scored_count"], ann["hits"], ann["rank"]),
                         ("institutional", 40, 22, 1))
        # No prices or targets: the plug-in must never pass them on.
        self.assertNotIn("target", str(out))

    def test_an_empty_list_says_how_old_the_newest_call_is(self):
        # 2026-12-22: every best expert's newest call was from June, so the
        # "now" list was empty with no reason given.
        out = sv.build_best_experts_now(self._db([]))
        self.assertEqual((out["stocks"], out["newest_call_date"]), ([], "2026-06-22"))
        sv._cache.clear()
        full = sv.build_best_experts_now(self._db([_c(1, "NVDA", "bullish")]))
        self.assertIsNone(full["newest_call_date"])

    def test_each_open_call_carries_its_id_so_its_seal_can_be_read(self):
        calls = [_c(1, "NVDA", "bullish") + (781234,), _c(2, "NVDA", "bullish")]
        out = sv.build_best_experts_now(self._db(calls))
        ids = {c["expert_id"]: c["id"] for c in out["stocks"][0]["calls"]}
        self.assertEqual(ids, {1: 781234, 2: None})
