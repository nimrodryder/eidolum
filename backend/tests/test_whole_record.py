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

    def test_stricter_rule_2026_12_18(self):
        ok = dict(beat_share=60.0, above_trimmed=2.0, span_days=400)
        self.assertEqual(wr.judge(80, 60.0, 40, 5.0, **ok), ("proven", None))
        # Meet Kevin, 2026-12-18: level with the S&P on average, 37.5% of
        # calls beat it, behind it without the best 3 calls, 9 months of calls.
        self.assertEqual(wr.judge(98, 51.0, 87, 0.2, beat_share=37.5, above_trimmed=-3.2,
                                  span_days=270), ("not_proven", "short_history"))
        self.assertEqual(wr.judge(98, 51.0, 87, 0.2, beat_share=37.5, above_trimmed=-3.2,
                                  span_days=400), ("weak", "most_calls_behind"))
        self.assertEqual(wr.judge(98, 51.0, 87, 6.0, beat_share=55.0, above_trimmed=-0.5,
                                  span_days=400), ("weak", "rests_on_few_calls"))
        self.assertEqual(wr.judge(98, 51.0, 87, 6.0, beat_share=50.0, above_trimmed=1.0,
                                  span_days=400), ("weak", "most_calls_behind"))   # half is not more than half
        self.assertEqual(wr.judge(98, 51.0, 87, -1.0, **ok), ("weak", "behind_sp500"))
        self.assertEqual(wr.judge(20, 51.0, 87, 6.0, **ok), ("not_proven", "few_checked"))
        self.assertEqual(wr.judge(98, 49.0, 87, 6.0, **ok), ("weak", "low_accuracy"))
        self.assertEqual(wr.judge(98, 51.0, 29, 6.0, **ok), ("not_proven", "few_up_calls"))


