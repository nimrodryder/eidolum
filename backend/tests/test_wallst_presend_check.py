"""Checks before the run7 write is asked (12-26): sample, read-only drift/impact, Yahoo sample. PG only."""
import csv
import datetime as dt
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
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "wallst_presend_check_2026_12_26.py")


class TestYahooScale(unittest.TestCase):
    """No database: the Yahoo range must reach today, or splits after the call are missed."""

    def test_call_scale_and_fetch_end(self):
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
        import wallst_presend_check_2026_12_26 as ps
        # NFLX-like: 7:1 split in 2015 and 10:1 in 2025, both long after a 2012 call
        adj = {dt.date(2012, 10, 9): 0.9357}
        splits = [(dt.date(2015, 7, 15), 7.0), (dt.date(2025, 11, 17), 10.0)]
        self.assertAlmostEqual(ps.call_scale((adj, splits), dt.date(2012, 10, 9))[dt.date(2012, 10, 9)], 65.5, 1)
        d = tempfile.mkdtemp()
        run7 = os.path.join(d, "run7")
        os.makedirs(run7)
        with gzip.open(os.path.join(run7, "plan_direction.json.gz"), "wt") as fh:
            json.dump({"changes": [], "alpha13w": []}, fh)
        with gzip.open(os.path.join(run7, "plan.csv.gz"), "wt", newline="") as fh:
            fh.write("id,new_direction\n")
        out = os.path.join(d, "out")
        os.makedirs(out)
        open(os.path.join(out, "sample_ids.csv"), "w").write("id,kind,group\n")
        with open(os.path.join(out, "rows.csv"), "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["id", "ticker", "prediction_date", "evaluation_date"])
            w.writerow([1, "NFLX", "2012-10-09", "2013-10-09"])
        ends = []
        orig = ps.fetch
        ps.fetch = lambda tk, start, end, cache, stats: ends.append(end)
        try:
            ps.yahoo(type("A", (), {"run7": run7, "out": out})())
        finally:
            ps.fetch = orig
        self.assertGreaterEqual(ends[0], dt.date.today())


@unittest.skipUnless(PG, "TEST_PG_URL/DSN not set")
class TestPresend(unittest.TestCase):
    def setUp(self):
        import test_wallst_direction_check as twd
        twd.TestEndToEnd.setUp(self)

    def _run(self, *a):
        env = dict(os.environ, DATABASE_URL=os.environ["TEST_PG_DSN"])
        env.pop("DATABASE_PUBLIC_URL", None)
        return subprocess.run([sys.executable, SCRIPT, *a], env=env, capture_output=True, text=True, timeout=120)

    def test_sample_read_yahoo(self):
        from services.verdict_rule import verdict
        d0 = dt.date(2025, 1, 2)
        exit_ = 17.69 + 90 * 0.05
        planned, _, _ = verdict("bullish", 17.69, exit_, 24.0, 90)
        d = tempfile.mkdtemp()
        run7 = os.path.join(d, "run7")
        os.makedirs(run7)
        changes = [
            {"id": 1, "group": "main|x", "before": {"direction": "bearish", "outcome": "hit"},
             "after": {"direction": "bullish", "outcome": planned,
                       "evaluation_summary": f"Target $24 on RDN — entry $17.69, ended at ${exit_:.2f} +25.4%"}},
            # row 7 is bearish/miss in the database: the plan's old values are stale -> drift
            {"id": 7, "group": "main|x", "before": {"direction": "bullish", "outcome": "miss"},
             "after": {"direction": "bearish", "outcome": "hit",
                       "evaluation_summary": "Target $24 on RDN — entry $17.69, ended at $15.00 -15.2%"}},
        ]
        a13 = [{"prediction_id": 1, "op": "update", "row": {"alpha_13w": -21.0}, "after": 21.0}]
        with gzip.open(os.path.join(run7, "plan_direction.json.gz"), "wt") as fh:
            json.dump({"changes": changes, "alpha13w": a13}, fh)
        with gzip.open(os.path.join(run7, "plan.csv.gz"), "wt", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["id", "ticker", "old_direction", "new_direction", "target", "entry"])
            w.writerow([1, "RDN", "bearish", "bullish", 24, 17.69])
            w.writerow([4, "RDN", "bullish", "bullish", 24, 17.69])
            w.writerow([7, "RDN", "bullish", "bearish", 24, 17.69])
        skip = os.path.join(d, "skip.txt")
        open(skip, "w").write("")
        labels = os.path.join(d, "label_targets.csv")
        with open(labels, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["id", "reason", "expect_direction", "expect_outcome", "new_direction"])
            w.writerow([4, "no_bars", "bullish", "hit", "bullish"])
        other = os.path.join(d, "other.txt")
        open(other, "w").write("7\n99\n")
        out = os.path.join(d, "out")
        p = self._run("sample", "--run7", run7, "--skip", skip, "--labels", labels, "--n", "10",
                      "--overlap", f"price={other}", "--out", out)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        s = json.load(open(os.path.join(out, "sample.json")))
        self.assertEqual((s["flips_in_plan_after_skip"], s["sampled_flips"], s["hand_look_labels"]), (2, 2, 1))
        self.assertEqual(s["overlaps"]["price"]["in_plan_to_write"], [7])

        p = self._run("read", "--run7", run7, "--skip", skip, "--labels", labels, "--out", out)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        r = json.load(open(os.path.join(out, "read.json")))
        self.assertEqual((r["drift_rows"], r["drift_first"], r["drift_fields"]), (1, [7], {"direction": 1}))
        self.assertEqual((r["alpha13w_checked"], r["alpha13w_drift"]), (1, 0))
        self.assertEqual(r["rows_left_to_write_after_drift"], 1)
        self.assertEqual(open(os.path.join(out, "skip_plus_drift.txt")).read(), "7\n")
        imp = r["impact"]
        self.assertEqual(imp["before"]["scored"], 4)                    # visible scored rows (copies left out)
        self.assertEqual(imp["after_plan_and_labels"]["scored"], 3)     # row 4 labelled
        self.assertEqual(len(self._q_rows()), 7)                        # nothing written

        # Yahoo from a cached answer (no network): RDN closes 17.69 + 0.05/day, no splits
        ts = [int(dt.datetime.combine(d0 + dt.timedelta(days=i), dt.time(), dt.timezone.utc).timestamp())
              for i in range(200)]
        os.makedirs(os.path.join(out, "yahoo"))
        json.dump({"chart": {"result": [{"meta": {"gmtoffset": 0}, "timestamp": ts,
                                         "indicators": {"quote": [{"close": [17.69 + i * 0.05 for i in range(200)]}]}}]}},
                  open(os.path.join(out, "yahoo", "RDN.json"), "w"))
        p = self._run("yahoo", "--run7", run7, "--out", out)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        y = json.load(open(os.path.join(out, "yahoo.json")))
        self.assertEqual(y["sampled_flips"], 2)
        self.assertEqual(y["class"].get("right"), 1)        # row 1: Yahoo gives the planned result
        self.assertEqual(y["wrong"], 1)                     # row 7: planned hit, Yahoo says the stock rose
        self.assertEqual(sum(y["labels"].values()), 1)

    def _q_rows(self):
        from sqlalchemy import text
        with self.engine.connect() as c:
            return list(c.execute(text("SELECT id, direction, outcome FROM predictions")))


if __name__ == "__main__":
    unittest.main()
