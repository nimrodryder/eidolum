"""What the daily health email says about the video collection
(jobs/evidence_health.py): when a YouTube video was last read, and, from the
row the collection machine's hourly check writes, videos read without their
caption times, a reader that is down for more than two hours, the shared
YouTube stop file, and a check that stopped reporting.

SQLite and a temp folder. No network.
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

BACKEND = Path(__file__).resolve().parents[1]


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)


class HealthLines(_Tmp):
    """jobs/evidence_health: what the daily email says about video collection."""

    def setUp(self):
        super().setUp()
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker
        self.text = text
        eng = create_engine(f"sqlite:///{self.dir / 'h.db'}")
        self.db = sessionmaker(bind=eng)()
        self.addCleanup(self.db.close)
        self.db.execute(text("CREATE TABLE youtube_videos (youtube_video_id TEXT, "
                             "transcript_status TEXT, processed_at TIMESTAMP)"))
        self.db.execute(text("CREATE TABLE config (key TEXT PRIMARY KEY, value TEXT)"))
        self.now = datetime(2026, 12, 26, 6, 0, 0)

    def video(self, status, at):
        self.db.execute(self.text("INSERT INTO youtube_videos VALUES ('v', :s, :t)"),
                        {"s": status, "t": at})

    def report(self, **kv):
        from scripts import evidence_report as er
        base = {"at": "2026-12-26T05:47:00Z", "hours": 24, "read": 40, "with_times": 40,
                "missing": [], "missing_n": 0, "held": 1, "problem": None,
                "reader": {"alive": True, "stopped_on_purpose": False, "down_hours": None,
                           "last_seen": "2026-12-26T05:47:00Z", "yt_blocked_since": None}}
        base.update(kv)
        value = er.build_value(base, datetime(2026, 12, 26, 5, 47, 0, tzinfo=timezone.utc))
        self.db.execute(self.text("DELETE FROM config"))
        self.db.execute(self.text("INSERT INTO config VALUES ('evidence_hourly_last', :v)"),
                        {"v": value})

    def lines(self):
        from jobs import evidence_health as eh
        return {name: (ok, detail) for name, ok, detail in eh.health_lines(self.db, self.now)}

    def test_last_read_video_green_then_red(self):
        self.video("ok_inserted", self.now - timedelta(hours=3))
        self.video("transcript_error", self.now - timedelta(minutes=5))
        got = self.lines()
        self.assertEqual(list(got), ["יוטיוב: סרטון אחרון שנקרא"])          # no report row: one line
        self.assertTrue(got["יוטיוב: סרטון אחרון שנקרא"][0])
        self.db.execute(self.text("UPDATE youtube_videos SET processed_at = :t "
                                  "WHERE transcript_status = 'ok_inserted'"),
                        {"t": self.now - timedelta(hours=30)})
        ok, detail = self.lines()["יוטיוב: סרטון אחרון שנקרא"]
        self.assertFalse(ok)                      # a failed fetch 5 minutes ago does not count
        self.assertIn("לפני 30 שעות", detail)

    def test_no_video_at_all_is_red(self):
        self.assertFalse(self.lines()["יוטיוב: סרטון אחרון שנקרא"][0])

    def test_a_good_report_is_green(self):
        self.video("ok_no_predictions", self.now - timedelta(hours=1))
        self.report()
        got = self.lines()
        self.assertTrue(all(ok for ok, _ in got.values()), got)
        self.assertEqual(len(got), 3)

    def test_a_video_read_without_times_is_red(self):
        self.report(missing=["badvideo002"], missing_n=1, with_times=39)
        ok, detail = self.lines()["יוטיוב: סרטונים שנקראו בלי זמני כתוביות"]
        self.assertFalse(ok)
        self.assertIn("badvideo002", detail)

    def test_a_reader_down_over_two_hours_is_red_and_a_planned_stop_is_not(self):
        down = {"alive": False, "stopped_on_purpose": False, "down_hours": 2.5,
                "last_seen": "2026-12-26T03:17:00Z", "yt_blocked_since": None}
        self.report(reader=down)
        self.assertFalse(self.lines()["העובד של יוטיוב במחשב"][0])
        self.report(reader={**down, "down_hours": 1.0})
        self.assertTrue(self.lines()["העובד של יוטיוב במחשב"][0])
        self.report(reader={**down, "stopped_on_purpose": True})
        ok, detail = self.lines()["העובד של יוטיוב במחשב"]
        self.assertTrue(ok)
        self.assertIn("בכוונה", detail)

    def test_the_stop_file_and_a_failed_check_are_red(self):
        self.report(reader={"alive": True, "yt_blocked_since": "2026-12-26T02:00:00Z"})
        self.assertFalse(self.lines()["יוטיוב: קובץ עצירה משותף"][0])
        self.report(problem="cannot read the reader log: FileNotFoundError")
        self.assertFalse(self.lines()["בדיקת זמני הכתוביות במחשב"][0])

    def test_a_report_that_stopped_coming_is_red(self):
        self.report()
        self.now = datetime(2026, 12, 26, 11, 0, 0)          # 5 h after the last report
        got = self.lines()
        ok, detail = got["בדיקת זמני הכתוביות במחשב"]
        self.assertFalse(ok)
        self.assertIn("2026-12-26 05:47", detail)
        self.assertNotIn("העובד של יוטיוב במחשב", got)        # old facts are not repeated as current

    def test_a_missing_table_gives_no_line_and_no_error(self):
        self.db.execute(self.text("DROP TABLE youtube_videos"))
        self.db.execute(self.text("DROP TABLE config"))
        self.assertEqual(self.lines(), {})

    def test_the_daily_email_carries_the_lines(self):
        src = (BACKEND / "jobs" / "health_alert.py").read_text(encoding="utf-8")
        self.assertIn("from jobs.evidence_health import health_lines as evidence_lines", src)


if __name__ == "__main__":
    unittest.main()
