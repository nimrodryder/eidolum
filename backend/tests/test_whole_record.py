"""One verdict per forecaster on the whole record (services/whole_record).

Nimrod, 2026-12-16: a period or a filter decides what a forecaster is
ranked on, never whether their record is proven. Pins the rule, that every
board row and the profile carry the same verdict, that best experts use it,
and (with TEST_PG_URL) the two grouped queries on a real Postgres.
"""
import datetime as dt
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import whole_record as wr


class TestVerdict(unittest.TestCase):
    def test_rule(self):
        self.assertEqual(wr.verdict(74, 70.9, 68, 29.0), "proven")      # Asiya Merchant, 2 years
        self.assertEqual(wr.verdict(18, 70.0, 68, 29.0), "not_proven")  # too few checked calls
        self.assertEqual(wr.verdict(121, 77.3, 1, 3.0), "not_proven")   # too few calls to rise
        self.assertEqual(wr.verdict(80, 49.9, 40, 5.0), "weak")
        self.assertEqual(wr.verdict(80, 50.0, 40, 5.0), "proven")       # at least half
        self.assertEqual(wr.verdict(80, 60.0, 40, -0.1), "weak")


class TestAttach(unittest.TestCase):
    def setUp(self):
        wr._cache.update(at=0.0, records=None)

    def tearDown(self):
        wr._cache.update(at=0.0, records=None)

    def test_rows_get_the_block_and_the_build_is_cached(self):
        rec = {"checked_calls": 74, "record": "proven"}
        with patch.object(wr, "_build", return_value={5: rec}) as build:
            rows = [{"id": 5, "name": "A"}, {"id": 6, "name": "B"}, {"name": "no id"}]
            wr.attach(MagicMock(), rows)
            wr.attach(MagicMock(), [{"id": 5}])
        self.assertEqual(build.call_count, 1)
        self.assertIs(rows[0]["whole_record"], rec)
        self.assertNotIn("whole_record", rows[1])

    def test_a_failed_build_keeps_the_last_good_answer(self):
        wr._cache.update(at=0.0, records={5: {"record": "weak"}})
        with patch.object(wr, "_build", side_effect=RuntimeError("timeout")):
            self.assertEqual(wr.whole_records(MagicMock()), {5: {"record": "weak"}})

    def test_leaderboard_answer_attaches_but_not_on_the_week_tab(self):
        from routers import leaderboard as lb

        with patch.object(lb, "_leaderboard_answer", side_effect=lambda db, **k: [{"id": 5}]), \
             patch.object(wr, "_build", return_value={5: {"record": "proven"}}):
            self.assertEqual(lb.leaderboard_answer(MagicMock(), sort="accuracy")[0]["whole_record"],
                             {"record": "proven"})
            self.assertNotIn("whole_record", lb.leaderboard_answer(MagicMock(), tab="week")[0])

    def test_best_experts_use_the_whole_record(self):
        from routers import simple_views as sv

        board = [
            {"id": 1, "alpha": 6.0, "alpha_calls": 40, "accuracy_rate": 70, "evaluated_predictions": 15},
            {"id": 2, "alpha": 5.0, "alpha_calls": 40, "accuracy_rate": 70, "evaluated_predictions": 90},
        ]
        records = {1: {"record": "proven"}, 2: {"record": "weak"}}
        with patch("routers.leaderboard._alpha_leaderboard_cached", return_value=board), \
             patch.object(wr, "whole_records", return_value=records):
            self.assertEqual(list(sv.best_experts(MagicMock())), [1])
        # Without the records (a failed build) the board's own counts decide.
        with patch("routers.leaderboard._alpha_leaderboard_cached", return_value=board), \
             patch.object(wr, "whole_records", return_value={}):
            self.assertEqual(list(sv.best_experts(MagicMock())), [2])


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestOnPostgres(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        wr._cache.update(at=0.0, records=None)
        self.text = text
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, prediction_alpha_13w"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, "
                "direction text, outcome text, source_type text, verified_by text, "
                "source_timestamp_seconds int, conviction_level text, is_reported_speech boolean, "
                "is_ambiguous_symbol boolean, is_weak_basket_call boolean, "
                "is_holding_disclosure boolean, is_no_claim boolean, is_no_gradeable_claim boolean)"))
            c.execute(text(
                "CREATE TABLE prediction_alpha_13w (prediction_id int PRIMARY KEY, window_close date, "
                "alpha_13w float, stock_return float, spy_return float)"))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        wr._cache.update(at=0.0, records=None)

    def _add(self, fid, outcome, n, direction="bullish", stock=None, spy=None,
             close=dt.date(2025, 6, 1)):
        with self.engine.begin() as c:
            for _ in range(n):
                pid = c.execute(self.text(
                    "INSERT INTO predictions (forecaster_id, ticker, direction, outcome, source_type) "
                    "VALUES (:f, 'NVDA', :d, :o, 'article') RETURNING id"),
                    {"f": fid, "d": direction, "o": outcome}).scalar()
                if stock is not None:
                    c.execute(self.text("INSERT INTO prediction_alpha_13w VALUES (:p, :w, :a, :s, :m)"),
                              {"p": pid, "w": close, "a": stock - spy, "s": stock, "m": spy})

    def test_whole_history_counts_and_returns(self):
        self._add(1, "hit", 20, stock=12.0, spy=4.0)
        self._add(1, "near", 4, stock=2.0, spy=4.0)
        self._add(1, "miss", 8, stock=-3.0, spy=4.0)
        self._add(1, "pending", 5, stock=9.0, spy=1.0, close=dt.date.today() + dt.timedelta(days=30))
        self._add(1, "hit", 3, direction="bearish", stock=-10.0, spy=2.0)
        self._add(2, "hit", 10)
        recs = wr.whole_records(self.db)
        a = recs[1]
        self.assertEqual((a["checked_calls"], a["right"], a["close"], a["wrong"]), (35, 23, 4, 8))
        self.assertEqual(a["accuracy_pct"], round((23 + 2) / 35 * 100, 1))
        # Only calls to rise whose 13 weeks are over: 32 of them.
        self.assertEqual(a["up_calls_measured"], 32)
        stock = (20 * 12.0 + 4 * 2.0 + 8 * -3.0) / 32
        self.assertEqual(a["avg_13_week_return_above_sp500_pct"], round(stock - 4.0, 2))
        self.assertEqual(a["record"], "proven")
        self.assertEqual((recs[2]["record"], recs[2]["up_calls_measured"]), ("not_proven", 0))
        # The profile's own counts give the same block when the shared one is cold.
        wr._cache.update(at=0.0, records=None)
        one = wr.whole_record_for(self.db, 1, {"hits": 23, "nears": 4, "misses": 8})
        self.assertEqual({k: one[k] for k in ("record", "up_calls_measured", "accuracy_pct")},
                         {k: a[k] for k in ("record", "up_calls_measured", "accuracy_pct")})


if __name__ == "__main__":
    unittest.main()
