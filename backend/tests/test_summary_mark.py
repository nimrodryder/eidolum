"""Summary sentence mark vs result (12-26).

Plan c2c7f949 changed 660 Wall St results and left the old sentences, so
578 rows showed "✓" beside a miss. Pinned here:
  * services/summary_mark reads the mark the evaluator writes;
  * the shared writer (wallst_fix_2026_12_25._write) refuses a plan that
    changes a result and leaves a contradicting sentence;
  * the direction script now writes the rebuilt sentence with the result;
  * the summary fix script rewrites only sentences, holds rows that moved,
    and its undo puts the old sentences back;
  * the nightly check counts shown calls whose mark contradicts the result,
    with the same rule in SQL as in Python.
PG parts run when TEST_PG_URL / TEST_PG_DSN are set.
"""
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

from jobs.historical_evaluator import _build_summary  # noqa: E402
from services.summary_mark import mark_conflicts, summary_mark  # noqa: E402


class TestMark(unittest.TestCase):
    def test_marks_the_evaluator_writes(self):
        for out, mark in (("hit", "✓"), ("near", "~"), ("miss", "✗")):
            s = _build_summary("RDN", "bullish", out, 17.69, 22.1, 24.0, 25.0)
            self.assertEqual(summary_mark(s), mark)
            self.assertFalse(mark_conflicts(s, out))
            s = _build_summary("RDN", "bearish", out, 17.69, 22.1, None, -25.0)
            self.assertEqual(summary_mark(s), mark)

    def test_conflicts(self):
        s = _build_summary("RDN", "bullish", "hit", 17.69, 22.1, 24.0, 25.0)
        self.assertTrue(mark_conflicts(s, "miss"))
        self.assertTrue(mark_conflicts(s, "near"))
        self.assertTrue(mark_conflicts(s, "incorrect"))
        self.assertFalse(mark_conflicts(s, "correct"))
        self.assertFalse(mark_conflicts(s, "pending"))          # not scored: nothing to contradict
        self.assertFalse(mark_conflicts("Judge: kept, dated", "miss"))   # sentence without a mark
        self.assertFalse(mark_conflicts(None, "miss"))
        self.assertTrue(mark_conflicts("... ✗  \n", "hit"))


PG = bool(os.environ.get("TEST_PG_URL") and os.environ.get("TEST_PG_DSN"))


