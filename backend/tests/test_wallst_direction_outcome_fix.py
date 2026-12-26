"""Direction + result fix for calls whose direction changed alone (SAND/KLAC, 12-26). PG only."""
import csv
import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

PG = bool(os.environ.get("TEST_PG_URL") and os.environ.get("TEST_PG_DSN"))
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "wallst_direction_outcome_fix_2026_12_26.py")


@unittest.skipUnless(PG, "TEST_PG_URL/DSN not set")
class TestDirOutcomeFix(unittest.TestCase):
    def setUp(self):
        import test_wallst_direction_check as twd
        from sqlalchemy import text
        twd.TestEndToEnd.setUp(self)
        with self.engine.begin() as c:     # row 4 as SAND was: Buy rating, stored neutral/miss, stock up
            c.execute(text("UPDATE predictions SET direction='neutral', outcome='miss', actual_return=25.44, "
                           "evaluation_summary='Target $24 on RDN — entry $17.69, ended at $22.19 +25.4% ✗' "
                           "WHERE id=4"))

    def _run(self, *a):
        env = dict(os.environ, DATABASE_URL=os.environ["TEST_PG_DSN"])
        env.pop("DATABASE_PUBLIC_URL", None)
        return subprocess.run([sys.executable, SCRIPT, *a], env=env, capture_output=True, text=True, timeout=120)

    def _row(self):
        from sqlalchemy import text
        with self.engine.connect() as c:
            return tuple(c.execute(text("SELECT direction, outcome, actual_return, evaluation_summary "
                                        "FROM predictions WHERE id=4")).one())

    def test_plan_apply_undo(self):
        from services.verdict_rule import verdict
        want, _, _ = verdict("bullish", 17.69, 22.19, 24.0, 90)
        d = tempfile.mkdtemp()
        pc = os.path.join(d, "plan.csv.gz")
        with gzip.open(pc, "wt", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["id", "new_direction"])
            w.writerow([4, "bullish"])
        out = os.path.join(d, "out")
        before = self._row()
        p = self._run("plan", "--ids", "4", "--plan-csv", pc, "--out", out)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        pl = json.load(open(os.path.join(out, "plan.json")))
        self.assertEqual(pl["held"], [])
        self.assertEqual(pl["changes"][0]["after"]["outcome"], want)
        self.assertEqual(self._row(), before)                       # plan writes nothing
        import hashlib
        sha = hashlib.sha256(open(os.path.join(out, "plan.json"), "rb").read()).hexdigest()
        p = self._run("apply", "--out", out, "--confirm", "0" * 64, "--max-rows", "1", "--approved-by", "t")
        self.assertNotEqual(p.returncode, 0)
        p = self._run("apply", "--out", out, "--confirm", sha, "--max-rows", "1", "--approved-by", "t")
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        r = self._row()
        self.assertEqual((r[0], r[1]), ("bullish", want))
        self.assertEqual(r[3][-1], {"hit": "✓", "near": "~", "miss": "✗"}[want])
        bk = [f for f in os.listdir(out) if f.startswith("backup_")][0]
        p = self._run("undo", os.path.join(out, bk), "--confirm-undo", "--approved-by", "t")
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        r2 = self._row()
        self.assertEqual((r2[0], r2[1], r2[3]), (before[0], before[1], before[3]))


if __name__ == "__main__":
    unittest.main()
