"""Read-only quote-vs-second count (2026-12-27). Files mode needs no DB; read mode needs scratch PG."""
import csv
import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
SCRIPT = os.path.join(BACKEND, "scripts", "youtube_quote_time_check_2026_12_27.py")
PG = os.environ.get("TEST_PG_DSN")

LINES = [(170, "there could be a little bit of chop or downside here"),
         (176, "I really do believe stocks have more room higher once that is over"),
         (200, "now let us look at the weekly chart of the index"),
         (252, "eventually the index should make that next move up toward 75 to 7600"),
         (258, "what is interesting about that level is the old trend line")]
FILLER = [(10 + 2 * i, f"filler line number {i} about nothing much at all today") for i in range(60)]


def write_evidence(base, vid, lines):
    segs, words = [], []
    for sec, text in lines:
        segs.append([sec * 1000, 2000, text])
        for i, w in enumerate(text.split()):
            words.append([sec * 1000 + i * 150, " " + w])
    d = os.path.join(base, "segments", vid[:2])
    os.makedirs(d, exist_ok=True)
    with gzip.open(os.path.join(d, vid + ".json.gz"), "wt") as fh:
        json.dump({"video_id": vid, "captured_at": "2026-12-25T19:37:53Z", "has_word_level": True,
                   "is_generated": True, "segments": segs, "words": words}, fh)


class TestFilesMode(unittest.TestCase):
    def test_files_mode_places_probes(self):
        d = tempfile.mkdtemp()
        write_evidence(os.path.join(d, "ev"), "cdsCw-Oi8wQ", sorted(FILLER + LINES))
        p = subprocess.run([sys.executable, SCRIPT, "files", "--evidence-dir", os.path.join(d, "ev"),
                            "--out", os.path.join(d, "out")], capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        r = json.load(open(os.path.join(d, "out", "files.json")))
        self.assertEqual(r["evidence_files"], 1)
        self.assertEqual(r["unreadable"], [])
        self.assertGreater(r["probes"], 0)
        self.assertEqual(r["probes_within_3s"], r["probes"])


@unittest.skipUnless(PG, "TEST_PG_DSN not set")
class TestReadMode(unittest.TestCase):
    def setUp(self):
        import psycopg2
        self.dsn = "host=localhost dbname=tdb_qt user=postgres password=pg"
        c = psycopg2.connect(PG)
        c.autocommit = True
        cur = c.cursor()
        cur.execute("SELECT 1 FROM pg_database WHERE datname='tdb_qt'")
        if not cur.fetchone():
            cur.execute("CREATE DATABASE tdb_qt")
        c.close()
        c = psycopg2.connect(self.dsn)
        cur = c.cursor()
        cur.execute("DROP TABLE IF EXISTS predictions")
        cur.execute("""CREATE TABLE predictions (id BIGINT PRIMARY KEY, forecaster_id INT, ticker TEXT,
            direction TEXT, target_price NUMERIC, outcome TEXT, evaluation_deferred BOOLEAN,
            evaluation_deferred_reason TEXT, source_url TEXT, transcript_video_id TEXT,
            source_timestamp_seconds INT, source_timestamp_method TEXT, source_timestamp_confidence NUMERIC,
            source_verbatim_quote TEXT, exact_quote TEXT, created_at TIMESTAMP DEFAULT now(),
            source_type TEXT, conviction_level TEXT, is_reported_speech BOOLEAN, is_ambiguous_symbol BOOLEAN,
            is_weak_basket_call BOOLEAN, is_holding_disclosure BOOLEAN, is_no_claim BOOLEAN,
            is_no_gradeable_claim BOOLEAN)""")
        url = "https://www.youtube.com/watch?v=cdsCw-Oi8wQ"
        rows = [
            (1, "SPX", 7600, url, 252, "eventually the index should make that next move up toward 75 to 7600", False),
            (2, "SPX", 7600, url, 252, "I really do believe stocks have more room higher once that is over", False),
            (3, "SPY", None, url, 252, "words that nobody said on the show at any point today or ever", True),
            (4, "SPY", None, "https://www.youtube.com/watch?v=Kq3H2RCXJ0z",
             25, "a move back to 75 to 7600 on the S&P by late December", False),
            (5, "AAPL", 300, url, None, "now let us look at the weekly chart of the index", False),
            (6, "AAPL", 300, "https://youtu.be/cdsCw-Oi8wQ?t=200", 200,
             "now let us look at the weekly chart of the index", False),
        ]
        for i, tk, tg, u, sec, q, weak in rows:
            cur.execute("""INSERT INTO predictions (id, ticker, target_price, source_url, source_timestamp_seconds,
                source_timestamp_method, source_timestamp_confidence, source_verbatim_quote, source_type,
                is_weak_basket_call, outcome) VALUES (%s,%s,%s,%s,%s,'word_level',1.0,%s,'youtube',%s,'pending')""",
                        (i, tk, tg, u, sec, q, weak))
        c.commit()
        c.close()
        self.d = tempfile.mkdtemp()
        write_evidence(os.path.join(self.d, "ev"), "cdsCw-Oi8wQ", sorted(FILLER + LINES))

    def test_read_counts_and_cache(self):
        env = dict(os.environ, DATABASE_URL="postgresql://postgres:pg@localhost/tdb_qt")
        out = os.path.join(self.d, "out")
        p = subprocess.run([sys.executable, SCRIPT, "read", "--evidence-dir", os.path.join(self.d, "ev"),
                            "--out", out, "--max-minutes", "2"], capture_output=True, text=True, env=env,
                           timeout=180)
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])
        r = json.load(open(os.path.join(out, "read.json")))
        self.assertEqual(r["status_counts"], {"ok": 2, "apart": 1, "not_placed": 1, "no_second": 1})
        self.assertEqual(r["status_counts_shown"].get("not_placed", 0), 0)      # row 3 is hidden
        rows = {int(x["id"]): x for x in csv.DictReader(open(os.path.join(out, "rows.csv")))}
        self.assertEqual(rows[2]["shift_sec"], "-76")
        self.assertEqual(rows[2]["in_captions_exact"], "True")                   # PR 205 would pass it
        self.assertEqual(rows[2]["in_window_exact"], "False")
        self.assertEqual(r["index_fault_counts"].get("level_on_etf_target_dropped"), 1)   # row 4
        self.assertEqual(r["index_fault_counts"].get("index_symbol_no_prices"), 2)        # rows 1, 2 (SPX)
        # re-run from the saved rows, no database
        env.pop("DATABASE_URL")
        p = subprocess.run([sys.executable, SCRIPT, "read", "--evidence-dir", os.path.join(self.d, "ev"),
                            "--out", out + "2", "--db-cache", os.path.join(out, "db_cache.json")],
                           capture_output=True, text=True, env=env, timeout=180)
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])
        self.assertEqual(json.load(open(os.path.join(out + "2", "read.json")))["status_counts"], r["status_counts"])

    def test_refuses_without_read_only(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("qt", SCRIPT)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        self.assertIn("SHOW transaction_read_only", open(SCRIPT).read())


if __name__ == "__main__":
    unittest.main()
