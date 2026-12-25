"""Files the video reader keeps beside the database (jobs/evidence_files.py).

Pins the promises: nothing is written and no statement is sent when
EVIDENCE_DIR is unset; the time of every caption line is kept; the first
capture is never overwritten and changed captions are kept beside it; the
status a video had before a retry is written down before the retry replaces
it; a failing read never rolls back the reader's own work; no error escapes.
Real SQLite for the status path, temp folders for the files. No network.
"""
import gzip
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from jobs import evidence_files as ef

VID = "abcDEF12345"


def rich(text_="Tesla will hit 500 by June. I own it.", segments=None, **extra):
    d = {
        "text": text_, "lang": "en", "status": "ok",
        "segments": segments if segments is not None else [
            {"start_ms": 1200, "duration_ms": 3000, "text": "Tesla will hit 500 by June."},
            {"start_ms": 4200, "duration_ms": 1500, "text": " I own it. "},
            {"start_ms": 5700, "duration_ms": 100, "text": "   "},
        ],
        "words": None, "has_word_level": False, "is_generated": True,
        "fetched_at": datetime(2026, 12, 23, 12, 0, 0),
    }
    d.update(extra)
    return d


def read_gz(path):
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


class Off(unittest.TestCase):
    def test_nothing_happens_without_the_env_var(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ef.ENV_DIR, None)
            db = MagicMock()
            self.assertIsNone(ef.evidence_dir())
            self.assertIsNone(ef.save_segments(VID, rich()))
            self.assertEqual(ef.previous_status(db, VID), (None, None))
            self.assertFalse(ef.log_status(VID, "ok", None, None, seen_before=False))
            db.execute.assert_not_called()
            db.begin_nested.assert_not_called()

    def test_blank_env_var_is_off(self):
        with patch.dict(os.environ, {ef.ENV_DIR: "   "}):
            self.assertIsNone(ef.evidence_dir())


