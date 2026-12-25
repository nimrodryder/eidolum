"""The server side of the caption-time gate.

1. A reader on a machine with no evidence folder (the server's channel
   monitor and history backfill) reads no video. A fetch that failed is
   recorded with its error exactly as before the gate (those rows are what
   the collection machine's reader takes as its queue). A fetch that worked
   is recorded as "queued_pc" for the collection machine, never read here
   and never dropped.
2. What the daily health email says about the video collection
   (jobs/evidence_health.py): when a YouTube video was last read, and, from
   the row the collection machine's hourly check writes, videos read without
   their caption times, a reader that is down for more than two hours, the
   shared YouTube stop file, and a check that stopped reporting.

This file is not installed on the collection machine (its reader files are
its own patched copies). SQLite and a temp folder. No network.
"""
import ast
import collections
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from jobs import evidence_files as ef

BACKEND = Path(__file__).resolve().parents[1]
VID = "abcDEF12345"
PROXY_ERROR = ("error: ProxyError: HTTPSConnectionPool(host='www.youtube.com', port=443): "
               "Max retries exceeded")


def rich(**extra):
    d = {
        "text": "Tesla will hit 500 by June. I own it.", "lang": "en", "status": "ok",
        "segments": [
            {"start_ms": 1200, "duration_ms": 3000, "text": "Tesla will hit 500 by June."},
            {"start_ms": 4200, "duration_ms": 1500, "text": "I own it."},
        ],
        "words": None, "has_word_level": False, "is_generated": True,
        "fetched_at": datetime(2026, 12, 25, 12, 0, 0),
    }
    d.update(extra)
    return d


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)


class _Reached(Exception):
    pass


class ReaderWithoutAFolder(_Tmp):
    """Both server readers, on a machine where EVIDENCE_DIR is not set."""

    def setUp(self):
        super().setUp()
        p = patch.dict(os.environ, {}, clear=False)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop(ef.ENV_DIR, None)
        os.environ.pop(ef.ENV_GATE, None)

    def _run(self, module_name, fetched, plain=(None, PROXY_ERROR)):
        import importlib
        mod = importlib.import_module(module_name)
        classify = MagicMock(side_effect=_Reached("classify_video was called"))
        store = MagicMock()
        args = [MagicMock(), "ch", "UC1", VID, "title", "2026-12-20T10:00:00Z"]
        if module_name.endswith("youtube_channel_monitor"):
            args.append(collections.defaultdict(int))
        with patch.object(mod, "fetch_transcript_with_timestamps", return_value=fetched), \
             patch.object(mod, "fetch_transcript", return_value=plain), \
             patch.object(mod, "classify_video", classify), \
             patch("jobs.video_transcript_store.capture_transcript", store), \
             patch("jobs.video_transcript_store.persist_transcript", store):
            try:
                result = mod._process_one_video(*args)
            except _Reached:
                result = "REACHED_READING"
        return result, classify, store

    READERS = ("jobs.youtube_channel_monitor", "jobs.youtube_backfill")

    def test_a_failed_fetch_is_recorded_as_before(self):
        # what the server does today: the proxy fails, the error is the status
        for name in self.READERS:
            result, classify, store = self._run(name, {"status": PROXY_ERROR, "text": ""})
            self.assertEqual(result, (0, 0, PROXY_ERROR), name)
            classify.assert_not_called()

    def test_a_fetched_video_is_handed_to_the_collection_machine_not_read(self):
        for name in self.READERS:
            result, classify, store = self._run(name, rich())
            self.assertEqual(result, (0, 0, "queued_pc"), name)
            classify.assert_not_called()
            store.assert_not_called()                 # its transcript is not stored either

    def test_plain_text_is_handed_over_too(self):
        for name in self.READERS:
            result, classify, store = self._run(name, {"status": PROXY_ERROR, "text": ""},
                                                plain=("some words with no times", "en"))
            self.assertEqual(result, (0, 0, "queued_pc"), name)
            classify.assert_not_called()

    def test_the_handed_over_video_is_recorded_and_a_held_one_is_not(self):
        for name in self.READERS:
            import importlib
            mod = importlib.import_module(name)
            db = MagicMock()
            mod._record_processed_video(db, VID, "ch", "t", "", "2026-12-20T10:00:00Z",
                                        ef.HANDED_OVER_STATUS, 0, 0)
            self.assertTrue(db.execute.called, name)
            params = db.execute.call_args_list[-1].args[1]
            self.assertIn("queued_pc", params.values(), name)
            db = MagicMock()
            mod._record_processed_video(db, VID, "ch", "t", "", "2026-12-20T10:00:00Z",
                                        ef.HELD_STATUS, 0, 0)
            db.execute.assert_not_called()

    def test_with_a_folder_the_backfill_reads_only_what_has_its_times(self):
        with patch.dict(os.environ, {ef.ENV_DIR: str(self.dir)}):
            result, classify, _ = self._run("jobs.youtube_backfill", rich(segments=[]))
            self.assertEqual(result, (0, 0, ef.HELD_STATUS))
            classify.assert_not_called()
            result, classify, _ = self._run("jobs.youtube_backfill", rich())
            self.assertEqual(result, "REACHED_READING")
            self.assertTrue(ef.has_times(VID))

    def test_with_the_gate_switched_off_the_readers_read_as_before(self):
        with patch.dict(os.environ, {ef.ENV_GATE: "off"}):
            for name in self.READERS:
                result, _, _ = self._run(name, rich())
                self.assertEqual(result, "REACHED_READING", name)

    def test_held_status_by_machine(self):
        self.assertEqual(ef.held_status(), "queued_pc")
        with patch.dict(os.environ, {ef.ENV_DIR: str(self.dir)}):
            self.assertEqual(ef.held_status(), ef.HELD_STATUS)


class EveryReaderHasTheGate(unittest.TestCase):
    """A second copy of the reader without the gate is how the backfill job
    was missed: any function in jobs/ that fetches a transcript and goes on
    to classify_video must call times_kept."""

    def test_no_reader_without_the_gate(self):
        missing = []
        for path in sorted((BACKEND / "jobs").glob("*.py")):
            source = path.read_text(encoding="utf-8")
            if "classify_video(" not in source:
                continue
            for node in ast.walk(ast.parse(source)):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                body = ast.get_source_segment(source, node) or ""
                if ("fetch_transcript_with_timestamps(" in body and "classify_video(" in body
                        and "times_kept(" not in body):
                    missing.append(f"{path.name}:{node.name}")
        self.assertEqual(missing, [])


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
