"""--all-groups dry run and --groups apply (12-26, Nimrod: keep fixing until right).

PG only (TEST_PG_URL / TEST_PG_DSN), on the same scratch rows as
test_wallst_direction_check plus one agreeing row whose target sits on the
other side of the entry.
"""
import datetime as dt
import gzip
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
sys.path.insert(0, HERE)

PG = bool(os.environ.get("TEST_PG_URL") and os.environ.get("TEST_PG_DSN"))


@unittest.skipUnless(PG, "TEST_PG_URL/DSN not set")
class TestAllGroups(unittest.TestCase):
    def setUp(self):
        import test_wallst_direction_check as twd
        from sqlalchemy import text
        twd.TestEndToEnd.setUp(self)
        self._run = lambda *a: twd.TestEndToEnd._run(self, *a)
        d0 = dt.date(2025, 1, 2)
        with self.engine.begin() as c:
            for i in range(200):       # 20.00 falling to 19.50 at day 90, then flat
                c.execute(text("INSERT INTO price_bars VALUES ('AGR', :d, :c)"),
                          {"d": d0 + dt.timedelta(days=i), "c": round(20.0 - min(i, 90) * 0.5 / 90, 4)})
            c.execute(text(
                "INSERT INTO predictions (id, forecaster_id, ticker, verified_by, source_type, context, target_price, "
                "entry_price, window_days, prediction_date, evaluation_date, created_at, evaluation_summary, "
                "actual_return, alpha, sp500_return, direction, outcome) VALUES (50, 1, 'AGR', 'massive_benzinga', "
                "'article', 'Firm: Bullish — Maintains Outperform rating on AGR. Target: $19.00', 19, 20, 90, "
                ":d0, :d1, :cr, 'Target $19 on AGR — entry $20.00, ended at $19.50 -2.5% ✓', -2.5, -6.5, 4.0, "
                "'bullish', 'hit')"), {"d0": d0, "d1": d0 + dt.timedelta(days=90), "cr": dt.datetime(2026, 6, 1)})

    def _q(self, sql):
        from sqlalchemy import text
        with self.engine.connect() as c:
            return [tuple(r) for r in c.execute(text(sql))]

    def test_groups_planned_and_selected(self):
        out = tempfile.mkdtemp()
        p = self._run("--out", out, "--rating-wins", "--split-scale", "--all-groups")
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])
        s = json.load(open(os.path.join(out, "summary.json")))
        g = s["groups"]
        self.assertIn("agree_wrong_side_target", g)
        self.assertEqual(g["agree_wrong_side_target"]["planned"], 1)
        self.assertEqual(list(g["agree_wrong_side_target"]["outcome_changes"])[0].split("->")[0], "hit")
        # row 7 (bearish miss whose stored verdict does not rebuild) gets a diagnosis group
        self.assertTrue(any(k.startswith("main|stored_differs:") for k in g), g)
        self.assertTrue(os.path.exists(os.path.join(out, "sample_by_group.csv")))
        plan = json.load(gzip.open(os.path.join(out, "plan_direction.json.gz"), "rt"))
        self.assertTrue(all("group" in c for c in plan["changes"]))
        agr = [c for c in plan["changes"] if c["id"] == 50][0]
        self.assertEqual(agr["kind"], "agree_rescore")
        self.assertEqual(agr["after"]["direction"], "bullish")
        self.assertFalse(agr["after"]["evaluation_summary"].endswith("✓"))
        self.assertNotIn(50, [x["prediction_id"] for x in plan["alpha13w"]])     # direction unchanged
        before = self._q("SELECT id, direction, outcome, evaluation_summary FROM predictions ORDER BY id")
        sha = s["plan_file"]["plan_sha256"]
        # more rows than approved for the named group: nothing written
        p = self._run("--apply", out, "--confirm", sha, "--approved-by", "t", "--groups", "agree_wrong_side_target",
                      "--max-rows", "0")
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self._q("SELECT id, direction, outcome, evaluation_summary FROM predictions ORDER BY id"),
                         before)
        # a skip list that names the only selected row: refused with nothing written, no backup
        skip = os.path.join(out, "skip.txt")
        open(skip, "w").write("50\n")
        p = self._run("--apply", out, "--confirm", sha, "--approved-by", "t", "--groups", "agree_wrong_side_target",
                      "--skip-ids", skip, "--max-rows", "1")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("0 rows selected", p.stderr + p.stdout)
        self.assertEqual(self._q("SELECT id, direction, outcome, evaluation_summary FROM predictions ORDER BY id"),
                         before)
        self.assertFalse([f for f in os.listdir(out) if f.startswith("backup_")])
        p = self._run("--apply", out, "--confirm", sha, "--approved-by", "t", "--groups", "agree_wrong_side_target",
                      "--max-rows", "1")
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])
        now = self._q("SELECT id, direction, outcome, evaluation_summary FROM predictions ORDER BY id")
        changed = [a[0] for a, b in zip(before, now) if a != b]
        self.assertEqual(changed, [50])
        bk = sorted(f for f in os.listdir(out) if f.startswith("backup_"))[0]
        p = self._run("--undo", os.path.join(out, bk), "--confirm-undo", "--approved-by", "u")
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])
        self.assertEqual(self._q("SELECT id, direction, outcome, evaluation_summary FROM predictions ORDER BY id"),
                         before)


if __name__ == "__main__":
    unittest.main()