class Segments(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.dict(os.environ, {ef.ENV_DIR: self.tmp.name})
        p.start()
        self.addCleanup(p.stop)

    def test_keeps_every_line_with_its_time(self):
        path = ef.save_segments(VID, rich())
        self.assertEqual(Path(path), Path(self.tmp.name) / "segments" / "ab" / f"{VID}.json.gz")
        rec = read_gz(path)
        self.assertEqual(rec["video_id"], VID)
        self.assertEqual(rec["segment_fields"], ["start_ms", "duration_ms", "text"])
        # blank line dropped, text trimmed, times untouched
        self.assertEqual(rec["segments"], [[1200, 3000, "Tesla will hit 500 by June."],
                                           [4200, 1500, "I own it."]])
        self.assertEqual(rec["captured_at"], "2026-12-23T12:00:00Z")
        self.assertEqual(rec["text_sha256"], ef.text_sha256(rich()["text"]))
        self.assertTrue(rec["is_generated"])
        self.assertIsNone(rec["words"])

    def test_word_times_are_kept_when_present(self):
        r = rich(words=[{"start_ms": 1200, "text": "Tesla"}, {"start_ms": 1500, "text": "will"}],
                 has_word_level=True)
        rec = read_gz(ef.save_segments(VID, r))
        self.assertEqual(rec["words"], [[1200, "Tesla"], [1500, "will"]])
        self.assertEqual(rec["word_fields"], ["start_ms", "text"])

    def test_first_capture_is_never_overwritten(self):
        first = ef.save_segments(VID, rich())
        before = Path(first).read_bytes()
        self.assertIsNone(ef.save_segments(VID, rich()))          # same text: nothing written
        self.assertEqual(Path(first).read_bytes(), before)
        self.assertEqual(len(list(Path(first).parent.iterdir())), 1)

    def test_changed_captions_are_kept_beside_the_first(self):
        first = ef.save_segments(VID, rich())
        changed = rich(text_="Tesla will hit 300 by June.",
                       segments=[{"start_ms": 1200, "duration_ms": 3000,
                                  "text": "Tesla will hit 300 by June."}])
        second = ef.save_segments(VID, changed)
        self.assertNotEqual(first, second)
        sha8 = ef.text_sha256(changed["text"])[:8]
        self.assertTrue(second.endswith(f"{VID}.{sha8}.json.gz"))
        self.assertEqual(read_gz(first)["segments"][0][2], "Tesla will hit 500 by June.")
        self.assertEqual(read_gz(second)["segments"][0][2], "Tesla will hit 300 by June.")
        self.assertIsNone(ef.save_segments(VID, changed))          # and not a third time

    def test_nothing_written_without_usable_segments(self):
        self.assertIsNone(ef.save_segments(VID, rich(segments=[])))
        self.assertIsNone(ef.save_segments(VID, rich(text_="")))
        self.assertIsNone(ef.save_segments("", rich()))
        self.assertIsNone(ef.save_segments(VID, None))
        self.assertIsNone(ef.save_segments(VID, rich(segments=[{"start_ms": 1, "text": "  "}])))
        self.assertFalse((Path(self.tmp.name) / "segments").exists())

    def test_a_write_error_never_escapes(self):
        with patch.dict(os.environ, {ef.ENV_DIR: os.path.join(self.tmp.name, "f")}):
            Path(self.tmp.name, "f").write_text("a file where the folder should be")
            self.assertIsNone(ef.save_segments(VID, rich()))
            self.assertFalse(ef.log_status(VID, "ok", None, None, seen_before=False))

    def test_no_temp_file_is_left_behind(self):
        path = ef.save_segments(VID, rich())
        names = [p.name for p in Path(path).parent.iterdir()]
        self.assertEqual(names, [f"{VID}.json.gz"])


class Reuse(unittest.TestCase):
    """load_rich(): a kept times file stands in for a second fetch only when
    it rebuilds the very text that was fetched."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.dict(os.environ, {ef.ENV_DIR: self.tmp.name})
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop(ef.ENV_REUSE, None)

    def test_the_kept_file_gives_back_what_was_fetched(self):
        r = rich(words=[{"start_ms": 1200, "text": "Tesla"}, {"start_ms": 1500, "text": " will"}],
                 has_word_level=True)
        ef.save_segments(VID, r)
        back = ef.load_rich(VID)
        self.assertEqual(back["text"], r["text"])
        self.assertEqual(back["status"], "ok")
        self.assertEqual(back["segments"], [
            {"start_ms": 1200, "duration_ms": 3000, "text": "Tesla will hit 500 by June."},
            {"start_ms": 4200, "duration_ms": 1500, "text": "I own it."}])
        self.assertEqual(back["words"], r["words"])
        self.assertTrue(back["has_word_level"])
        self.assertTrue(back["is_generated"])
        self.assertEqual(back["lang"], "en")
        self.assertEqual(back["fetched_at"], datetime(2026, 12, 23, 12, 0, 0))
        self.assertTrue(back["reused_from_disk"])
        # and it passes the gate without a new file
        self.assertTrue(ef.times_kept(VID, back))
        self.assertEqual(len(list((Path(self.tmp.name) / "segments" / "ab").iterdir())), 1)

    def test_text_joined_the_way_the_fetch_joins_it(self):
        # the fetch joins trimmed lines with one space and squeezes blanks
        lines = ["so  the\nstock", "is going", "to 500"]
        text_ = "so the stock is going to 500"
        ef.save_segments(VID, rich(text_=text_, segments=[
            {"start_ms": 1000 * i + 500, "duration_ms": 900, "text": t}
            for i, t in enumerate(lines)]))
        self.assertEqual(ef.load_rich(VID)["text"], text_)

    def test_no_file_no_reuse(self):
        self.assertIsNone(ef.load_rich(VID))
        self.assertIsNone(ef.load_rich(""))

    def test_a_file_that_does_not_rebuild_its_text_is_not_used(self):
        path = Path(ef.save_segments(VID, rich()))
        rec = read_gz(path)
        for change in ({"text_sha256": "0" * 64}, {"text_chars": 3}, {"video_id": "other"},
                       {"segments": rec["segments"][:1]}, {"segments": []}):
            with gzip.open(path, "wt", encoding="utf-8") as fh:
                json.dump({**rec, **change}, fh)
            self.assertIsNone(ef.load_rich(VID), change)
        path.write_bytes(b"not a gzip file")
        self.assertIsNone(ef.load_rich(VID))

    def test_a_file_without_real_line_times_is_not_used(self):
        ef.save_segments(VID, rich(text_="a b", segments=[
            {"start_ms": 0, "duration_ms": 0, "text": "a"},
            {"start_ms": 0, "duration_ms": 0, "text": "b"}]))
        self.assertIsNone(ef.load_rich(VID))

    def test_only_the_first_capture_is_used(self):
        ef.save_segments(VID, rich())
        ef.save_segments(VID, rich(text_="Tesla will hit 300 by June.", segments=[
            {"start_ms": 1200, "duration_ms": 3000, "text": "Tesla will hit 300 by June."}]))
        self.assertEqual(ef.load_rich(VID)["text"], rich()["text"])

    def test_off_switch_and_no_folder(self):
        ef.save_segments(VID, rich())
        with patch.dict(os.environ, {ef.ENV_REUSE: "off"}):
            self.assertIsNone(ef.load_rich(VID))
        with patch.dict(os.environ, {ef.ENV_DIR: ""}):
            self.assertIsNone(ef.load_rich(VID))


class StatusLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.dict(os.environ, {ef.ENV_DIR: self.tmp.name})
        p.start()
        self.addCleanup(p.stop)
        eng = create_engine("sqlite://")
        self.db = sessionmaker(bind=eng)()
        self.db.execute(text(
            "CREATE TABLE youtube_videos (youtube_video_id TEXT PRIMARY KEY, "
            "transcript_status TEXT, processed_at TIMESTAMP)"))
        self.db.execute(text(
            "CREATE TABLE work (id INTEGER PRIMARY KEY, note TEXT)"))
        self.db.commit()
        self.addCleanup(self.db.close)

    def lines(self):
        p = Path(self.tmp.name) / ef.STATUS_LOG_NAME
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

    def test_first_sighting_then_the_old_status_before_it_is_replaced(self):
        self.assertEqual(ef.previous_status(self.db, VID), (None, None))
        ef.log_status(VID, "en", None, None, seen_before=False, transcript_chars=900, predictions=2)
        self.db.execute(text(
            "INSERT INTO youtube_videos VALUES (:v, 'en', '2026-12-01 10:00:00')"), {"v": VID})
        self.db.commit()

        st, at = ef.previous_status(self.db, VID)
        self.assertEqual(st, "en")
        ef.log_status(VID, "video_unavailable", st, at, seen_before=True)

        first, second = self.lines()
        self.assertFalse(first["seen_before"])
        self.assertTrue(first["changed"])
        self.assertEqual((first["old_status"], first["new_status"]), (None, "en"))
        self.assertEqual(first["transcript_chars"], 900)
        self.assertEqual(first["predictions"], 2)
        self.assertEqual((second["old_status"], second["new_status"]), ("en", "video_unavailable"))
        self.assertTrue(second["old_at"].startswith("2026-12-01"))
        self.assertTrue(second["changed"])
        self.assertEqual(second["video_id"], VID)

    def test_a_repeat_of_the_same_status_is_logged_as_unchanged(self):
        ef.log_status(VID, "video_unavailable", "video_unavailable",
                      datetime(2026, 12, 20, 8, 0), seen_before=True)
        (line,) = self.lines()
        self.assertFalse(line["changed"])
        self.assertEqual(line["old_at"], "2026-12-20T08:00:00Z")

    def test_the_log_only_grows(self):
        for st in ("a", "b", "c"):
            ef.log_status(VID, st, None, None, seen_before=False)
        self.assertEqual([l["new_status"] for l in self.lines()], ["a", "b", "c"])

    def test_a_failing_read_does_not_undo_the_readers_uncommitted_work(self):
        # the reader has inserted calls and not committed yet
        self.db.execute(text("INSERT INTO work (note) VALUES ('uncommitted call')"))
        self.db.execute(text("DROP TABLE youtube_videos"))       # makes the read fail
        self.assertEqual(ef.previous_status(self.db, VID), (None, None))
        # still there, in the same open transaction
        self.assertEqual(self.db.execute(text("SELECT count(*) FROM work")).scalar(), 1)
        self.db.commit()
        self.assertEqual(self.db.execute(text("SELECT count(*) FROM work")).scalar(), 1)

    def test_previous_status_never_calls_rollback_on_the_session(self):
        db = MagicMock()
        db.execute.side_effect = RuntimeError("boom")
        self.assertEqual(ef.previous_status(db, VID), (None, None))
        db.rollback.assert_not_called()


class ReaderHooks(unittest.TestCase):
    """The reader calls the two functions at the right moments."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_record_processed_video_logs_before_it_overwrites(self):
        from jobs import youtube_channel_monitor as ycm
        eng = create_engine("sqlite://")
        db = sessionmaker(bind=eng)()
        self.addCleanup(db.close)
        db.execute(text(
            "CREATE TABLE youtube_videos (youtube_video_id TEXT PRIMARY KEY, channel_name TEXT, "
            "title TEXT, description TEXT, publish_date TIMESTAMP, predictions_extracted INTEGER, "
            "pipeline_version TEXT, transcript_status TEXT, transcript_chars INTEGER, "
            "processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"))
        db.execute(text(
            "INSERT INTO youtube_videos (youtube_video_id, channel_name, title, transcript_status, "
            "processed_at) VALUES (:v, 'ch', 't', 'en', '2026-11-30 09:00:00')"), {"v": VID})
        db.commit()
        with patch.dict(os.environ, {ef.ENV_DIR: self.tmp.name}):
            ycm._record_processed_video(db, VID, "ch", "t", "", "2026-11-29T00:00:00Z",
                                        "video_unavailable", 0, 0)
            db.commit()
        log = Path(self.tmp.name) / ef.STATUS_LOG_NAME
        (line,) = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual((line["old_status"], line["new_status"]), ("en", "video_unavailable"))
        self.assertTrue(line["old_at"].startswith("2026-11-30"))
        self.assertTrue(line["seen_before"])

    def test_record_processed_video_writes_no_file_when_off(self):
        from jobs import youtube_channel_monitor as ycm
        db = MagicMock()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ef.ENV_DIR, None)
            ycm._record_processed_video(db, VID, "ch", "t", "", "2026-11-29T00:00:00Z", "en", 10, 1)
        self.assertEqual(db.execute.call_count, 1)                 # the upsert only, as before
        self.assertEqual(list(Path(self.tmp.name).iterdir()), [])


