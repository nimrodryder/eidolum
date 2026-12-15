"""'What was checked lately' summary + per-source freshness (services/scored_summary.py).

The pure helpers always run. The SQL runs against a real Postgres when
TEST_PG_URL is set (a throwaway local cluster); otherwise it is skipped.
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import scored_summary as ss

NOW = dt.datetime(2026, 12, 10, 9, 0)


class TestHelpers(unittest.TestCase):
    def test_accuracy_counts_close_as_half(self):
        self.assertEqual(ss.accuracy_pct(6, 2, 2), 70.0)
        self.assertIsNone(ss.accuracy_pct(0, 0, 0))

    def test_month_keys_end_with_current_month(self):
        keys = ss._month_keys(NOW, 12)
        self.assertEqual((keys[0], keys[-1], len(keys)), ("2026-01", "2026-12", 12))
        self.assertEqual(ss._month_keys(dt.datetime(2026, 2, 1), 3), ["2025-12", "2026-01", "2026-02"])

    def test_queries_keep_the_visibility_filters(self):
        captured = []

        class Db:
            def execute(self, stmt, params=None):
                captured.append(str(stmt))

                class R:
                    def fetchall(self_inner):
                        return []
                return R()

        out = ss.build_summary(Db(), days=7, now=NOW)
        self.assertEqual(out["scored"]["scored"], 0)
        self.assertEqual(len(captured), 6)
        self.assertIsNone(out["last_checked_at"])
        for sql in captured:
            self.assertIn("source_timestamp_seconds IS NULL", sql)
            self.assertIn("is_reported_speech", sql)
        # third-party fields never leave the database
        for sql in captured:
            for col in ("target_price", "entry_price", "actual_return", "exact_quote",
                        "context", "source_url"):
                self.assertNotIn(col, sql)


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestSqlOnPostgres(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        self.text = text
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, forecasters, ticker_sectors"))
            c.execute(text("CREATE TABLE forecasters (id int PRIMARY KEY, name text, firm text, "
                           "accuracy_score float)"))
            c.execute(text("CREATE TABLE ticker_sectors (ticker text PRIMARY KEY, company_name text)"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, "
                "direction text, outcome text, prediction_date timestamp, evaluation_date timestamp, "
                "window_days int, source_type text, verified_by text, source_timestamp_seconds int, "
                "conviction_level text, is_reported_speech boolean, is_ambiguous_symbol boolean, "
                "is_weak_basket_call boolean, is_holding_disclosure boolean, is_no_claim boolean, "
                "is_no_gradeable_claim boolean, evaluated_at timestamp)"))
            for fid, name, firm in [(1, "Ann Lee", "Big Bank"), (2, "Tube Guy", None),
                                    (3, "x_person", None), (4, "Site User", None)]:
                c.execute(text("INSERT INTO forecasters VALUES (:i, :n, :f, 61.5)"),
                          {"i": fid, "n": name, "f": firm})
            c.execute(text("INSERT INTO ticker_sectors VALUES ('NVDA', 'NVIDIA')"))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()

    def _add(self, fid, outcome, due_days_ago, called_days_ago=200, source_type="article",
             verified_by="massive_benzinga", ts=None, ticker="NVDA", **flags):
        cols = {"f": fid, "t": ticker, "o": outcome, "st": source_type, "vb": verified_by, "ts": ts,
                "pd": NOW - dt.timedelta(days=called_days_ago),
                "ed": NOW - dt.timedelta(days=due_days_ago),
                "rs": flags.get("reported", False),
                "ea": (NOW - dt.timedelta(hours=flags["checked_hours_ago"]))
                if flags.get("checked_hours_ago") is not None else None}
        with self.engine.begin() as c:
            c.execute(self.text(
                "INSERT INTO predictions (forecaster_id, ticker, direction, outcome, prediction_date, "
                "evaluation_date, window_days, source_type, verified_by, source_timestamp_seconds, "
                "is_reported_speech, evaluated_at) VALUES (:f, :t, 'bullish', :o, :pd, :ed, 90, :st, :vb, :ts, :rs, :ea)"),
                cols)

    def test_scored_window_sources_and_ranking(self):
        for o in ("hit", "correct", "near", "miss"):
            self._add(1, o, 2)                                    # Wall St, in window
        self._add(1, "incorrect", 9)                              # due before the window
        self._add(1, "pending", 2)                                # not scored yet
        self._add(1, "hit", 2, reported=True)                     # hidden row
        self._add(2, "hit", 1, source_type="youtube", verified_by="youtube_haiku_v1", ts=42)
        self._add(2, "hit", 1, source_type="youtube", verified_by="youtube_haiku_v1", ts=None)  # hidden
        self._add(3, "miss", 3, source_type="x", verified_by="x_scraper")
        self._add(4, "hit", 1, source_type="user", verified_by="manual")   # community: left out

        s = ss.build_scored(self.db, 7, NOW)
        self.assertEqual((s["from"], s["to"]), ("2026-12-03", "2026-12-10"))
        self.assertEqual(s["by_source"]["wallst"],
                         {"scored": 4, "right": 2, "close": 1, "wrong": 1, "accuracy": 62.5})
        self.assertEqual(s["by_source"]["youtube"]["scored"], 1)
        self.assertEqual(s["by_source"]["x"]["wrong"], 1)
        self.assertEqual((s["scored"], s["right"], s["close"], s["wrong"]), (6, 3, 1, 2))
        # only forecasters with 3+ calls due in the window are ranked
        self.assertEqual([f["forecaster_id"] for f in s["forecasters"]], [1])
        f = s["forecasters"][0]
        self.assertEqual((f["name"], f["firm"], f["source"], f["scored"], f["overall_accuracy"]),
                         ("Ann Lee", "Big Bank", "wallst", 4, 61.5))
        # sample of calls: newest due date first, no community rows, no prices
        self.assertEqual(len(s["calls"]), 6)
        self.assertEqual(s["calls"][0]["source"], "youtube")
        self.assertNotIn(4, {c["forecaster_id"] for c in s["calls"]})
        self.assertEqual(set(s["calls"][0]), {"id", "ticker", "direction", "outcome", "prediction_date",
                                              "evaluation_date", "window_days", "forecaster_id",
                                              "forecaster_name", "source", "company_name"})
        self.assertEqual(s["calls"][0]["company_name"], "NVIDIA")

    def test_freshness_shows_latest_call_and_monthly_gap(self):
        self._add(1, "pending", -80, called_days_ago=3)            # Dec 7
        self._add(1, "pending", -80, called_days_ago=20)           # Nov 20
        for _ in range(3):
            self._add(1, "hit", 100, called_days_ago=190)          # early June
        self._add(2, "pending", -30, called_days_ago=1, source_type="youtube",
                  verified_by="youtube_haiku_v1", ts=5)
        self._add(1, "pending", -400, called_days_ago=-5)          # dated in the future: ignored

        fr = ss.build_freshness(self.db, NOW)
        w = fr["wallst"]
        self.assertEqual((w["latest_call_date"], w["calls_last_7d"], w["calls_last_30d"]),
                         ("2026-12-07", 1, 2))
        months = {m["month"]: m["calls"] for m in w["monthly_calls"]}
        self.assertEqual(len(months), 12)
        self.assertEqual((months["2026-06"], months["2026-08"], months["2026-11"], months["2026-12"]),
                         (3, 0, 1, 1))
        self.assertEqual(fr["youtube"]["latest_call_date"], "2026-12-09")
        self.assertIsNone(fr["x"]["latest_call_date"])

    def test_last_checked_is_newest_scoring_time_within_30_days(self):
        self.assertIsNone(ss.build_last_checked(self.db, NOW))
        self._add(1, "hit", 40, checked_hours_ago=24 * 40)          # too old to count
        self.assertIsNone(ss.build_last_checked(self.db, NOW))
        self._add(1, "miss", 3, checked_hours_ago=30)
        self._add(1, "hit", 2, checked_hours_ago=5)
        self._add(1, "hit", 2, checked_hours_ago=1, reported=True)  # hidden row: ignored
        self._add(1, "hit", 2, checked_hours_ago=-2)                # future: ignored
        self.assertEqual(ss.build_last_checked(self.db, NOW), "2026-12-10T04:00:00Z")


if __name__ == "__main__":
    unittest.main()