@unittest.skipUnless(PG, "TEST_PG_URL/DSN not set")
class TestPg(unittest.TestCase):
    def setUp(self):
        import test_wallst_direction_check as twd
        twd.TestEndToEnd.setUp(self)          # same scratch tables and rows
        self._env = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = os.environ["TEST_PG_DSN"]
        os.environ.pop("DATABASE_PUBLIC_URL", None)

    def tearDown(self):
        if self._env is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = self._env

    def _q(self, sql, **kw):
        from sqlalchemy import text
        with self.engine.begin() as c:
            r = c.execute(text(sql), kw)
            return [tuple(x) for x in r] if r.returns_rows else []

    def test_writer_refuses_a_result_without_its_sentence(self):
        import wallst_fix_2026_12_25 as wf
        self._q("UPDATE predictions SET evaluation_summary = 'Target $24 on RDN — entry $17.69, ended at $22.10 +25.0% ✓' "
                "WHERE id = 1")
        conn = wf.connect(readonly=False)
        with self.assertRaises(SystemExit) as e:
            wf._write(conn, [{"id": 1, "before": {"outcome": "hit"}, "after": {"outcome": "miss"}}], "after")
        self.assertIn("summary sentence", str(e.exception))
        conn.close()
        self.assertEqual(self._q("SELECT outcome FROM predictions WHERE id = 1"), [("hit",)])
        # with the sentence in the plan it goes through
        conn = wf.connect(readonly=False)
        new = "Target $24 on RDN — entry $17.69, ended at $15.00 -15.0% ✗"
        old = self._q("SELECT evaluation_summary FROM predictions WHERE id = 1")[0][0]
        wf._write(conn, [{"id": 1, "before": {"outcome": "hit", "evaluation_summary": old},
                          "after": {"outcome": "miss", "evaluation_summary": new}}], "after")
        conn.commit()
        conn.close()
        self.assertEqual(self._q("SELECT outcome, evaluation_summary FROM predictions WHERE id = 1"), [("miss", new)])

    def test_direction_plan_writes_the_sentence_with_the_result(self):
        import test_wallst_direction_check as twd
        from services.summary_mark import mark_conflicts as mc
        run = twd.TestEndToEnd._run
        out = tempfile.mkdtemp()
        p = run(self, "--out", out)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        s = json.load(open(os.path.join(out, "summary.json")))
        p = run(self, "--apply", out, "--confirm", s["plan_file"]["plan_sha256"], "--approved-by", "cmsg_test")
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        plan = json.load(gzip.open(os.path.join(out, "plan_direction.json.gz"), "rt"))
        ids = [c["id"] for c in plan["changes"] if c["kind"] == "direction_rating"]
        self.assertTrue(ids)
        for pid, out_, summ in self._q("SELECT id, outcome, evaluation_summary FROM predictions WHERE id = ANY(:i)",
                                       i=ids):
            self.assertTrue(summ.startswith("Target $24 on RDN — entry $"), summ)
            self.assertFalse(mc(summ, out_), (pid, out_, summ))

    def test_summary_fix_plan_write_undo(self):
        import test_wallst_direction_check as twd
        import wallst_summary_fix_2026_12_26 as sf
        run = twd.TestEndToEnd._run
        out = tempfile.mkdtemp()
        p = run(self, "--out", out)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        s = json.load(open(os.path.join(out, "summary.json")))
        p = run(self, "--apply", out, "--confirm", s["plan_file"]["plan_sha256"], "--approved-by", "cmsg_test")
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        plan = json.load(gzip.open(os.path.join(out, "plan_direction.json.gz"), "rt"))
        ids = sorted(c["id"] for c in plan["changes"] if c["kind"] == "direction_rating")
        # state as on 12-26: results written, old sentences left (one says ✓ beside a miss)
        stale = {}
        for pid, out_ in self._q("SELECT id, outcome FROM predictions WHERE id = ANY(:i)", i=ids):
            mark = "✓" if out_ == "miss" else "✗" if out_ == "hit" else "✓"
            stale[pid] = f"Target $24 on RDN — entry $26.00, ended at $19.50 -25.0% {mark}"
            self._q("UPDATE predictions SET evaluation_summary = :s WHERE id = :i", s=stale[pid], i=pid)
        # a row changed since the write is held, not rewritten
        moved = ids[-1]
        self._q("UPDATE predictions SET actual_return = actual_return + 3 WHERE id = :i", i=moved)
        sf.PLAN_PREFIX = ""
        fix = tempfile.mkdtemp()
        summ = sf.plan(out, fix)
        self.assertEqual(summ["read_only_session"], "on")
        self.assertEqual(summ["scored_rows_of_plan"], len(ids))
        self.assertEqual(summ["held"], {"changed_since_write": 1})
        self.assertEqual(summ["to_write"], len(ids) - 1)
        before = self._q("SELECT id, direction, outcome, actual_return FROM predictions ORDER BY id")
        # more rows than approved: nothing written
        with self.assertRaises(SystemExit):
            sf.apply(fix, summ["plan_sha256"], "cmsg_test", max_rows=0)
        with self.assertRaises(SystemExit):
            sf.apply(fix, "0" * 64, "cmsg_test")
        self.assertEqual({p: s for p, s in self._q("SELECT id, evaluation_summary FROM predictions WHERE id = ANY(:i)",
                                                   i=ids)}, stale)
        n = sf.apply(fix, summ["plan_sha256"], "cmsg_test", max_rows=len(ids))
        self.assertEqual(n, len(ids) - 1)
        self.assertEqual(self._q("SELECT id, direction, outcome, actual_return FROM predictions ORDER BY id"), before)
        now = {p: (o, s) for p, o, s in self._q(
            "SELECT id, outcome, evaluation_summary FROM predictions WHERE id = ANY(:i)", i=ids)}
        for pid in ids:
            if pid == moved:
                self.assertEqual(now[pid][1], stale[pid])
            else:
                self.assertNotEqual(now[pid][1], stale[pid])
                self.assertFalse(mark_conflicts(now[pid][1], now[pid][0]))
        log = [json.loads(x) for x in open(os.path.join(fix, "change-log", "wallst-summary.jsonl"))]
        self.assertEqual(sum(1 for x in log if not x.get("header")), len(ids) - 1)
        self.assertTrue(all(x["field"] == "evaluation_summary" for x in log if not x.get("header")))
        bk = [f for f in os.listdir(fix) if f.startswith("backup_")][0]
        self.assertEqual(sf.undo(os.path.join(fix, bk), False, None), len(ids) - 1)
        sf.undo(os.path.join(fix, bk), True, "cmsg_undo")
        self.assertEqual({p: s for p, s in self._q("SELECT id, evaluation_summary FROM predictions WHERE id = ANY(:i)",
                                                   i=ids)}, stale)

    def test_nightly_count_matches_python_rule(self):
        from services.summary_mark import conflict_sql
        rows = [("hit", "x ✓"), ("miss", "x ✓"), ("near", "x ✓ "), ("near", "x ~"), ("hit", "x ~"),
                ("miss", "x ✗"), ("hit", "x ✗"), ("correct", "x ✓"), ("incorrect", "x ✓"),
                ("pending", "x ✓"), ("miss", "no mark"), ("miss", None)]
        self._q("DELETE FROM predictions")
        for i, (o, s) in enumerate(rows, start=100):
            self._q("INSERT INTO predictions (id, forecaster_id, ticker, outcome, evaluation_summary) "
                    "VALUES (:i, 1, 'RDN', :o, :s)", i=i, o=o, s=s)
        got = {r[0] for r in self._q(f"SELECT id FROM predictions p WHERE {conflict_sql('p')}")}
        want = {i for i, (o, s) in enumerate(rows, start=100) if mark_conflicts(s, o)}
        self.assertEqual(got, want)
        self.assertEqual(len(want), 5)   # miss✓ near✓ hit~ hit✗ incorrect✓


if __name__ == "__main__":
    unittest.main()
