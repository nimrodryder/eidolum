""""Being re-checked" label for Wall St calls we cannot rebuild (12-26). PG only."""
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
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
sys.path.insert(0, HERE)

PG = bool(os.environ.get("TEST_PG_URL") and os.environ.get("TEST_PG_DSN"))
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "wallst_recheck_label_2026_12_26.py")
KEYS = ["id", "forecaster_id", "ticker", "old_direction", "new_direction", "old_outcome", "new_outcome", "hold"]


def _csv(path, rows):
    with gzip.open(path, "wt", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=KEYS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


@unittest.skipUnless(PG, "TEST_PG_URL/DSN not set")
class TestRecheckLabel(unittest.TestCase):
    def setUp(self):
        import test_wallst_direction_check as twd
        from sqlalchemy import text
        twd.TestEndToEnd.setUp(self)
        with self.engine.begin() as c:
            c.execute(text("ALTER TABLE predictions ADD COLUMN evaluation_deferred boolean, "
                           "ADD COLUMN evaluation_deferred_reason text"))

    def _run(self, *a):
        env = dict(os.environ, DATABASE_URL=os.environ["TEST_PG_DSN"])
        env.pop("DATABASE_PUBLIC_URL", None)
        return subprocess.run([sys.executable, SCRIPT, *a], env=env, capture_output=True, text=True, timeout=120)

    def _q(self, sql):
        from sqlalchemy import text
        with self.engine.connect() as c:
            return [tuple(r) for r in c.execute(text(sql))]

    def test_plan_check_apply_undo(self):
        d = tempfile.mkdtemp()
        run7 = os.path.join(d, "run7")
        os.makedirs(run7)
        _csv(os.path.join(run7, "plan.csv.gz"), [
            {"id": 1, "old_direction": "bearish", "new_direction": "bullish", "old_outcome": "hit",
             "hold": "cannot_rebuild:no_bars"},
            {"id": 4, "old_direction": "bullish", "new_direction": "bullish", "old_outcome": "hit", "hold": ""}])
        run6 = os.path.join(d, "run6.csv.gz")       # row 7 was written by an earlier plan: now bearish/miss
        _csv(run6, [{"id": 7, "old_direction": "bullish", "new_direction": "bearish", "old_outcome": "hit",
                     "new_outcome": "miss"}])
        skip = os.path.join(d, "skip.txt")
        open(skip, "w").write("7\n")
        out = os.path.join(d, "label")
        p = self._run("plan", "--run7", run7, "--extra", f"{skip}:{run6}:new", "--out", out)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        s = json.load(open(os.path.join(out, "plan_summary.json")))
        self.assertEqual((s["targets"], s["direction_changes"], s["counted_now"]), (2, 1, 2))
        before = self._q("SELECT id, direction, outcome, evaluation_deferred, evaluation_deferred_reason, "
                         "evaluation_summary FROM predictions ORDER BY id")
        p = self._run("check", "--out", out)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        c = json.load(open(os.path.join(out, "check.json")))
        self.assertEqual((c["would_label"], c["alpha13w_rows_to_remove"], c["held"]), (2, 1, {}))
        sha = s["targets_sha256"]
        p = self._run("apply", "--out", out, "--confirm", sha, "--max-rows", "1", "--approved-by", "t")
        self.assertNotEqual(p.returncode, 0)                          # more rows than approved
        self.assertFalse([f for f in os.listdir(out) if f.startswith("backup_")])
        p = self._run("apply", "--out", out, "--confirm", "0" * 64, "--max-rows", "2", "--approved-by", "t")
        self.assertNotEqual(p.returncode, 0)                          # wrong sha
        p = self._run("apply", "--out", out, "--confirm", sha, "--max-rows", "2", "--approved-by", "t")
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        got = self._q("SELECT id, direction, outcome, evaluation_deferred, evaluation_deferred_reason "
                      "FROM predictions WHERE id IN (1, 7) ORDER BY id")
        self.assertEqual(got, [(1, "bullish", "unresolved", True, "rechecking:wallst_no_bars"),
                               (7, "bearish", "unresolved", True, "rechecking:wallst_price_scale")])
        self.assertEqual(self._q("SELECT prediction_id FROM prediction_alpha_13w ORDER BY 1"), [(4,)])
        summ = self._q("SELECT evaluation_summary FROM predictions WHERE id = 1")[0][0]
        self.assertTrue(summ.startswith("Being re-checked") and summ[-1] not in "✓~✗")
        bk = [f for f in os.listdir(out) if f.startswith("backup_")][0]
        p = self._run("undo", os.path.join(out, bk), "--confirm-undo", "--approved-by", "u")
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        self.assertEqual(self._q("SELECT id, direction, outcome, evaluation_deferred, evaluation_deferred_reason, "
                                 "evaluation_summary FROM predictions ORDER BY id"), before)
        self.assertEqual(self._q("SELECT prediction_id FROM prediction_alpha_13w ORDER BY 1"), [(1,), (4,)])


if __name__ == "__main__":
    unittest.main()
