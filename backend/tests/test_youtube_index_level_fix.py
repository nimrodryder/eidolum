"""Old index-level YouTube calls -> fund + converted target (12-27). Needs scratch PG for apply/undo."""
import importlib.util
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)
sys.path.insert(0, HERE)
FIX = os.path.join(BACKEND, "scripts", "youtube_index_level_fix_2026_12_27.py")
CHECK = os.path.join(BACKEND, "scripts", "youtube_quote_time_check_2026_12_27.py")
PG = os.environ.get("TEST_PG_DSN")
URL = "postgresql://postgres:pg@localhost/tdb_qt"


def _mod():
    spec = importlib.util.spec_from_file_location("ilfix", FIX)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class TestLevels(unittest.TestCase):
    def test_level_numbers(self):
        m = _mod()
        self.assertEqual(m.level_numbers("a move back to 75 to 7600 on the S&amp;P by late December", "SPY"), [7600.0])
        self.assertEqual(m.level_numbers("My 2027 prediction, $9,250 for the S&P 500", "SPY"), [9250.0])
        self.assertEqual(m.level_numbers("Russell 2000 up to 3,000 points", "IWM"), [3000.0])
        self.assertEqual(m.level_numbers("we see another 6% down in 2024 maybe back to 4,800", "SPY"), [4800.0])
        self.assertEqual(m.level_numbers("8,500, even maybe 9,000 on the S&P 500", "SPY"), [8500.0, 9000.0])


