"""17-row quote/second fix (2026-12-27): plan checks, drift refusal, apply, undo. Needs scratch PG."""
import gzip
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)
sys.path.insert(0, HERE)
FIX = os.path.join(BACKEND, "scripts", "youtube_quote_time_fix_2026_12_27.py")
CHECK = os.path.join(BACKEND, "scripts", "youtube_quote_time_check_2026_12_27.py")
PG = os.environ.get("TEST_PG_DSN")
URL = "postgresql://postgres:pg@localhost/tdb_qt"


def _mod():
    spec = importlib.util.spec_from_file_location("qfix", FIX)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@unittest.skipUnless(PG, "TEST_PG_DSN not set")
class TestFix(unittest.TestCase):
    def setUp(self):
        from test_youtube_quote_time_check import TestReadMode
        TestReadMode.setUp(self)          # table + evidence, rows 1-6
        import psycopg2
        c = psycopg2.connect(self.dsn)
        cur = c.cursor()
        url = "https://www.youtube.com/watch?v=cdsCw-Oi8wQ"
        cur.execute("""INSERT INTO predictions (id, ticker, target_price, source_url, source_timestamp_seconds,
            source_timestamp_method, source_timestamp_confidence, source_verbatim_quote, source_type, outcome,
            evaluation_deferred) VALUES
            (7, 'SPX', NULL, %s, 252, 'word_level', 1.0,
             'I really do believe stocks have more room higher once that is over', 'youtube', 'pending', FALSE),
            (8, 'SPX', NULL, %s, 252, 'word_level', 1.0, 'now let us look at the weekly chart of the index',
             'youtube', 'pending', FALSE)""", (url, url))
        c.commit()
        c.close()
        env = dict(os.environ, DATABASE_URL=URL)
        self.out = os.path.join(self.d, "read")
        p = subprocess.run([sys.executable, CHECK, "read", "--evidence-dir", os.path.join(self.d, "ev"),
                            "--out", self.out], capture_output=True, text=True, env=env, timeout=180)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])

    def _plan(self, decisions):
        m = _mod()
        return m.plan(os.path.join(self.out, "db_cache.json"), os.path.join(self.d, "ev"),
                      os.path.join(self.d, "fix"), decisions)

    def _row(self, rid):
        import psycopg2
        c = psycopg2.connect(self.dsn)
        cur = c.cursor()
        cur.execute("SELECT source_verbatim_quote, source_timestamp_seconds, outcome, evaluation_deferred, "
                    "evaluation_deferred_reason FROM predictions WHERE id=%s", (rid,))
        r = cur.fetchone()
        c.close()
        return r

    def test_plan_apply_undo(self):
        good = "eventually the index should make that next move up toward 75 to 7600"
        res = self._plan({2: ("restore", good), 7: ("retime", 176), 6: ("recheck", None),
                          8: ("restore", "a sentence nobody ever said on this show"),
                          1: ("retime", 30)})
        self.assertEqual(res["changes"], 3, res)
        self.assertEqual(res["by_kind"], {"restore": 1, "retime": 1, "recheck": 1})
        self.assertEqual(len(res["problems"]), 2)                    # 8 not in captions, 1 placed far from 30
        env = dict(os.environ, DATABASE_URL=URL)
        fix = os.path.join(self.d, "fix")
        p = subprocess.run([sys.executable, FIX, "apply", "--out", fix, "--confirm", "0" * 64, "--max-rows", "3",
                            "--approved-by", "t"], capture_output=True, text=True, env=env, timeout=60)
        self.assertNotEqual(p.returncode, 0)                          # wrong sha refused
        p = subprocess.run([sys.executable, FIX, "apply", "--out", fix, "--confirm", res["plan_sha256"],
                            "--max-rows", "2", "--approved-by", "t"], capture_output=True, text=True, env=env,
                           timeout=60)
        self.assertNotEqual(p.returncode, 0)                          # over max rows refused
        import psycopg2
        c = psycopg2.connect(self.dsn)
        cur = c.cursor()
        cur.execute("UPDATE predictions SET outcome='hit' WHERE id=7")
        c.commit()
        p = subprocess.run([sys.executable, FIX, "apply", "--out", fix, "--confirm", res["plan_sha256"],
                            "--max-rows", "3", "--approved-by", "t"], capture_output=True, text=True, env=env,
                           timeout=60)
        self.assertNotEqual(p.returncode, 0)                          # drift refused, nothing written
        self.assertIn("nothing written", p.stderr + p.stdout)
        self.assertEqual(self._row(2)[0], "I really do believe stocks have more room higher once that is over")
        cur.execute("UPDATE predictions SET outcome='pending' WHERE id=7")
        c.commit()
        c.close()
        p = subprocess.run([sys.executable, FIX, "apply", "--out", fix, "--confirm", res["plan_sha256"],
                            "--max-rows", "3", "--approved-by", "t"], capture_output=True, text=True, env=env,
                           timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        a = json.loads(p.stdout)
        self.assertEqual(a["written"], 3)
        self.assertEqual(self._row(2)[:2], (good, 252))
        self.assertEqual(self._row(7)[1], 176)
        self.assertEqual(self._row(6)[2:], ("unresolved", True, "rechecking:quote_time"))
        p = subprocess.run([sys.executable, FIX, "undo", a["backup"], "--confirm-undo", "--approved-by", "t"],
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        self.assertEqual(json.loads(p.stdout)["restored"], 3)
        self.assertEqual(self._row(2)[:2], ("I really do believe stocks have more room higher once that is over", 252))
        self.assertEqual(self._row(6)[2:4], ("pending", None))

    def test_recheck_never_overwrites_a_deferred_reason(self):
        import psycopg2
        c = psycopg2.connect(self.dsn)
        cur = c.cursor()
        cur.execute("UPDATE predictions SET evaluation_deferred=TRUE, evaluation_deferred_reason='no_date' WHERE id=6")
        c.commit()
        c.close()
        env = dict(os.environ, DATABASE_URL=URL)
        p = subprocess.run([sys.executable, CHECK, "read", "--evidence-dir", os.path.join(self.d, "ev"),
                            "--out", self.out], capture_output=True, text=True, env=env, timeout=180)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        res = self._plan({6: ("recheck", None)})
        self.assertEqual(res["changes"], 0)
        self.assertEqual(len(res["skipped"]), 1)
        self.assertIn("no_date", res["skipped"][0])


class TestDecisionsList(unittest.TestCase):
    def test_17_ids_and_kinds(self):
        m = _mod()
        self.assertEqual(len(m.DECISIONS), 17)
        kinds = [k for k, _ in m.DECISIONS.values()]
        self.assertEqual((kinds.count("restore"), kinds.count("retime"), kinds.count("recheck")), (9, 7, 1))

    def test_norm_unescapes_captions(self):
        m = _mod()
        self.assertEqual(m._norm("on the S&amp;P, we"), m._norm("on the S&P, we"))
