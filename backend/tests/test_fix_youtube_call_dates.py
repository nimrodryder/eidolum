"""scripts/fix_youtube_call_dates_2026_12_18.py: dry run, apply, undo."""
import gzip
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scripts import fix_youtube_call_dates_2026_12_18 as fx


class TestHelpers(unittest.TestCase):
    def test_video_id(self):
        self.assertEqual(fx.video_id("Kt4rF6jik1Y", None), "Kt4rF6jik1Y")
        self.assertEqual(fx.video_id(None, "https://youtube.com/watch?v=zjxzeDGDrjM&t=375s"), "zjxzeDGDrjM")
        self.assertEqual(fx.video_id("", "https://youtu.be/rIpWnO96e5w"), "rIpWnO96e5w")
        self.assertIsNone(fx.video_id(None, "https://x.com/a/status/1"))

    def test_misdated(self):
        pub = datetime(2026, 2, 25, 14, 30)
        self.assertTrue(fx.misdated(datetime(2026, 5, 20, 19, 29, 47), pub))
        self.assertFalse(fx.misdated(datetime(2026, 2, 26, 9, 0), pub))   # within 36 h
        self.assertFalse(fx.misdated(None, pub))
        self.assertFalse(fx.misdated(datetime(2026, 5, 20), None))

    def test_note_kept_unless_scored(self):
        # Never-scored calls keep their note and time; scored ones are cleared.
        self.assertEqual(set(fx.KEEP_UNLESS_SCORED), {"evaluated_at", "evaluation_summary"})
        self.assertIn("CASE WHEN outcome IN %s THEN NULL ELSE evaluation_summary END",
                      fx._cleared_sql("evaluation_summary"))
        self.assertEqual(fx._cleared_sql("entry_price"), "NULL")


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestOnPostgres(unittest.TestCase):
    def setUp(self):
        import psycopg2
        self.url = os.environ["TEST_PG_URL"]
        self.conn = psycopg2.connect(self.url)
        c = self.conn.cursor()
        c.execute("DROP TABLE IF EXISTS predictions, prediction_alpha_13w, youtube_videos, forecasters")
        c.execute("CREATE TABLE forecasters (id int PRIMARY KEY, name text)")
        c.execute("""CREATE TABLE predictions (id int PRIMARY KEY, forecaster_id int, ticker text,
            direction text, prediction_date timestamp, evaluation_date timestamp, window_days int,
            outcome text, transcript_video_id varchar(11), source_url text, source_type text,
            entry_price float, actual_return float, sp500_return float, alpha float,
            current_return float, evaluated_at timestamp, evaluation_summary text)""")
        c.execute("""CREATE TABLE prediction_alpha_13w (prediction_id bigint PRIMARY KEY,
            forecaster_id bigint, alpha_13w real, stock_return real, spy_return real,
            entry_date date, window_close date)""")
        c.execute("CREATE TABLE youtube_videos (youtube_video_id text, publish_date timestamp)")
        c.execute("INSERT INTO forecasters VALUES (9906, 'Parkev')")
        c.execute("INSERT INTO youtube_videos VALUES ('Kt4rF6jik1Y', '2026-02-25 14:30:00'), "
                  "('aaaaaaaaaaa', '2026-04-10 13:45:00')")
        # 1: misdated + scored; 2: right date; 3: misdated, no 13-week row, found via URL;
        # 4: misdated, never scored, hidden with a note that must survive.
        c.execute("""INSERT INTO predictions VALUES
            (1, 9906, 'CL', 'bullish', '2026-05-20 19:29:47', '2027-05-20', 365, 'hit',
             'Kt4rF6jik1Y', NULL, 'youtube', 80, 5, 1, 4, 5, '2026-06-01', 'up 5%'),
            (2, 9906, 'MA', 'bullish', '2026-04-10 13:45:01', '2026-07-09', 90, 'hit',
             'aaaaaaaaaaa', NULL, 'youtube', 500, 4, 1, 3, 4, '2026-07-10', 'up'),
            (3, 9906, 'UPS', 'bullish', '2026-05-20 19:29:47', '2027-05-20', 365, 'pending',
             NULL, 'https://www.youtube.com/watch?v=Kt4rF6jik1Y', 'youtube',
             NULL, NULL, NULL, NULL, NULL, NULL, NULL),
            (4, 9906, 'TSLA', 'bullish', '2026-05-20 19:29:47', '2027-05-20', 365, 'unresolved',
             'Kt4rF6jik1Y', NULL, 'youtube', NULL, NULL, NULL, NULL, NULL, '2026-06-02',
             '[holding_guard] passive holding disclosure')""")
        c.execute("INSERT INTO prediction_alpha_13w VALUES (1, 9906, 9, 10, 1, '2026-05-21', '2026-08-20'), "
                  "(2, 9906, 2, 3, 1, '2026-04-13', '2026-07-13')")
        self.conn.commit()
        self.out = tempfile.mkdtemp()

    def tearDown(self):
        self.conn.close()

    def _rows(self):
        c = self.conn.cursor()
        c.execute("SELECT id, prediction_date, evaluation_date, outcome, entry_price, evaluated_at "
                  "FROM predictions ORDER BY id")
        p = c.fetchall()
        c.execute("SELECT prediction_id FROM prediction_alpha_13w ORDER BY 1")
        return p, [r[0] for r in c.fetchall()]

    def test_dry_run_apply_undo(self):
        before = self._rows()
        with patch.dict(os.environ, {"DATABASE_PUBLIC_URL": self.url}, clear=False):
            os.environ.pop("YOUTUBE_API_KEY", None)
            fx.main([self.out])
            self.assertEqual(self._rows(), before)            # dry run writes nothing
            with open(os.path.join(self.out, "summary.json")) as f:
                s = json.load(f)
            self.assertEqual((s["misdated_calls"], s["misdated_scored"]), (3, 1))

            fx.main([self.out, "--apply"])
            p, alpha = self._rows()
            self.assertEqual(p[0], (1, datetime(2026, 2, 25, 14, 30), datetime(2027, 2, 25, 14, 30),
                                    "pending", None, None))
            self.assertEqual(p[1], before[0][1])               # right date: untouched
            self.assertEqual(p[2][1:4], (datetime(2026, 2, 25, 14, 30),
                                         datetime(2027, 2, 25, 14, 30), "pending"))
            self.assertEqual(p[3][1:4], (datetime(2026, 2, 25, 14, 30),
                                         datetime(2027, 2, 25, 14, 30), "unresolved"))
            self.assertEqual(p[3][5], datetime(2026, 6, 2))     # never scored: time kept
            c = self.conn.cursor()
            c.execute("SELECT id, evaluation_summary FROM predictions WHERE id IN (1, 4) ORDER BY id")
            self.assertEqual(c.fetchall(), [(1, None), (4, "[holding_guard] passive holding disclosure")])
            self.assertEqual(alpha, [2])
            with gzip.open(os.path.join(self.out, "backup.json.gz"), "rt") as f:
                self.assertEqual(len(json.load(f)["predictions"]), 3)

            fx.main([self.out, "--undo"])
            self.assertEqual(self._rows(), before)


if __name__ == "__main__":
    unittest.main()