@unittest.skipUnless(PG, "TEST_PG_DSN not set")
class TestApply(unittest.TestCase):
    def setUp(self):
        from test_youtube_quote_time_check import TestReadMode
        TestReadMode.setUp(self)
        import psycopg2
        c = psycopg2.connect(self.dsn)
        cur = c.cursor()
        cur.execute("ALTER TABLE predictions ADD COLUMN prediction_date TIMESTAMP, ADD COLUMN evaluation_summary TEXT")
        cur.execute("UPDATE predictions SET prediction_date = '2026-12-22'")
        cur.execute("""INSERT INTO predictions (id, ticker, target_price, source_url, source_timestamp_seconds,
            source_verbatim_quote, source_type, outcome, prediction_date) VALUES
            (9, 'QQQ', NULL, 'https://www.youtube.com/watch?v=cdsCw-Oi8wQ', 10,
             'where would I expect the Nasdaq to go back to? above 25,000', 'youtube', 'pending', '2026-12-22'),
            (10, 'SPY', NULL, 'https://www.youtube.com/watch?v=cdsCw-Oi8wQ', 12,
             'the S&P 500 back to 4,800', 'youtube', 'miss', '2024-01-10'),
            (11, 'QQQ', NULL, 'https://www.youtube.com/watch?v=cdsCw-Oi8wQ', 14,
             'if we break that, we go all the way down to the 20,000 level here.', 'youtube', 'pending',
             '2026-12-22'),
            (12, 'SPX', 3850, 'https://www.youtube.com/watch?v=cdsCw-Oi8wQ', 16,
             'I think we will ultimately retest this trend line around 3 800 pretty close to 3 900', 'youtube',
             'delisted', '2022-12-01'),
            (14, 'SPX', 3850, 'https://www.youtube.com/watch?v=cdsCw-Oi8wQ', 20,
             'the chart is very bullish, I think we will ultimately retest this trend line around 3 800', 'youtube',
             'delisted', '2022-12-01'),
            (13, 'SPY', 3800, 'https://www.youtube.com/watch?v=cdsCw-Oi8wQ', 18,
             'if we can hit 230 EPS then I believe we are really fine', 'youtube', 'unresolved', '2022-12-01')""")
        cur.execute("UPDATE predictions SET direction = 'bullish' WHERE id IN (1, 2, 4, 14)")
        cur.execute("UPDATE predictions SET direction = 'bearish' WHERE id = 12")
        cur.execute("DROP TABLE IF EXISTS price_bars")
        cur.execute("CREATE TABLE price_bars (ticker TEXT, bar_date DATE, close NUMERIC)")
        cur.execute("INSERT INTO price_bars VALUES ('SPY', '2026-12-19', 690), ('SPY', '2022-11-30', 407)")
        c.commit()
        c.close()
        env = dict(os.environ, DATABASE_URL=URL)
        self.read = os.path.join(self.d, "read")
        p = subprocess.run([sys.executable, CHECK, "read", "--evidence-dir", os.path.join(self.d, "ev"),
                            "--out", self.read], capture_output=True, text=True, env=env, timeout=180)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])

    def test_candidates_plan_apply_undo(self):
        m = _mod()
        cache = os.path.join(self.read, "db_cache.json")
        c = m.candidates(cache, os.path.join(self.d, "cand"))
        self.assertGreaterEqual(c["counts"]["touched"], 4)          # 1, 2 (SPX), 4 (SPY level), 9, 10
        lv = os.path.join(self.d, "levels.json")
        json.dump({"1": 7600, "2": None, "4": 7600, "9": 25000, "10": 4800, "11": 20000, "12": 3850,
                   "13": "clear", "14": 3850}, open(lv, "w"))
        out = os.path.join(self.d, "fix")
        r = m.plan(cache, lv, out)
        self.assertEqual(r["changes"], 6, r)            # 9 plain Nasdaq, 10 scored, 11 no index named: left out
        self.assertEqual(sorted(x.split(":")[0] for x in r["left_out"]), ["10", "11", "9"], r["left_out"])
        self.assertTrue(any("nasdaq_100_not_named" in x for x in r["left_out"]))
        env = dict(os.environ, DATABASE_URL=URL)
        p = subprocess.run([sys.executable, FIX, "apply", "--out", out, "--confirm", r["plan_sha256"],
                            "--max-rows", "6", "--approved-by", "t"], capture_output=True, text=True, env=env,
                           timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        a = json.loads(p.stdout)
        self.assertEqual(a["written"], 5)
        self.assertEqual(len(a["skipped"]), 1, a["skipped"])               # 14: bullish, target below the close
        self.assertTrue(a["skipped"][0].startswith("14: bullish call"), a["skipped"])
        self.assertEqual(a["targets"]["13"], ["SPY", None])
        self.assertEqual(a["targets"]["12"][0], "SPY")
        self.assertTrue(300 < a["targets"]["12"][1] < 420, a["targets"]["12"])
        self.assertEqual(a["targets"]["1"], ["SPY", 758.21])
        self.assertEqual(a["targets"]["2"], ["SPY", None])
        self.assertEqual(a["targets"]["4"], ["SPY", 758.21])
        import psycopg2
        cn = psycopg2.connect(self.dsn)
        cur = cn.cursor()
        cur.execute("SELECT ticker, target_price, evaluation_summary FROM predictions WHERE id=4")
        tk, tg, summ = cur.fetchone()
        self.assertEqual((tk, float(tg)), ("SPY", 758.21))
        self.assertIn("stated 7600 on the index = SPY 758.21", summ)
        cur.execute("SELECT outcome, evaluation_deferred, evaluation_deferred_reason FROM predictions WHERE id=12")
        self.assertEqual(cur.fetchone(), ("unresolved", True, "rechecking:index_level_moved"))
        cur.execute("SELECT outcome, evaluation_deferred FROM predictions WHERE id=1")
        self.assertNotEqual(cur.fetchone()[0], "unresolved")            # not delisted: state kept
        cn.close()
        p = subprocess.run([sys.executable, FIX, "undo", a["backup"], "--confirm-undo", "--approved-by", "t"],
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(json.loads(p.stdout)["restored"], 5, p.stderr[-2000:])
        cn = psycopg2.connect(self.dsn)
        cur = cn.cursor()
        cur.execute("SELECT ticker, target_price, evaluation_summary FROM predictions WHERE id IN (1, 4) ORDER BY id")
        self.assertEqual([(r[0], r[1] is None, r[2]) for r in cur.fetchall()], [("SPX", False, None), ("SPY", True, None)])
        cur.execute("SELECT ticker, float8(target_price), outcome FROM predictions WHERE id IN (12, 13) ORDER BY id")
        self.assertEqual(cur.fetchall(), [("SPX", 3850.0, "delisted"), ("SPY", 3800.0, "unresolved")])
        cn.close()

    def test_drift_refused(self):
        m = _mod()
        cache = os.path.join(self.read, "db_cache.json")
        lv = os.path.join(self.d, "levels.json")
        json.dump({"4": 7600}, open(lv, "w"))
        out = os.path.join(self.d, "fix2")
        r = m.plan(cache, lv, out)
        import psycopg2
        cn = psycopg2.connect(self.dsn)
        cur = cn.cursor()
        cur.execute("UPDATE predictions SET target_price = 700 WHERE id = 4")
        cn.commit()
        cn.close()
        env = dict(os.environ, DATABASE_URL=URL)
        p = subprocess.run([sys.executable, FIX, "apply", "--out", out, "--confirm", r["plan_sha256"],
                            "--max-rows", "1", "--approved-by", "t"], capture_output=True, text=True, env=env,
                           timeout=60)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("nothing written", p.stderr + p.stdout)
