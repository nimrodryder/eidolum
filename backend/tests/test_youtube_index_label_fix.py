"""Row-label fix after the index write (12-27). Plan is files only; apply/undo need scratch PG (TEST_PG_DSN)."""
import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "youtube_index_label_fix_2026_12_27.py")
PG = os.environ.get("TEST_PG_DSN")
URL = "postgresql://postgres:pg@localhost/tdb_ilf"

from services.index_level import relabel  # noqa: E402

ROWS = [  # id, ticker_before, fund, target after, level, exact_quote, context
    (785826, "SPX", "SPY", 753.23, 7550, "Gareth Soloway: Bullish on SPX. target $7600",
     'Gareth Soloway: Bullish on SPX. target $7600. "75 to 7600 on the S&P"'),
    (612842, "SPY", "SPY", None, "clear", "Chan: Bullish on SPY. target $3800",
     "Chan: Bullish on SPY. target $3800. EPS of 3800"),
    (785833, "SPY", "SPY", 753.23, 7550, "75 to 7600 on the S&P by late December",
     'Gareth Soloway: Bullish on SPY. "75 to 7600 on the S&P by late December"'),
    (606054, "SPX", "SPY", None, None, "Yo: Bearish on SPX", "Yo: Bearish on SPX. crash coming"),
    (785827, "SPX", "SPY", None, None, "Gareth Soloway: IF S&P 500 reaches the 7500 to 7600 upside target THEN Bearish SPX",
     "Gareth Soloway: IF S&P 500 reaches the 7500 to 7600 upside target THEN Bearish SPX. \"then a pullback\""),
    (611702, "SPY", "SPY", 847.9, 8500, "Tom Nash: Bullish on SPY. Speaker predicts 8,500", "Tom Nash: Bullish on SPY"),
]
SAID = {"785826": "7,500 to 7,600", "785833": "7,500 to 7,600"}


class TestRelabel(unittest.TestCase):
    def test_shapes(self):
        self.assertEqual(relabel(ROWS[0][6], ["SPX", "SPY"], "SPY", 753.23, 7550, "7,500 to 7,600"),
                         'Gareth Soloway: Bullish on SPY. target $753.23 (S&P 500 at 7,500 to 7,600). '
                         '"75 to 7600 on the S&P"')
        self.assertEqual(relabel(ROWS[5][6], ["SPY"], "SPY", 847.9, 8500),
                         "Tom Nash: Bullish on SPY. target $847.90 (S&P 500 at 8,500)")   # 2 decimals, no "said"
        self.assertEqual(relabel(ROWS[4][5], ["SPX", "SPY"], "SPY", None, None),
                         "Gareth Soloway: IF S&P 500 reaches the 7500 to 7600 upside target THEN Bearish SPY")
        self.assertIsNone(relabel("I am bearish on SPX here", ["SPX"], "SPY", None, None))
        self.assertEqual(relabel(ROWS[1][5], ["SPY"], "SPY", None, "clear"), "Chan: Bullish on SPY")
        self.assertIsNone(relabel(ROWS[2][5], ["SPY"], "SPY", 753.23, 7550))     # spoken words untouched
        self.assertEqual(relabel(ROWS[3][6], ["SPX", "SPY"], "SPY", None, None), "Yo: Bearish on SPY. crash coming")
        once = relabel(ROWS[0][6], ["SPX", "SPY"], "SPY", 753.23, 7550, "7,500 to 7,600")
        self.assertEqual(relabel(once, ["SPX", "SPY"], "SPY", 753.23, 7550, "7,500 to 7,600"), once)  # idempotent
        old = "Gareth Soloway: Bullish on SPY. target $753.23 (said: S&P 500 7,550)"     # v1 shape
        self.assertEqual(relabel(old, ["SPY"], "SPY", 753.23, 7550, "7,500 to 7,600"),
                         "Gareth Soloway: Bullish on SPY. target $753.23 (S&P 500 at 7,500 to 7,600)")
        self.assertIsNone(relabel("Z: Bullish on AAPL. target $300", ["SPX", "SPY"], "SPY", 1, 1))


def _files(d):
    cache = {"part2": [{"id": r[0], "exact_quote": r[5], "shown": r[0] != 606054} for r in ROWS]}
    with gzip.open(os.path.join(d, "cache.json.gz"), "wt") as fh:
        json.dump(cache, fh)
    json.dump(SAID, open(os.path.join(d, "said.json"), "w"))
    json.dump({"changes": [{"id": r[0], "ticker_before": r[1], "fund": r[2], "level": r[4]} for r in ROWS]},
              open(os.path.join(d, "plan.json"), "w"))
    with gzip.open(os.path.join(d, "backup.json.gz"), "wt") as fh:
        json.dump({"rows": [{"id": r[0], "after": {"ticker": r[2], "target_price": r[3]}} for r in ROWS]}, fh)


