"""Read-only stale-verdict read (12-27). Needs scratch PG (TEST_PG_DSN)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "stale_verdict_read_2026_12_27.py")
PG = os.environ.get("TEST_PG_DSN")
URL = "postgresql://postgres:pg@localhost/tdb_sv"


@unittest.skipUnless(PG, "TEST_PG_DSN not set")
class TestStaleRead(unittest.TestCase):
    def setUp(self):
        import psycopg2
        c = psycopg2.connect(PG)
        c.autocommit = True
        cur = c.cursor()
        cur.execute("SELECT 1 FROM pg_database WHERE datname='tdb_sv'")
        if not cur.fetchone():
            cur.execute("CREATE DATABASE tdb_sv")
        c.close()
        c = psycopg2.connect("host=localhost dbname=tdb_sv user=postgres password=pg")
        cur = c.cursor()
        cur.execute("DROP TABLE IF EXISTS predictions; DROP TABLE IF EXISTS price_bars")
        cur.execute("""CREATE TABLE predictions (id BIGINT PRIMARY KEY, ticker TEXT, direction TEXT, outcome TEXT,
            entry_price NUMERIC, target_price NUMERIC, prediction_date TIMESTAMP, evaluation_date TIMESTAMP,
            evaluated_at TIMESTAMP, window_days INT, actual_return NUMERIC, alpha NUMERIC, source_type TEXT,
            evaluation_deferred BOOLEAN, evaluation_deferred_reason TEXT, created_at TIMESTAMP DEFAULT now(),
            evaluation_summary TEXT, conviction_level TEXT, is_reported_speech BOOLEAN, is_ambiguous_symbol BOOLEAN,
            is_weak_basket_call BOOLEAN, is_holding_disclosure BOOLEAN, is_no_claim BOOLEAN,
            is_no_gradeable_claim BOOLEAN, source_timestamp_seconds INT, source_timestamp_method TEXT,
            prediction_type TEXT, prediction_category TEXT, is_duplicate_copy BOOLEAN)""")
        cur.execute("CREATE TABLE price_bars (ticker TEXT, bar_date DATE, close NUMERIC)")
        # 785514: stored return already contradicts the hit (B1 mismatch, B2 wrong sign).
        # 785496: stored return agrees with the hit, today's bars show a loss (B2 only, the v1 blind spot).
        # 633984: a 'near' whose own return reaches the target (B1 near->hit, v1 blind spot).
        # 1: a correct neutral hit at -3% (v1 false positive; must NOT count).
        # 2: no bars -> no shown return.  3: deferred.  The rest must not count as mismatches:
        # 4 insider (hidden), 5 pair call, 6 direction 'long', 7 hidden Wall St copy,
        # 8 old target rule (bullish, entry 100, target 70, -3), 9 rounding (0.0 no-target bullish hit),
        # 10 stored entry 100 vs call-date bar 108, exit 111, target 110: a right hit shown +2.78 (v2 said near).
        cur.execute("""INSERT INTO predictions (id, ticker, direction, outcome, entry_price, target_price,
            prediction_date, evaluation_date, window_days, actual_return, source_type, evaluation_summary,
            source_timestamp_method, evaluation_deferred, prediction_category, is_duplicate_copy) VALUES
            (785514, 'TSLA', 'bullish', 'hit', 268.43, NULL, '2022-07-24', '2023-12-30', 524, -7.43, 'youtube',
             'TSLA bullish: entry $245.00, exit $250.00', 'stored_text', FALSE, NULL, NULL),
            (785496, 'CPB', 'bearish', 'hit', 39.63, NULL, '2023-10-17', '2024-01-15', 90, 9.87, 'youtube', 'x',
             'stored_text', FALSE, NULL, NULL),
            (633984, 'APT', 'bearish', 'near', 40, 30, '2024-01-02', '2024-04-01', 90, 26.0, 'article', NULL,
             NULL, FALSE, NULL, NULL),
            (1, 'AAPL', 'neutral', 'hit', 100, NULL, '2024-01-02', '2024-04-01', 90, -3.0, 'article', NULL, NULL,
             FALSE, NULL, NULL),
            (2, 'MSFT', 'bullish', 'hit', 100, NULL, '2024-01-02', '2024-04-01', 90, 5.0, 'article', NULL, NULL,
             FALSE, NULL, NULL),
            (3, 'MSFT', 'bullish', 'hit', 100, NULL, '2024-01-02', '2024-04-01', 90, -9.0, 'article', NULL, NULL,
             TRUE, NULL, NULL),
            (4, 'MSFT', 'bullish', 'hit', 100, NULL, '2024-01-02', '2024-04-01', 90, -9.0, 'insider', NULL, NULL,
             FALSE, NULL, NULL),
            (5, 'MSFT', 'bullish', 'hit', 100, NULL, '2024-01-02', '2024-04-01', 90, -9.0, 'article', NULL, NULL,
             FALSE, 'pair_call', NULL),
            (6, 'MSFT', 'long', 'miss', 100, NULL, '2024-01-02', '2024-04-01', 90, 5.0, 'article', NULL, NULL,
             FALSE, NULL, NULL),
            (7, 'MSFT', 'bullish', 'hit', 100, NULL, '2024-01-02', '2024-04-01', 90, -9.0, 'article', NULL, NULL,
             FALSE, NULL, TRUE),
            (8, 'MSFT', 'bullish', 'hit', 100, 70, '2024-01-02', '2024-04-01', 90, -3.0, 'article', NULL, NULL,
             FALSE, NULL, NULL),
            (9, 'MSFT', 'bullish', 'hit', 30000, NULL, '2024-01-02', '2024-04-01', 90, 0.0, 'article', NULL, NULL,
             FALSE, NULL, NULL),
            (10, 'NVDA', 'bullish', 'hit', 100, 110, '2024-01-02', '2024-02-01', 30, 11.0, 'article', NULL, NULL,
             FALSE, NULL, NULL)""")
        cur.execute("""INSERT INTO price_bars VALUES ('TSLA', '2022-07-22', 272.24), ('TSLA', '2023-12-29', 248.48),
            ('CPB', '2023-10-17', 39.63), ('CPB', '2024-01-15', 43.55),
            ('AAPL', '2024-01-02', 100), ('AAPL', '2024-04-01', 97),
            ('NVDA', '2024-01-02', 108), ('NVDA', '2024-02-01', 111)""")
        c.commit()
        c.close()
        self.out = tempfile.mkdtemp()

    def test_read(self):
        env = dict(os.environ, DATABASE_URL=URL)
        p = subprocess.run([sys.executable, SCRIPT, "read", "--ids", "785514,785496,633984,999", "--out", self.out,
                            "--max-minutes", "1"], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        r = json.load(open(os.path.join(self.out, "result.json")))   # stdout also carries import warnings
        self.assertEqual(r["part_a_rows"], 3)
        self.assertEqual(r["missing"], [999])
        # row 3 (deferred, reason NULL) is in the nightly selection too, and its -9 contradicts the hit
        self.assertEqual(r["b1_mismatch"], {"youtube|hit->miss": 1, "article|near->hit": 1, "article|hit->miss": 1})
        self.assertEqual(r["b1_status"], {"youtube|mismatch": 1, "youtube|ok": 1, "article|mismatch": 2,
                                          "article|ok": 3, "article|old_rule": 1, "article|rounding": 1})
        self.assertEqual(r["b2_sample_size_by_source"], {"youtube": 2, "article": 7})
        self.assertEqual(r["b2_wrong_sign"], {"sample|youtube|hit_shown_loss_no_target": 2})
        self.assertFalse(r["b2_partial"], r["b2_partial_reason"])
        pa = r["part_a"]
        self.assertEqual(pa["785496"][:2], ["hit", "hit"])        # stored agrees
        self.assertLess(pa["785496"][2], -9)                        # shown return: a loss
        self.assertEqual(pa["785496"][3], "hit_shown_loss_no_target")
        self.assertEqual(pa["633984"][:2], ["near", "hit"])
        b = json.load(open(os.path.join(self.out, "part_b.json")))
        self.assertEqual(b["b2_no_shown_return"], {"sample|article": 5})
        self.assertEqual(b["scored_shown_by_source"], {"youtube": 2, "article": 7})
        self.assertEqual(b["b2_lookup_missing"], 0)
        self.assertEqual(b["selection"], "jobs.replay_check.scored_shown_where")
        a = json.load(open(os.path.join(self.out, "part_a.json")))
        tsla = [x for x in a["rows"] if x["id"] == 785514][0]
        self.assertEqual([d for d, _ in tsla["closes"]["call"]], ["2022-07-22"])
        self.assertIn("entry $245.00", tsla["evaluation_summary"])
        import psycopg2
        c = psycopg2.connect("host=localhost dbname=tdb_sv user=postgres password=pg")
        cur = c.cursor()
        cur.execute("SELECT COUNT(*) FROM predictions")
        self.assertEqual(cur.fetchone()[0], 13)         # nothing written
        c.close()
