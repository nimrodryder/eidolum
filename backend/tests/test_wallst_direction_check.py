"""Dry run for Wall St rows whose direction differs from their rating (12-25).

Pure parts always run; the end-to-end part runs the script on a scratch
Postgres when TEST_PG_URL is set (psycopg2 form of the URL in TEST_PG_DSN).
"""
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import wallst_direction_check_2026_12_25 as wd  # noqa: E402

OUTP = "Morgan Stanley: Bullish — Maintains Outperform rating on RDN. Target: $24.00"


def row(**kw):
    r = {"direction": "bearish", "target_price": 24.0, "entry_price": 17.69, "context": OUTP,
         "created_day": dt.date(2026, 3, 30)}
    r.update(kw)
    return r


class TestPure(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(wd.parse_context(OUTP)[:2], ("bullish", "bullish"))
        self.assertIsNone(wd.parse_context("free text"))

    def test_writer_old_rule(self):
        self.assertEqual(wd.writer_bucket(row(), "bullish"), "old_target_rule")
        self.assertEqual(wd.writer_bucket(row(created_day=dt.date(2026, 6, 1)), "bullish"), "other")

    def test_writer_boot_phase3(self):
        r = row(direction="neutral", entry_price=23.5)
        self.assertEqual(wd.writer_bucket(r, "bullish"), "boot_phase3")

    def test_holds(self):
        self.assertIsNone(wd.plan_hold(row(), "bullish", "bullish"))
        self.assertEqual(wd.plan_hold(row(), "bullish", "bearish"), "context_sentiment_disagrees_with_rating")
        self.assertEqual(wd.plan_hold(row(target_price=15.0), "bullish", "bullish"), "rating_and_target_disagree")
        self.assertEqual(wd.plan_hold(row(entry_price=23.6), "bullish", "bullish"), "boot_phase3_would_undo")


@unittest.skipUnless(os.environ.get("TEST_PG_URL") and os.environ.get("TEST_PG_DSN"), "TEST_PG_URL/DSN not set")
class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, text
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, forecasters, price_bars, fmp_splits, prediction_alpha_13w"))
            c.execute(text("CREATE TABLE forecasters (id int PRIMARY KEY, name text, firm text)"))
            c.execute(text("CREATE TABLE price_bars (ticker text, bar_date date, close real)"))
            c.execute(text("CREATE TABLE fmp_splits (symbol text, date date, numerator real, denominator real)"))
            c.execute(text("CREATE TABLE prediction_alpha_13w (prediction_id int, alpha_13w real, window_close date)"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, direction text, "
                "outcome text, verified_by text, source_type text, context text, target_price real, entry_price real, "
                "actual_return real, window_days int, prediction_date timestamp, evaluation_date timestamp, "
                "evaluated_at timestamp, created_at timestamp, evaluation_summary text, is_duplicate_copy boolean, duplicate_of_id int, "
                "prediction_category text, sector text, conviction_level text, is_reported_speech boolean, "
                "is_ambiguous_symbol boolean, is_weak_basket_call boolean, is_holding_disclosure boolean, "
                "is_no_claim boolean, is_no_gradeable_claim boolean, source_timestamp_seconds int, "
                "source_timestamp_method text)"))
            c.execute(text("INSERT INTO forecasters VALUES (1, 'A', 'Firm')"))
            d0 = dt.date(2025, 1, 2)
            for i in range(200):
                day = d0 + dt.timedelta(days=i)
                c.execute(text("INSERT INTO price_bars VALUES ('RDN', :d, :c)"), {"d": day, "c": 17.69 + i * 0.05})

            def add(**kw):
                cols = {"forecaster_id": 1, "ticker": "RDN", "verified_by": "massive_benzinga",
                        "source_type": "article", "context": OUTP, "target_price": 24.0, "entry_price": 17.69,
                        "window_days": 90, "prediction_date": d0, "evaluation_date": d0 + dt.timedelta(days=90),
                        "created_at": dt.datetime(2026, 3, 30), "evaluation_summary": "Target $24 on RDN — entry $26.00"}
                cols.update(kw)
                k = ", ".join(cols)
                v = ", ".join(f":{x}" for x in cols)
                c.execute(text(f"INSERT INTO predictions ({k}) VALUES ({v})"), cols)
            add(direction="bearish", outcome="hit")                       # flipped, scored
            add(direction="bearish", outcome="pending")                   # flipped, pending
            add(direction="bearish", outcome="unresolved", is_duplicate_copy=True, duplicate_of_id=1)  # hidden copy of 1
            add(direction="bullish", outcome="hit")                       # fine
            add(direction="bullish", outcome="miss", is_duplicate_copy=True, context="")  # hidden copy, scored
            add(direction="bearish", outcome="hit", created_at=dt.datetime(2026, 7, 1))  # flipped, later
            add(direction="bearish", outcome="miss")   # flipped, but its stored verdict is not the rebuild's

    def test_dry_run_reads_only_and_counts(self):
        out = tempfile.mkdtemp()
        env = dict(os.environ, DATABASE_URL=os.environ["TEST_PG_DSN"])
        env.pop("DATABASE_PUBLIC_URL", None)
        p = subprocess.run([sys.executable, os.path.join(os.path.dirname(wd.__file__), os.path.basename(wd.__file__)),
                            "--out", out], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        s = json.load(open(os.path.join(out, "summary.json")))
        inv = s["investigate"]
        self.assertEqual(inv["mismatch_all"], 5)
        self.assertEqual(inv["mismatch_copies"], 1)
        self.assertEqual(inv["mismatch_on_site"], 4)
        self.assertEqual(inv["mismatch_on_site_scored"], 3)
        self.assertEqual(inv["on_site_by_writer_fit"], {"old_target_rule": 3, "other": 1})
        self.assertEqual(inv["summary_entry_test"], {"summary_entry_side_matches_stored": 4})
        self.assertEqual(s["plan"]["status"], {"rescored": 3, "direction_only": 1})
        self.assertEqual(s["plan"]["holds"], {"in_plan": 3, "rebuild_old_differs_from_stored": 1})
        self.assertEqual(s["plan"]["rebuild_with_old_direction_matches_stored"], "2/3")
        self.assertEqual(s["impact_in_plan_only"]["hidden_copies_of_changed_rows"], 1)
        self.assertEqual(s["read_only_session"], "on")
        # the scored hidden copy (a miss) stays out of the site accuracy
        self.assertEqual(s["impact_in_plan_only"]["site_accuracy_before"], 75.0)  # 60.0 with the copy
        from sqlalchemy import text
        with self.engine.connect() as c:
            dirs = [r[0] for r in c.execute(text("SELECT direction FROM predictions ORDER BY id"))]
        self.assertEqual(dirs, ["bearish", "bearish", "bearish", "bullish", "bullish", "bearish", "bearish"])


if __name__ == "__main__":
    unittest.main()
