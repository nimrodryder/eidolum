"""Wall St vs YouTube vs X on the same yardsticks (services/source_showdown.py).

The query-shape checks always run. The SQL runs against a real Postgres when
TEST_PG_URL is set (a throwaway local cluster); otherwise it is skipped.
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import source_showdown as sd

NOW = dt.datetime(2026, 12, 12, 9, 0)


class _Db:
    def __init__(self, fail_on_alpha=False):
        self.sql = []
        self.fail_on_alpha = fail_on_alpha
        self.rolled_back = False

    def execute(self, stmt, params=None):
        text = str(stmt)
        self.sql.append(text)
        if self.fail_on_alpha and "prediction_alpha_13w" in text:
            raise RuntimeError("relation prediction_alpha_13w does not exist")

        class R:
            def fetchall(self_inner):
                return []
        return R()

    def rollback(self):
        self.rolled_back = True


class TestQueryShape(unittest.TestCase):
    def test_queries_keep_the_visibility_filters_and_no_third_party_fields(self):
        db = _Db()
        out = sd.build_showdown(db, period="12m", now=NOW)
        self.assertEqual((out["period"], out["from"], out["to"]), ("12m", "2025-12-12", "2026-12-12"))
        self.assertEqual(set(out["sources"]), {"wallst", "youtube", "x"})
        self.assertEqual(len(db.sql), 3)
        for sql in db.sql:
            self.assertIn("source_timestamp_seconds IS NULL", sql)
            self.assertIn("is_reported_speech", sql)
            for col in ("target_price", "entry_price", "exact_quote", "context", "source_url"):
                self.assertNotIn(col, sql)

    def test_all_time_has_no_start_and_bad_period_falls_back(self):
        self.assertIsNone(sd.build_showdown(_Db(), period="all", now=NOW)["from"])
        self.assertEqual(sd.build_showdown(_Db(), period="5y", now=NOW)["period"], "2y")

    def test_missing_returns_table_still_answers_accuracy(self):
        db = _Db(fail_on_alpha=True)
        out = sd.build_showdown(db, now=NOW)
        self.assertTrue(db.rolled_back)
        self.assertEqual(out["sources"]["wallst"]["up_vs_sp500"]["calls"], 0)


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestSqlOnPostgres(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        self.text = text
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, forecasters, ticker_sectors, "
                           "prediction_alpha_13w"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, "
                "direction text, outcome text, prediction_date timestamp, evaluation_date timestamp, "
                "window_days int, sector text, source_type text, verified_by text, "
                "source_timestamp_seconds int, conviction_level text, is_reported_speech boolean, "
                "is_ambiguous_symbol boolean, is_weak_basket_call boolean, "
                "is_holding_disclosure boolean, is_no_claim boolean, is_no_gradeable_claim boolean)"))
            c.execute(text(
                "CREATE TABLE prediction_alpha_13w (prediction_id bigint PRIMARY KEY, "
                "forecaster_id bigint, alpha_13w real, stock_return real, spy_return real, "
                "entry_date date, window_close date)"))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()

    def _add(self, fid, src, direction, outcome, days_ago, alpha=None, stock=None, n=1, ts=1):
        ev = NOW - dt.timedelta(days=days_ago)
        st = {"wallst": "article", "youtube": "youtube", "x": "x", "community": "community"}[src]
        with self.engine.begin() as c:
            for _ in range(n):
                pid = c.execute(self.text(
                    "INSERT INTO predictions (forecaster_id, ticker, direction, outcome, "
                    "prediction_date, evaluation_date, window_days, source_type, "
                    "source_timestamp_seconds) VALUES (:f, 'NVDA', :d, :o, :pd, :ed, 91, :s, :ts) "
                    "RETURNING id"),
                    {"f": fid, "d": direction, "o": outcome, "pd": ev - dt.timedelta(days=91),
                     "ed": ev, "s": st, "ts": ts if src == "youtube" else None}).scalar()
                if alpha is not None:
                    c.execute(self.text(
                        "INSERT INTO prediction_alpha_13w VALUES (:p, :f, :a, :sr, 1.0, :e, :w)"),
                        {"p": pid, "f": fid, "a": alpha, "sr": stock,
                         "e": (ev - dt.timedelta(days=91)).date(), "w": ev.date()})

    def test_three_sources_on_the_same_yardsticks(self):
        # Wall St: forecaster 1, 10 up calls beating SPY by 4, all right.
        self._add(1, "wallst", "bullish", "hit", 100, alpha=4.0, stock=6.0, n=10)
        # Wall St: forecaster 2, 10 up calls lagging by 2, 5 down calls right.
        self._add(2, "wallst", "bullish", "miss", 200, alpha=-2.0, stock=-1.0, n=10)
        self._add(2, "wallst", "bearish", "hit", 200, alpha=3.0, stock=-3.0, n=5)
        # YouTube: forecaster 3, 12 up calls, near, lagging by 1.
        self._add(3, "youtube", "bullish", "near", 50, alpha=-1.0, stock=2.0, n=12)
        # Left out: hidden YouTube row, community, outside 12 months.
        self._add(3, "youtube", "bullish", "hit", 50, alpha=50.0, stock=60.0, n=3, ts=None)
        self._add(4, "community", "bullish", "hit", 50, alpha=50.0, stock=60.0, n=3)
        self._add(1, "wallst", "bullish", "miss", 500, alpha=-30.0, stock=-20.0, n=4)

        out = sd.build_showdown(self.db, period="12m", now=NOW)
        ws, yt, x = (out["sources"][k] for k in ("wallst", "youtube", "x"))
        self.assertEqual(ws["forecasters"], 2)
        self.assertEqual(ws["accuracy"], {"scored": 25, "right": 15, "close": 0, "wrong": 10,
                                          "accuracy": 60.0})
        self.assertEqual(ws["up_vs_sp500"], {"calls": 20, "avg_alpha": 1.0, "median_alpha": 1.0})
        # up calls right when the stock rose (10 of 20), down calls when it fell (5 of 5)
        self.assertEqual(ws["direction"], {"calls": 25, "right_pct": 60.0, "always_up_pct": 40.0})
        self.assertEqual(ws["forecasters_vs_sp500"], {"measured": 2, "beat_sp500": 1})
        self.assertEqual(yt["accuracy"]["scored"], 12)
        self.assertEqual(yt["up_vs_sp500"]["avg_alpha"], -1.0)
        self.assertEqual(yt["forecasters_vs_sp500"], {"measured": 1, "beat_sp500": 0})
        self.assertEqual(x["accuracy"]["scored"], 0)

        # all time brings the old Wall St calls back in
        everything = sd.build_showdown(self.db, period="all", now=NOW)
        self.assertEqual(everything["sources"]["wallst"]["accuracy"]["scored"], 29)


if __name__ == "__main__":
    unittest.main()