def _run(*args, env=None):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True,
                          env=env or dict(os.environ), timeout=60)


class TestPlan(unittest.TestCase):
    def test_plan(self):
        d = tempfile.mkdtemp()
        _files(d)
        out = os.path.join(d, "out")
        p = _run("plan", "--db-cache", os.path.join(d, "cache.json.gz"), "--index-plan", os.path.join(d, "plan.json"),
                 "--index-backup", os.path.join(d, "backup.json.gz"), "--said", os.path.join(d, "said.json"), "--out", out)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        r = json.load(open(os.path.join(out, "label_plan_result.json")))
        self.assertEqual(r["rows"], 6)
        self.assertEqual(r["exact_quote_relabelled"], 5)
        self.assertEqual(r["not_shown_ids"], [606054])


@unittest.skipUnless(PG, "TEST_PG_DSN not set")
class TestApply(unittest.TestCase):
    def setUp(self):
        import psycopg2
        c = psycopg2.connect(PG)
        c.autocommit = True
        cur = c.cursor()
        cur.execute("SELECT 1 FROM pg_database WHERE datname='tdb_ilf'")
        if not cur.fetchone():
            cur.execute("CREATE DATABASE tdb_ilf")
        c.close()
        self.c = psycopg2.connect("host=localhost dbname=tdb_ilf user=postgres password=pg")
        cur = self.c.cursor()
        cur.execute("DROP TABLE IF EXISTS predictions")
        cur.execute("CREATE TABLE predictions (id BIGINT PRIMARY KEY, ticker TEXT, target_price NUMERIC, "
                    "exact_quote TEXT, context TEXT)")
        for r in ROWS:
            cur.execute("INSERT INTO predictions VALUES (%s, %s, %s, %s, %s)", (r[0], r[2], r[3], r[5], r[6]))
        self.c.commit()
        self.d = tempfile.mkdtemp()
        _files(self.d)
        self.out = os.path.join(self.d, "out")
        p = _run("plan", "--db-cache", os.path.join(self.d, "cache.json.gz"), "--index-plan",
                 os.path.join(self.d, "plan.json"), "--index-backup", os.path.join(self.d, "backup.json.gz"),
                 "--said", os.path.join(self.d, "said.json"), "--out", self.out)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        self.sha = json.load(open(os.path.join(self.out, "label_plan_result.json")))["plan_sha256"]
        self.env = dict(os.environ, DATABASE_URL=URL)

    def tearDown(self):
        self.c.rollback()
        self.c.close()

    def _rows(self):
        cur = self.c.cursor()
        cur.execute("SELECT id, exact_quote, context FROM predictions ORDER BY id")
        r = {x[0]: x[1:] for x in cur.fetchall()}
        self.c.rollback()
        return r

    def test_apply_and_undo(self):
        p = _run("apply", "--out", self.out, "--confirm", self.sha, "--max-rows", "6", "--approved-by", "t",
                 env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        res = json.loads(p.stdout)
        self.assertEqual(res["written"], 6)
        self.assertEqual(res["context_not_a_label"], [])
        rows = self._rows()
        self.assertEqual(rows[785826][0], "Gareth Soloway: Bullish on SPY. target $753.23 (S&P 500 at 7,500 to 7,600)")
        self.assertEqual(rows[612842], ("Chan: Bullish on SPY", "Chan: Bullish on SPY. EPS of 3800"))
        self.assertEqual(rows[785833][0], "75 to 7600 on the S&P by late December")     # spoken, kept
        self.assertTrue(rows[785833][1].startswith("Gareth Soloway: Bullish on SPY. target $753.23 (S&P 500 at 7,500 to"))
        self.assertTrue(rows[785827][1].endswith('THEN Bearish SPY. "then a pullback"'))
        self.assertEqual(rows[606054][1], "Yo: Bearish on SPY. crash coming")
        u = _run("undo", res["backup"], "--confirm-undo", "--approved-by", "t2", env=self.env)
        self.assertEqual(u.returncode, 0, u.stderr[-2000:])
        self.assertEqual(json.loads(u.stdout)["restored"], 6)
        self.assertEqual(self._rows()[785826][1], ROWS[0][6])

    def test_drift_refuses(self):
        cur = self.c.cursor()
        cur.execute("UPDATE predictions SET target_price = 700 WHERE id = 785826")
        self.c.commit()
        p = _run("apply", "--out", self.out, "--confirm", self.sha, "--max-rows", "6", "--approved-by", "t",
                 env=self.env)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("785826", p.stderr)
        self.assertEqual(self._rows()[612842][0], ROWS[1][5])                             # nothing written
