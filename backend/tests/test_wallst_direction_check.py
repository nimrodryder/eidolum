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

    def test_boot_row_scored_before_it_was_set_neutral(self):
        """12-25 run 4: the boot block set direction neutral without a
        re-score, so the stored verdict matches a rebuild with the RATING's
        direction, not with 'neutral' (1,421 of 1,430 rows were held)."""
        r = row(direction="neutral", entry_price=23.5, outcome="hit")
        self.assertTrue(wd.verdict_explained(r, "boot_phase3", "miss", "hit"))
        self.assertFalse(wd.verdict_explained(r, "boot_phase3", "miss", "miss"))
        # other writers keep the strict rule
        self.assertFalse(wd.verdict_explained(row(outcome="hit"), "old_target_rule", "miss", "hit"))
        self.assertTrue(wd.verdict_explained(row(outcome="hit"), "old_target_rule", "hit", "miss"))

    def test_alpha_fill_is_the_job_sql_narrowed_to_ids(self):
        """12-25: the job's 3-year lookback left 1,785 older calls of plan
        27c613aa without a 13-week row; the fill takes the plan's ids instead."""
        from jobs.refresh_alpha_13w import _FILL_SQL
        sql = wd.alpha_fill_sql()
        self.assertIn("AND p.id = ANY(:ids)", sql)
        self.assertEqual(sql.replace("AND p.id = ANY(:ids)\n      ", ""), _FILL_SQL)
        self.assertIn("ON CONFLICT (prediction_id) DO NOTHING", sql)

    def test_boot_hold_lifts_only_with_the_flag(self):
        """12-25: PR 224 removed the boot block; .5 plans its 3,595 rows only
        when --boot-writer-removed is given. The other holds stay."""
        try:
            wd.BOOT_WRITER_REMOVED[0] = True
            self.assertIsNone(wd.plan_hold(row(entry_price=23.6), "bullish", "bullish"))
            self.assertEqual(wd.plan_hold(row(entry_price=23.6), "bullish", "bearish"),
                             "context_sentiment_disagrees_with_rating")
            self.assertEqual(wd.plan_hold(row(target_price=15.0), "bullish", "bullish"), "rating_and_target_disagree")
        finally:
            wd.BOOT_WRITER_REMOVED[0] = False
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
            c.execute(text("CREATE TABLE prediction_alpha_13w (prediction_id bigint PRIMARY KEY, forecaster_id int, "
                           "alpha_13w real, stock_return real, spy_return real, entry_date date, window_close date)"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, direction text, "
                "outcome text, verified_by text, source_type text, context text, target_price real, entry_price real, "
                "actual_return real, alpha real, sp500_return real, window_days int, prediction_date timestamp, evaluation_date timestamp, "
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
                        "created_at": dt.datetime(2026, 3, 30), "evaluation_summary": "Target $24 on RDN — entry $26.00",
                        "actual_return": -25.0, "alpha": -21.0, "sp500_return": 4.0}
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
            # 13-week alpha rows: 1 is in the plan (flips), 4 is not touched
            for pid, a, sr, spy in ((1, -21.0, 25.0, 4.0), (4, 21.0, 25.0, 4.0)):
                c.execute(text("INSERT INTO prediction_alpha_13w VALUES (:p, 1, :a, :s, :y, :d, :w)"),
                          {"p": pid, "a": a, "s": sr, "y": spy, "d": d0, "w": d0 + dt.timedelta(days=91)})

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

    def test_split_scale_row_is_planned_at_call_scale(self):
        """B1: Underperform, target 100, stored (adjusted) entry 30, a 4:1
        split after the call: at the call's scale the entry was 120, so the
        target sits below it and agrees with the rating."""
        from sqlalchemy import text
        d0 = dt.date(2025, 1, 2)
        with self.engine.begin() as c:
            for i in range(200):
                c.execute(text("INSERT INTO price_bars VALUES ('SPL', :d, :c)"),
                          {"d": d0 + dt.timedelta(days=i), "c": 30.0 + i * 0.05})
            c.execute(text("INSERT INTO fmp_splits VALUES ('SPL', :d, 4, 1)"), {"d": d0 + dt.timedelta(days=150)})
            c.execute(text(
                "INSERT INTO predictions (forecaster_id, ticker, verified_by, source_type, context, target_price, "
                "entry_price, window_days, prediction_date, evaluation_date, created_at, evaluation_summary, "
                "actual_return, alpha, sp500_return, direction, outcome) VALUES (1, 'SPL', 'massive_benzinga', "
                "'article', 'UBS: Bearish — Maintains Underperform rating on SPL. Target: $100.00', 100, 30, 90, "
                ":d0, :d1, :cr, 'Target $100 on SPL', 15.0, 11.0, 4.0, 'bullish', 'hit') RETURNING id"),
                {"d0": d0, "d1": d0 + dt.timedelta(days=90), "cr": dt.datetime(2026, 3, 30)})
        out = tempfile.mkdtemp()
        p = self._run("--out", out, "--rating-wins")
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        s = json.load(open(os.path.join(out, "summary.json")))
        self.assertEqual(s["plan"]["holds"].get("target_far_from_entry_split_suspect"), 1)
        out = tempfile.mkdtemp()
        p = self._run("--out", out, "--rating-wins", "--split-scale")
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        s = json.load(open(os.path.join(out, "summary.json")))
        self.assertTrue(s["split_scale"])
        self.assertEqual(s["plan"]["split_scale"], {"rating_and_target_agree_at_call_scale|in_plan": 1})
        self.assertNotIn("target_far_from_entry_split_suspect", s["plan"]["holds"])
        import csv
        import gzip
        rows = list(csv.DictReader(gzip.open(os.path.join(out, "plan.csv.gz"), "rt")))
        spl = [r for r in rows if r["ticker"] == "SPL"]
        self.assertEqual([(r["split_scale"], r["new_direction"], r["new_outcome"]) for r in spl],
                         [("rating_and_target_agree_at_call_scale", "bearish", "miss")])

    def _run(self, *args):
        env = dict(os.environ, DATABASE_URL=os.environ["TEST_PG_DSN"])
        env.pop("DATABASE_PUBLIC_URL", None)
        return subprocess.run([sys.executable, os.path.join(os.path.dirname(wd.__file__), os.path.basename(wd.__file__)),
                               *args], env=env, capture_output=True, text=True, timeout=120)

    def _state(self):
        from sqlalchemy import text
        with self.engine.connect() as c:
            p = [tuple(r) for r in c.execute(text(
                "SELECT id, direction, outcome, round(actual_return::numeric, 2), round(alpha::numeric, 2) "
                "FROM predictions ORDER BY id"))]
            a = [tuple(r) for r in c.execute(text(
                "SELECT prediction_id, round(alpha_13w::numeric, 2) FROM prediction_alpha_13w ORDER BY 1"))]
        return p, a

    def test_apply_then_undo(self):
        out = tempfile.mkdtemp()
        p = self._run("--out", out)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        s = json.load(open(os.path.join(out, "summary.json")))
        pf = s["plan_file"]
        self.assertEqual(pf["by_kind"], {"direction_rating": 2, "direction_rating_only": 1})
        self.assertEqual(pf["alpha13w_updates"], 1)
        self.assertEqual(pf["alpha13w_deletes"], 0)
        before = self._state()
        # wrong sha and missing approval are refused, nothing written
        self.assertNotEqual(self._run("--apply", out, "--confirm", "0" * 64, "--approved-by", "x").returncode, 0)
        self.assertNotEqual(self._run("--apply", out, "--confirm", pf["plan_sha256"]).returncode, 0)
        self.assertEqual(self._state(), before)
        p = self._run("--apply", out, "--confirm", pf["plan_sha256"], "--approved-by", "cmsg_test")
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        rows, a13 = self._state()
        self.assertEqual([r[1] for r in rows], ["bullish", "bullish", "bearish", "bullish", "bullish", "bullish", "bearish"])
        r1 = rows[0]
        self.assertAlmostEqual(float(r1[4]), float(r1[3]) - 4.0, places=1)    # bullish alpha = return - S&P
        self.assertEqual(a13, [(1, 21.0), (4, 21.0)])                          # sign follows the new direction
        self.assertEqual(rows[6][1:3], ("bearish", "miss"))                    # held row untouched
        log = [json.loads(x) for x in open(os.path.join(out, "change-log", "wallst-direction.jsonl"))]
        heads = [x["stage"] for x in log if x.get("header")]
        self.assertEqual(heads, ["before apply", "applying", "applied"])
        self.assertTrue(all(x["approved_by"] == "cmsg_test" for x in log if not x.get("header") and x["at"]))
        # a second apply finds the rows changed and stops
        self.assertNotEqual(self._run("--apply", out, "--confirm", pf["plan_sha256"], "--approved-by", "x").returncode, 0)
        backup = [f for f in os.listdir(out) if f.startswith("backup_")]
        self.assertTrue(backup)
        bpath = os.path.join(out, sorted(backup)[0])
        p = self._run("--undo", bpath)                                         # dry run only
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        self.assertIn("3 of 3 rows", p.stderr + p.stdout)
        self.assertEqual(self._state()[0][0][1], "bullish")
        self.assertNotEqual(self._run("--undo", bpath, "--confirm-undo").returncode, 0)   # needs --approved-by
        p = self._run("--undo", bpath, "--confirm-undo", "--approved-by", "cmsg_undo")
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        self.assertEqual(self._state(), before)


if __name__ == "__main__":
    unittest.main()


class TestStatsRefreshLeftToWorker(unittest.TestCase):
    """12-25: the PC stats refresh took ~69 min and broke the worker's own
    refresh twice. Apply/undo leave it to the worker unless --refresh-stats."""

    def _run(self, run_refresh):
        import types
        calls = []
        fake = types.ModuleType("jobs.historical_evaluator")
        fake.refresh_all_forecaster_stats = lambda: calls.append(1) or {"updated": 1}
        saved = sys.modules.get("jobs.historical_evaluator")
        sys.modules["jobs.historical_evaluator"] = fake
        try:
            wd._refresh_stats(None, run_refresh=run_refresh)
        finally:
            if saved is None:
                sys.modules.pop("jobs.historical_evaluator", None)
            else:
                sys.modules["jobs.historical_evaluator"] = saved
        return calls

    def test_default_does_not_refresh(self):
        self.assertFalse(wd.REFRESH_STATS)
        self.assertEqual(self._run(False), [])

    def test_flag_refreshes(self):
        self.assertEqual(self._run(True), [1])


class TestRatingWins(unittest.TestCase):
    """His pick 12-26: rating wins, direction-only scoring when the target
    sits on the other side; >2x apart stays held for the split fix."""

    def _row(self, tg, en):
        return row(direction="bearish", target_price=tg, entry_price=en,
                   context="UBS: Bullish — Maintains Buy rating on ABX. Target: $%s" % tg)

    def test_flag_off_keeps_the_hold(self):
        wd.RATING_WINS[0] = False
        self.assertEqual(wd.plan_hold(self._row(26.0, 30.0), "bullish", "bullish"), "rating_and_target_disagree")

    def test_flag_on_plans_rows_within_2x(self):
        wd.RATING_WINS[0] = True
        try:
            self.assertIsNone(wd.plan_hold(self._row(26.0, 30.0), "bullish", "bullish"))
            self.assertEqual(wd.plan_hold(self._row(3.0, 24.0), "bullish", "bullish"),
                             "target_far_from_entry_split_suspect")
        finally:
            wd.RATING_WINS[0] = False

    def test_rescore_with_rating_is_direction_only(self):
        from services.verdict_rule import verdict
        out, _, used = verdict("bullish", 30.0, 27.0, 26.0, 365)   # Buy, target under entry, price fell
        self.assertIsNone(used)
        self.assertEqual(out, "miss")


class TestSplitScale(unittest.TestCase):
    """B1 (12-26): rows held because target and stored entry are >2x apart
    are re-tested with the call-scale entry."""

    def test_agrees_at_call_scale_is_planned(self):
        # ANET Underperform, target 52.5, stored entry 4.47 (two 4:1 splits later) -> call scale 71.52
        self.assertEqual(wd.split_scale_hold("bearish", 52.5, 71.52), (None, "rating_and_target_agree_at_call_scale"))

    def test_still_opposite_within_2x_is_direction_only(self):
        self.assertEqual(wd.split_scale_hold("bullish", 60.0, 71.52), (None, "disagree_at_call_scale_direction_only"))

    def test_still_far_is_held(self):
        self.assertEqual(wd.split_scale_hold("bullish", 8.0, 1035.0)[0], "target_far_even_at_call_scale")
        self.assertEqual(wd.split_scale_hold("bullish", 8.0, None)[0], "target_far_from_entry_split_suspect")