class Trial(unittest.TestCase):
    """scripts/evidence_trial.check_one, the check run on real videos."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.dict(os.environ, {ef.ENV_DIR: self.tmp.name})
        p.start()
        self.addCleanup(p.stop)

    def test_a_good_transcript_passes_every_check(self):
        from scripts.evidence_trial import check_one
        r = check_one(VID, rich())
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["lines"], 2)
        self.assertEqual(r["last_start_s"], 4)

    def test_text_that_does_not_match_its_lines_fails(self):
        from scripts.evidence_trial import check_one
        r = check_one(VID, rich(text_="something else entirely"))
        self.assertFalse(r["same_text"])
        self.assertFalse(r["ok"])

    def test_times_going_backwards_fail(self):
        from scripts.evidence_trial import check_one
        r = check_one(VID, rich(text_="b a", segments=[
            {"start_ms": 9000, "duration_ms": 10, "text": "b"},
            {"start_ms": 1000, "duration_ms": 10, "text": "a"}]))
        self.assertFalse(r["times"])
        self.assertFalse(r["ok"])

    def test_refuses_the_live_folder(self):
        from scripts import evidence_trial
        with self.assertRaises(SystemExit):
            evidence_trial.main(["--dir", self.tmp.name, VID])


if __name__ == "__main__":
    unittest.main()
