"""night_check_read_2026_12_27: read-only, scored_early for the 27 Dec 02:40 window
with every row, check 5 under the live label rule and the new one, refuses a used OUT."""
import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "scripts", "night_check_read_2026_12_27.py")
DSN = os.environ.get("TEST_PG_DSN")
URL = "postgresql://postgres:pg@localhost/tdb_nc"


@unittest.skipUnless(DSN, "needs TEST_PG_DSN")
class TestNightCheckRead(unittest.TestCase):
    def setUp(self):
        import psycopg2
        c = psycopg2.connect(DSN)
        c.autocommit = True
        cur = c.cursor()
        cur.execute("SELECT 1 FROM pg_database WHERE datname='tdb_nc'")
        if not cur.fetchone():
            cur.execute("CREATE DATABASE tdb_nc")
        c.close()
        c = psycopg2.connect("host=localhost dbname=tdb_nc user=postgres password=pg")
        cur = c.cursor()
        cur.execute("DROP TABLE IF EXISTS predictions; DROP TABLE IF EXISTS config; DROP TABLE IF EXISTS ticker_sectors")
        cur.execute("""CREATE TABLE predictions (id BIGINT PRIMARY KEY, ticker TEXT, direction TEXT, outcome TEXT,
            entry_price NUMERIC, target_price NUMERIC, evaluation_date TIMESTAMP, evaluated_at TIMESTAMP,
            source_type TEXT, verified_by TEXT, source_verbatim_quote TEXT, exact_quote TEXT, context TEXT,
            source_url TEXT, source_platform_id TEXT, source_timestamp_seconds INT, source_timestamp_method TEXT,
            tweet_id TEXT, sector TEXT, conviction_level TEXT, is_reported_speech BOOLEAN,
            is_ambiguous_symbol BOOLEAN, is_weak_basket_call BOOLEAN, is_holding_disclosure BOOLEAN,
            is_no_claim BOOLEAN, is_no_gradeable_claim BOOLEAN, prediction_category TEXT,
            is_duplicate_copy BOOLEAN, prediction_date TIMESTAMP)""")
        cur.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value TEXT)")
        cur.execute("CREATE TABLE ticker_sectors (ticker TEXT, company_name TEXT)")
        cur.execute("""INSERT INTO config VALUES ('price_bars_check_last', '{"ok": true, "checks": {"scored_early": {"count": 0}}}'),
            ('replay_check_baseline', '{"text_direction": 5}')""")
        # 1: exit 2026-12-24, scored 12-25 03:00, before that close was in (early, in the 02:40 window)
        # 2: exit 2026-12-22, scored 12-26 05:00: after the close was in, not early.
        # 3: stored bearish, context opens with a Bullish label -> new rule only.
        # 4: label with a target, stored bearish -> new rule reads it, live rule does not.
        cur.execute("""INSERT INTO predictions (id, ticker, direction, outcome, evaluation_date, evaluated_at, source_type,
            source_timestamp_method, exact_quote, context, source_verbatim_quote) VALUES
            (1, 'AAA', 'bullish', 'hit', '2026-12-24', '2026-12-25 03:00', 'article', NULL, NULL, NULL, NULL),
            (2, 'BBB', 'bullish', 'miss', '2026-12-22', '2026-12-26 05:00', 'article', NULL, NULL, NULL, NULL),
            (3, 'SPY', 'bearish', 'pending', NULL, NULL, 'youtube', 'stored_text', 'we retest the lows',
             'Some Channel: Bullish on SPY. we retest the lows', 'we retest the lows'),
            (4, 'SPY', 'bearish', 'pending', NULL, NULL, 'youtube', 'stored_text',
             'Some Channel: Bullish on SPY. target $700.00 (S&P 500 at 7,000)', NULL, NULL)""")
        c.commit()
        c.close()
        self.out = tempfile.mkdtemp()

    def test_read(self):
        env = dict(os.environ, DATABASE_URL=URL)
        p = subprocess.run([sys.executable, SCRIPT, "read", "--out", self.out, "--max-minutes", "2"],
                           capture_output=True, text=True, env=env, timeout=120)
        r = json.load(open(os.path.join(self.out, "result.json")))
        self.assertEqual(p.returncode, 0, (r, p.stderr[-1500:]))
        cfg = json.load(open(os.path.join(self.out, "night_config.json")))
        self.assertEqual(cfg["replay_check_baseline"], {"text_direction": 5})
        self.assertIsNone(cfg["replay_check_last"])
        se = r["scored_early"]["27dec_0240"]
        self.assertEqual((se["checked"], se["scored_early"]), (2, 1))
        rows = list(csv.DictReader(open(os.path.join(self.out, "scored_early.csv"))))
        self.assertEqual([(x["window"], x["id"]) for x in rows], [("27dec_0240", "1")])
        live = {x["id"]: x["reasons"] for x in csv.DictReader(open(os.path.join(self.out, "check5_live_rule.csv")))}
        new = {x["id"]: x["reasons"] for x in csv.DictReader(open(os.path.join(self.out, "check5_new_rule.csv")))}
        self.assertNotIn("direction_vs_label", live.get("3", ""))
        self.assertNotIn("direction_vs_label", live.get("4", ""))
        self.assertIn("direction_vs_label", new["3"])
        self.assertIn("direction_vs_label", new["4"])
        self.assertEqual(r["check5"]["new_rule"]["by_reason"].get("direction_vs_label"), 2)
        # the module is restored after the live-rule pass
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
        p2 = subprocess.run([sys.executable, SCRIPT, "read", "--out", self.out], capture_output=True, text=True,
                            env=dict(os.environ, DATABASE_URL="postgresql://nobody@127.0.0.1:1/none"), timeout=60)
        self.assertNotEqual(p2.returncode, 0)
        self.assertIn("new folder", p2.stderr)

    def test_connection_error_prints_type_only(self):
        out = tempfile.mkdtemp()
        p = subprocess.run([sys.executable, SCRIPT, "read", "--out", out], capture_output=True, text=True,
                           env=dict(os.environ, DATABASE_URL="postgresql://secretuser:secretpw@127.0.0.1:1/secretdb"),
                           timeout=60)
        self.assertNotEqual(p.returncode, 0)
        self.assertNotIn("secret", p.stderr + p.stdout)
        self.assertIn("database connection failed", p.stderr)


if __name__ == "__main__":
    unittest.main()
