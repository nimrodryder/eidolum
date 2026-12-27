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
            prediction_type TEXT, prediction_category TEXT, is_duplicate_copy BOOLEAN, verified_by TEXT,
            source_verbatim_quote TEXT, exact_quote TEXT, context TEXT, source_url TEXT, source_platform_id TEXT,
            tweet_id TEXT, sector TEXT)""")
        cur.execute("CREATE TABLE price_bars (ticker TEXT, bar_date DATE, close NUMERIC, source TEXT DEFAULT 'massive')")
        # empty side tables: a coin row (APT) and the split read must find them (a missing one = partial)
        cur.execute("DROP TABLE IF EXISTS fmp_crypto_prices; DROP TABLE IF EXISTS fmp_splits")
        cur.execute("CREATE TABLE fmp_crypto_prices (symbol TEXT, date DATE, close NUMERIC)")
        cur.execute("CREATE TABLE fmp_splits (symbol TEXT, date DATE, numerator NUMERIC, denominator NUMERIC)")
        # v9: a split AFTER the exit of 785496 (exit 2024-01-15) must show in splits_after_exit
        cur.execute("INSERT INTO fmp_splits VALUES ('CPB', '2025-03-01', 1, 10)")
        # v9 phase D (the nightly text check): its columns and name table
        cur.execute("DROP TABLE IF EXISTS ticker_sectors")
        cur.execute("CREATE TABLE ticker_sectors (ticker TEXT, company_name TEXT)")
        cur.execute("INSERT INTO ticker_sectors VALUES ('CPB', 'Campbell Soup'), ('TSLA', 'Tesla')")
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
        # 11: scored 12-25 at the live price (the TSLA/CPB shape): exit day says -5, stored +40 = 12-22 close.
        # 12: stored 0.0, shown +30: must be zero_stored_far_shown, not rounding.
        cur.execute("""INSERT INTO predictions (id, ticker, direction, outcome, entry_price, target_price,
            prediction_date, evaluation_date, evaluated_at, window_days, actual_return, source_type,
            evaluation_deferred) VALUES
            (11, 'LIVE', 'bullish', 'hit', 100, NULL, '2023-01-02', '2023-04-03', '2026-12-25 00:23:01', 90, 40.0,
             'article', FALSE),
            (12, 'ZERO', 'bullish', 'hit', 100, NULL, '2024-01-02', '2024-04-01', NULL, 90, 0.0, 'article', FALSE)""")
        cur.execute("""INSERT INTO price_bars (ticker, bar_date, close) VALUES ('LIVE', '2023-01-02', 100),
            ('LIVE', '2023-04-03', 95), ('LIVE', '2026-12-22', 140), ('ZERO', '2024-01-02', 100), ('ZERO', '2024-04-01', 130)""")
        cur.execute("""INSERT INTO price_bars (ticker, bar_date, close) VALUES ('TSLA', '2022-07-22', 272.24), ('TSLA', '2023-12-29', 248.48),
            ('CPB', '2023-10-17', 39.63), ('CPB', '2024-01-15', 43.55),
            ('AAPL', '2024-01-02', 100), ('AAPL', '2024-04-01', 97),
            ('NVDA', '2024-01-02', 108), ('NVDA', '2024-02-01', 111)""")
        # v9 phase D: 785496 is stored bearish while its context opens with a generated "Bullish" label
        # (the 606878 shape); 785514's label agrees with its direction.
        cur.execute("""UPDATE predictions SET context = 'Some Channel: Bullish on CPB. soup sales keep growing'
            WHERE id = 785496""")
        cur.execute("""UPDATE predictions SET exact_quote = 'Some Channel: Bullish on TSLA. target $300.00'
            WHERE id = 785514""")
        c.commit()
        c.close()
        self.out = tempfile.mkdtemp()

    def test_read(self):
        env = dict(os.environ, DATABASE_URL=URL)
        g = os.path.join(self.out, "..", "group.txt")
        open(g, "w").write("# repaired\nTSLA\ncpb\n")
        sm = os.path.join(self.out, "..", "seams.csv")
        open(sm, "w").write("ticker,seam,post_unknown\nCPB,2024-01-01,2\nTSLA,2022-01-01,0\n")
        p = subprocess.run([sys.executable, SCRIPT, "read", "--ids", "785514,785496,633984,999", "--out", self.out,
                            "--group-tickers", g, "--seams", sm, "--max-minutes", "1"],
                           capture_output=True, text=True, env=env, timeout=60)
        r = json.load(open(os.path.join(self.out, "result.json")))   # stdout also carries import warnings
        self.assertEqual(p.returncode, 0, (r.get("partial_reason"), r.get("failures"), p.stderr[-1500:]))
        self.assertEqual(r["part_a_rows"], 3)
        self.assertEqual(r["missing"], [999])
        bs = r["by_source"]
        self.assertEqual(r["rows_total"], 11)
        self.assertEqual(r["rows_done"], 11)                        # every shown scored row, no sample
        self.assertEqual(bs["rows"], {"youtube": 2, "article": 9})
        # row 3 (deferred, reason NULL) is in the nightly selection too, and its -9 contradicts the hit
        self.assertEqual(bs["status"], {"youtube|mismatch": 1, "youtube|ok": 1, "article|mismatch": 2,
                                        "article|ok": 4, "article|old_rule": 1, "article|rounding": 1,
                                        "article|zero_stored_far_shown": 1})
        self.assertEqual(bs["wrong_sign"], {"youtube|hit_shown_loss_no_target": 2,
                                            "article|hit_shown_loss_no_target": 1})
        dfs = r["differs"]
        self.assertEqual(dfs["rows"], 4)                            # 785496, 10, 11, 12
        self.assertEqual(dfs["label"], {"live_price": 1, "no_evaluated_at": 3})
        self.assertEqual(dfs["matched_offset"], {"0": 1})
        self.assertEqual(dfs["chance_match_late_rows"], 0)
        self.assertEqual(dfs["top_evaluated_at_live_price"], {"2026-12-25T00:23:01": 1})
        self.assertEqual(r["flagged_detail"]["rows"], 8)
        self.assertNotIn("phase_c_pending", r["partial_reason"])
        self.assertEqual(dfs["verdict_change"].get("live_price|hit->miss"), 1)
        self.assertEqual(dfs["live_price_by_scored_month"], {"2026-12": 1})
        self.assertEqual(bs["no_shown"], {"article": 5})
        self.assertFalse(r["partial"], r["partial_reason"])
        self.assertEqual(r["group"], {"tickers": 2, "rows": 2, "status": {"mismatch": 1, "ok": 1},
                                      "wrong_sign": {"hit_shown_loss_no_target": 2}, "no_shown": 0})
        self.assertEqual(r["seam_bar_rows"], 1)
        pa = r["part_a"]
        self.assertEqual(pa["785496"][:2], ["hit", "hit"])        # stored agrees
        self.assertLess(pa["785496"][2], -9)                        # shown return: a loss
        self.assertEqual(pa["785496"][3], "hit_shown_loss_no_target")
        self.assertEqual(pa["633984"][:2], ["near", "hit"])
        import csv as _csv
        fl = list(_csv.DictReader(open(os.path.join(self.out, "flagged.csv"))))
        self.assertEqual(sorted(int(x["id"]) for x in fl), [3, 8, 9, 11, 12, 633984, 785496, 785514])
        df = {int(x["id"]): x for x in _csv.DictReader(open(os.path.join(self.out, "differs.csv")))}
        self.assertEqual(sorted(df), [10, 11, 12, 785496])
        self.assertEqual((df[11]["label"], df[11]["lag_days"], df[11]["verdict_if_shown"]), ("live_price", "1362", "miss"))
        self.assertAlmostEqual(float(df[11]["scoring_day_return"]), 40.0, places=1)
        self.assertEqual(df[12]["status"], "zero_stored_far_shown")
        det = {int(x["id"]): x for x in _csv.DictReader(open(os.path.join(self.out, "flagged_detail.csv")))}
        self.assertEqual(det[785514]["evaluation_summary"], "TSLA bullish: entry $245.00, exit $250.00")
        self.assertEqual((det[785496]["splits_between"], det[785496]["splits_after_exit"]), ("", "2025-03-01:0.1"))
        self.assertEqual(r["flagged_detail"]["with_splits_after_exit"], 1)
        lc = r["label_check"]
        self.assertEqual(lc["label_direction_rows"], 1, lc)
        self.assertEqual(lc["label_direction_scored"], 1)
        lab = list(_csv.DictReader(open(os.path.join(self.out, "label_direction.csv"))))
        self.assertEqual([(x["id"], x["direction"]) for x in lab], [("785496", "bearish")])
        self.assertTrue(lab[0]["context"].startswith("Some Channel: Bullish on CPB."))
        self.assertIsNotNone(r["files"]["label_direction.csv"])
        self.assertFalse([f for f in os.listdir(self.out) if f.endswith(".tmp")])
        self.assertEqual(r["differs"]["chance_test_rows"], r["differs"]["late_rows"])
        # a second run into the same folder is refused before any connection
        p2 = subprocess.run([sys.executable, SCRIPT, "read", "--out", self.out], capture_output=True, text=True,
                            env=dict(os.environ, DATABASE_URL="postgresql://nobody@127.0.0.1:1/none"), timeout=60)
        self.assertNotEqual(p2.returncode, 0)
        self.assertIn("new folder", p2.stderr)
        self.assertEqual(det[8]["target_kept_today"], "0")          # bullish target 70 under entry 100: dropped today
        gr = {int(x["id"]): x for x in _csv.DictReader(open(os.path.join(self.out, "group.csv")))}
        self.assertEqual(sorted(gr), [785496, 785514])
        self.assertEqual((gr[785514]["entry_bar_used"], gr[785514]["exit_bar_used"]), ("2022-07-22", "2023-12-29"))
        self.assertEqual(gr[785514]["entry_price"], "268.43")
        sb = list(_csv.DictReader(open(os.path.join(self.out, "seam_bars.csv"))))
        self.assertEqual([(x["ticker"], x["bar_date"]) for x in sb], [("CPB", "2024-01-15")])
        import gzip as _gz
        ns = list(_csv.DictReader(_gz.open(os.path.join(self.out, "no_shown.csv.gz"), "rt")))
        self.assertEqual(len(ns), 5)
        a = json.load(open(os.path.join(self.out, "part_a.json")))
        tsla = [x for x in a["rows"] if x["id"] == 785514][0]
        self.assertEqual([d for d, _ in tsla["closes"]["call"]], ["2022-07-22"])
        self.assertIn("entry $245.00", tsla["evaluation_summary"])
        import psycopg2
        c = psycopg2.connect("host=localhost dbname=tdb_sv user=postgres password=pg")
        cur = c.cursor()
        cur.execute("SELECT COUNT(*) FROM predictions")
        self.assertEqual(cur.fetchone()[0], 15)         # nothing written
        c.close()

    def test_partial_marks_and_still_writes(self):
        """A failed split-table or coin read marks the run partial; a seam dump
        over the limit is skipped (partial), never the whole run; result.json
        is written and the exit code is 3 (PC pre-check 12-27)."""
        import psycopg2
        c = psycopg2.connect("host=localhost dbname=tdb_sv user=postgres password=pg")
        c.autocommit = True
        cur = c.cursor()
        cur.execute("SELECT ticker FROM predictions WHERE id = 785496")
        tk = cur.fetchone()[0]
        for nid, ntk in ((900001, "BTC"), (900002, "JMP")):
            cur.execute("""INSERT INTO predictions SELECT (jsonb_populate_record(NULL::predictions,
                to_jsonb(p) || jsonb_build_object('id', %s, 'ticker', %s))).* FROM predictions p WHERE id = 785496""",
                        (nid, ntk))
        cur.execute("INSERT INTO price_bars SELECT 'JMP', bar_date, close, source FROM price_bars WHERE ticker = %s", (tk,))
        cur.execute("""INSERT INTO price_bars (ticker, bar_date, close) VALUES ('JMP', '2010-01-04', 100),
            ('JMP', '2010-01-05', 100), ('JMP', '2010-01-06', 50), ('JMP', '2010-01-07', 50), ('JMP', '2010-01-08', 50)""")
        cur.execute("DROP TABLE fmp_splits; DROP TABLE fmp_crypto_prices")   # both reads now fail
        c.close()
        sm = os.path.join(self.out, "..", "seams.csv")
        open(sm, "w").write("ticker,seam,post_unknown\nCPB,2024-01-01,2\n")
        p = subprocess.run([sys.executable, SCRIPT, "read", "--ids", "785514", "--out", self.out, "--seams", sm,
                            "--seam-max-rows", "0", "--max-minutes", "1"],
                           capture_output=True, text=True, env=dict(os.environ, DATABASE_URL=URL), timeout=60)
        self.assertEqual(p.returncode, 3, p.stderr[-2000:])
        r = json.load(open(os.path.join(self.out, "result.json")))
        self.assertTrue(r["partial"])
        for why in ("seam_dump_too_large", "split_table_failed", "coin_lookup_failed"):
            self.assertIn(why, r["partial_reason"])
        self.assertTrue(any(x.startswith("flag_detail_splits_failed") for x in r["partial_reason"]))
        self.assertTrue(os.path.exists(os.path.join(self.out, "flagged_detail.csv")))
        self.assertEqual(r["rows_done"], r["rows_total"])          # the count itself still ran in full
        self.assertTrue(r["seam_dump_skipped"])
        self.assertEqual(open(os.path.join(self.out, "seam_bars.csv")).read().strip(), "ticker,bar_date,close,source")