class TestDiffScript(unittest.TestCase):
    def test_old_vs_new(self):
        from scripts import whole_record_diff_2026_12_18 as diff

        base = {"checked_calls": 120, "accuracy_pct": 50.8, "up_calls_measured": 88,
                "avg_13_week_return_above_sp500_pct": 0.22}
        records = {
            9944: {**base, "record": "weak", "record_reason": "most_calls_behind"},   # was proven
            35: {**base, "accuracy_pct": 46.5, "record": "weak", "record_reason": "low_accuracy"},
            621: {**base, "avg_13_week_return_above_sp500_pct": 7.3, "record": "proven",
                  "record_reason": None},
        }
        rows, summary = diff.compare(records, {9944: ("Meet Kevin", "youtube")})
        self.assertEqual([(r["id"], r["old"], r["new"]) for r in rows],
                         [(9944, "proven", "weak"), (621, "proven", "proven")])
        self.assertEqual(rows[0]["name"], "Meet Kevin")
        self.assertEqual(summary["changes"], {"proven -> weak": 1})
        self.assertEqual(summary["new_reasons_for_lost_proven"], {"most_calls_behind": 1})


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
                "direction text, outcome text, prediction_date timestamp, source_type text, verified_by text, "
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
             close=None, ticker=None, day=None, source="article"):
        """n calls, each on its own stock and month unless ``ticker`` / ``day``
        pin them (to make repeats); 13-week results close a month apart."""
        with self.engine.begin() as c:
            for i in range(n):
                self._seq = getattr(self, "_seq", 0) + 1
                d = day or dt.datetime(2023, 1, 1) + dt.timedelta(days=31 * self._seq)
                pid = c.execute(self.text(
                    "INSERT INTO predictions (forecaster_id, ticker, direction, outcome, "
                    "prediction_date, source_type, source_timestamp_seconds) "
                    "VALUES (:f, :t, :d, :o, :pd, :src, 60) RETURNING id"),
                    {"f": fid, "t": ticker or f"T{self._seq}", "d": direction, "o": outcome,
                     "pd": d, "src": source}).scalar()
                if stock is not None:
                    w = close or (d.date() + dt.timedelta(days=91))
                    c.execute(self.text("INSERT INTO prediction_alpha_13w VALUES (:p, :w, :a, :s, :m)"),
                              {"p": pid, "w": w, "a": stock - spy, "s": stock, "m": spy})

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
        self.assertEqual((a["distinct_checked_calls"], a["distinct_accuracy_pct"]),
                         (35, a["accuracy_pct"]))
        # Only calls to rise whose 13 weeks are over: 32 of them.
        self.assertEqual(a["up_calls_measured"], 32)
        stock = (20 * 12.0 + 4 * 2.0 + 8 * -3.0) / 32
        self.assertEqual(a["avg_13_week_return_above_sp500_pct"], round(stock - 4.0, 2))
        self.assertEqual(a["up_calls_beat_sp500_pct"], round(100 * 20 / 32, 1))
        # Best 5% of 32 calls = 2 calls of +8 dropped.
        self.assertEqual(a["above_sp500_without_best_5pct"],
                         round((18 * 8.0 + 4 * -2.0 + 8 * -7.0) / 30, 2))
        self.assertGreaterEqual(a["measured_span_days"], 365)
        self.assertEqual((a["record"], a["record_reason"]), ("proven", None))
        self.assertEqual((recs[2]["record"], recs[2]["up_calls_measured"]), ("not_proven", 0))
        # The profile path gives the same block when the shared one is cold.
        wr._cache.update(at=0.0, records=None)
        one = wr.whole_record_for(self.db, 1, {"hits": 23, "nears": 4, "misses": 8})
        self.assertEqual(one, a)

    def test_repeats_count_once(self):
        # One video stored as 4 PLTR calls, plus a second PLTR call the same
        # month: one call. A PLTR call the next month is a new call.
        day = dt.datetime(2026, 2, 4)
        self._add(3, "hit", 4, ticker="PLTR", day=day, stock=20.0, spy=2.0)
        self._add(3, "miss", 1, ticker="pltr", day=dt.datetime(2026, 2, 20), stock=-10.0, spy=2.0)
        self._add(3, "hit", 1, ticker="PLTR", day=dt.datetime(2026, 3, 2), stock=5.0, spy=1.0)
        rec = wr.whole_records(self.db)[3]
        self.assertEqual((rec["checked_calls"], rec["distinct_checked_calls"]), (6, 2))
        # Feb: 4 right + 1 wrong = 0.8; Mar: 1.0.
        self.assertEqual(rec["distinct_accuracy_pct"], 90.0)
        self.assertEqual((rec["up_calls_measured"], rec["distinct_up_calls"]), (6, 2))
        feb = (4 * 18.0 + -12.0) / 5
        self.assertEqual(rec["distinct_avg_above_sp500_pct"], round((feb + 4.0) / 2, 2))
        self.assertEqual((rec["record"], rec["record_reason"]), ("not_proven", "few_checked"))

    def test_a_lead_from_a_few_calls_is_weak(self):
        # Meet Kevin's shape: 34 calls 2 points behind, 2 huge winners.
        self._add(4, "hit", 18, stock=2.0, spy=4.0)
        self._add(4, "miss", 16, stock=2.0, spy=4.0)
        self._add(4, "hit", 2, stock=100.0, spy=4.0)
        rec = wr.whole_records(self.db)[4]
        self.assertGreater(rec["distinct_avg_above_sp500_pct"], 0)
        self.assertEqual((rec["record"], rec["record_reason"]), ("weak", "most_calls_behind"))

    def test_mostly_video_calls_are_not_proven_while_rechecked(self):
        # 2026-12-22: the same proven shape as forecaster 1, but 20 of 32
        # calls come from videos; with 12 from videos it stays proven.
        for fid, videos in ((5, 20), (6, 12)):
            self._seq = 0  # both start in 2023, so every 13 weeks is over
            self._add(fid, "hit", videos, stock=12.0, spy=4.0, source="youtube")
            self._add(fid, "hit", 20 - videos, stock=12.0, spy=4.0)
            self._add(fid, "miss", 12, stock=-1.0, spy=4.0)
        recs = wr.whole_records(self.db)
        self.assertEqual(recs[5]["video_calls_pct"], round(100 * 20 / 32, 1))
        self.assertEqual((recs[5]["record"], recs[5]["record_reason"]),
                         ("not_proven", "videos_rechecking"))
        self.assertEqual((recs[6]["record"], recs[6]["record_reason"]), ("proven", None))
        with patch.object(wr, "VIDEOS_RECHECKING", False):
            wr._cache.update(at=0.0, records=None)
            self.assertEqual(wr.whole_records(self.db)[5]["record"], "proven")


class TestVideoCap(unittest.TestCase):
    def test_only_a_proven_record_is_capped(self):
        up = {"distinct_up_calls": 40, "distinct_avg_above_sp500_pct": 5.0,
              "up_calls_beat_sp500_pct": 60.0, "above_sp500_without_best_5pct": 2.0,
              "measured_span_days": 400}
        self.assertEqual(wr._block(30, 0, 10, 40, 75.0, 30, up=up)["record_reason"],
                         "videos_rechecking")
        self.assertEqual(wr._block(30, 0, 10, 40, 75.0, 20, up=up)["record"], "proven")  # half is not more
        weak = wr._block(10, 0, 30, 40, 25.0, 40, up=up)
        self.assertEqual((weak["record"], weak["record_reason"]), ("weak", "low_accuracy"))


if __name__ == "__main__":
    unittest.main()
