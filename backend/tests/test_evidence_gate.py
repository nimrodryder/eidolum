"""The gate: video collection cannot run without keeping caption times.

The owner's rule (2026-12-25): "make sure the collection cannot happen
without it". Pinned here:

  - a reader refuses to start when EVIDENCE_DIR is unset or not writable, or
    when the reader code does not carry the gate lines;
  - a video whose caption times are not on disk is not passed to reading
    (classify_video is never called) and is not recorded, so it is tried
    again;
  - the launcher's preflight refuses on the same conditions;
  - the shared YouTube allowance (jobs/yt_share): stop file, one-minute gap,
    one daily budget with room kept for the priority fetch;
  - the hourly check reports a video that was read with no times on disk.

Temp folders only. No network, no database.
"""
import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from jobs import evidence_files as ef
from jobs import yt_share

BACKEND = Path(__file__).resolve().parents[1]
VID = "abcDEF12345"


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

    def env(self, **kv):
        """Set these variables (None removes one) for the rest of the test."""
        p = patch.dict(os.environ, {k: v for k, v in kv.items() if v is not None})
        p.start()
        self.addCleanup(p.stop)
        for k, v in kv.items():
            if v is None:
                os.environ.pop(k, None)


class TimesKept(_Tmp):
    def test_true_when_the_times_are_on_disk(self):
        self.env(EVIDENCE_DIR=str(self.dir), EVIDENCE_GATE=None)
        self.assertTrue(ef.times_kept(VID, rich()))
        self.assertTrue(ef.has_times(VID))
        self.assertFalse((self.dir / ef.HELD_LOG_NAME).exists())

    def test_held_when_the_folder_is_not_named(self):
        self.env(EVIDENCE_DIR=None, EVIDENCE_GATE=None)
        self.assertFalse(ef.times_kept(VID, rich()))

    def test_held_when_the_fetch_has_no_line_times(self):
        self.env(EVIDENCE_DIR=str(self.dir), EVIDENCE_GATE=None)
        self.assertFalse(ef.times_kept(VID, rich(segments=[])))
        zero = [{"start_ms": 0, "duration_ms": 0, "text": "a"},
                {"start_ms": 0, "duration_ms": 0, "text": "b"}]
        self.assertFalse(ef.times_kept(VID, rich(segments=zero)))
        self.assertFalse(ef.has_times(VID))            # nothing written that looks like times
        lines = [json.loads(x) for x in
                 (self.dir / ef.HELD_LOG_NAME).read_text(encoding="utf-8").splitlines()]
        self.assertEqual([x["video_id"] for x in lines], [VID, VID])
        self.assertIn("without line times", lines[0]["reason"])

    def test_held_when_the_file_cannot_be_written(self):
        blocker = self.dir / "not_a_folder"
        blocker.write_text("x")
        self.env(EVIDENCE_DIR=str(blocker / "evidence"), EVIDENCE_GATE=None)
        self.assertFalse(ef.times_kept(VID, rich()))   # and no exception

    def test_times_kept_earlier_still_count(self):
        self.env(EVIDENCE_DIR=str(self.dir), EVIDENCE_GATE=None)
        self.assertTrue(ef.times_kept(VID, rich()))
        self.assertTrue(ef.times_kept(VID, rich(segments=[])))
        self.assertTrue(ef.text_without_times(VID))

    def test_plain_text_with_no_times_on_disk_is_held(self):
        self.env(EVIDENCE_DIR=str(self.dir), EVIDENCE_GATE=None)
        self.assertFalse(ef.text_without_times(VID))

    def test_gate_off_is_the_way_back(self):
        self.env(EVIDENCE_DIR=None, EVIDENCE_GATE="off")
        self.assertTrue(ef.times_kept(VID, rich()))
        self.assertTrue(ef.text_without_times(VID))
        self.assertIsNone(ef.require_ready("test"))

    def test_withheld_carries_nothing_to_read(self):
        w = ef.withheld(rich())
        self.assertEqual((w["text"], w["segments"], w["status"]), ("", [], ef.HELD_STATUS))
        self.assertFalse(w["status"].startswith("error"))


class RequireReady(_Tmp):
    def test_refuses_without_the_folder(self):
        self.env(EVIDENCE_DIR=None, EVIDENCE_GATE=None)
        with self.assertRaises(ef.EvidenceNotReady):
            ef.require_ready("test")

    def test_refuses_a_folder_it_cannot_write(self):
        blocker = self.dir / "file"
        blocker.write_text("x")
        self.env(EVIDENCE_DIR=str(blocker / "evidence"), EVIDENCE_GATE=None)
        with self.assertRaises(ef.EvidenceNotReady):
            ef.require_ready("test")

    def test_passes_and_leaves_no_probe_file(self):
        self.env(EVIDENCE_DIR=str(self.dir), EVIDENCE_GATE=None)
        self.assertEqual(ef.require_ready("test"), self.dir)
        self.assertEqual(list((self.dir / "segments").iterdir()), [])

    def test_refuses_reader_code_without_the_gate_lines(self):
        self.env(EVIDENCE_DIR=str(self.dir), EVIDENCE_GATE=None)
        with patch.dict(ef._GATE_MARKS, {"_process_one_video": ("no_such_gate_call(",)}):
            with self.assertRaises(ef.EvidenceNotReady):
                ef.require_ready("test")
        with patch.dict(ef._GATE_MARKS, {"no_such_function": ("x",)}):
            with self.assertRaises(ef.EvidenceNotReady):
                ef.require_ready("test")

    def test_own_file_must_carry_its_marks(self):
        self.env(EVIDENCE_DIR=str(self.dir), EVIDENCE_GATE=None)
        own = self.dir / "reader.py"
        own.write_text("gate()\ngate()\n")
        ef.require_ready("t", own_source=str(own), own_marks=("gate(::2",))
        with self.assertRaises(ef.EvidenceNotReady):
            ef.require_ready("t", own_source=str(own), own_marks=("gate(::3",))
        with self.assertRaises(ef.EvidenceNotReady):
            ef.require_ready("t", own_source=str(self.dir / "gone.py"), own_marks=("gate(",))


class ReaderGate(_Tmp):
    """The production per-video function. Each of these fails on the reader
    as it was before the gate (classify_video is then called)."""

    class _Reached(Exception):
        pass

    def _run(self, fetched, plain=("", "no_transcript")):
        from jobs import youtube_channel_monitor as ycm
        classify = MagicMock(side_effect=self._Reached("classify_video was called"))
        with patch.object(ycm, "fetch_transcript_with_timestamps", return_value=fetched), \
             patch.object(ycm, "fetch_transcript", return_value=plain), \
             patch.object(ycm, "classify_video", classify), \
             patch("jobs.video_transcript_store.capture_transcript", MagicMock()):
            try:
                result = ycm._process_one_video(
                    MagicMock(), "ch", "UC1", VID, "title", "2026-12-20T10:00:00Z",
                    __import__("collections").defaultdict(int))
            except self._Reached:
                result = "REACHED_READING"
        return result, classify

    def test_a_video_is_not_read_when_the_folder_is_not_named(self):
        self.env(EVIDENCE_DIR=None, EVIDENCE_GATE=None)
        result, classify = self._run(rich())
        # not read; what is recorded for it is pinned in test_evidence_server.py
        self.assertIn(result, ((0, 0, ef.HELD_STATUS), (0, 0, ef.HANDED_OVER_STATUS)))
        classify.assert_not_called()

    def test_a_video_is_not_read_when_its_fetch_has_no_times(self):
        self.env(EVIDENCE_DIR=str(self.dir), EVIDENCE_GATE=None)
        result, classify = self._run(rich(segments=[]))
        self.assertEqual(result, (0, 0, ef.HELD_STATUS))
        classify.assert_not_called()

    def test_plain_text_is_not_read(self):
        self.env(EVIDENCE_DIR=str(self.dir), EVIDENCE_GATE=None)
        result, classify = self._run({"status": "error: X", "text": ""},
                                     plain=("some words with no times", "en"))
        self.assertEqual(result, (0, 0, ef.HELD_STATUS))
        classify.assert_not_called()

    def test_a_video_with_times_on_disk_goes_on_to_reading(self):
        self.env(EVIDENCE_DIR=str(self.dir), EVIDENCE_GATE=None)
        result, classify = self._run(rich())
        self.assertEqual(result, "REACHED_READING")
        self.assertTrue(ef.has_times(VID))

    def test_a_held_video_is_not_recorded(self):
        from jobs import youtube_channel_monitor as ycm
        self.env(EVIDENCE_DIR=str(self.dir), EVIDENCE_GATE=None)
        db = MagicMock()
        ycm._record_processed_video(db, VID, "ch", "t", "", "2026-12-20T10:00:00Z",
                                    ef.HELD_STATUS, 0, 0)
        db.execute.assert_not_called()
        self.assertFalse((self.dir / ef.STATUS_LOG_NAME).exists())


class StartRefusal(_Tmp):
    READER = "scripts/cc_recover_classifier_errors.py"

    def _preflight(self, env_extra, *args):
        env = {k: v for k, v in os.environ.items()
               if k not in ("EVIDENCE_DIR", "EVIDENCE_GATE", "YT_SHARE_DIR")}
        env.update(env_extra)
        return subprocess.run(
            [sys.executable, "scripts/evidence_preflight.py", "--reader", self.READER, *args],
            cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)

    def test_preflight_refuses_without_the_folder(self):
        r = self._preflight({})
        self.assertEqual(r.returncode, 78, r.stdout + r.stderr)
        self.assertIn("REFUSED", r.stdout)

    def test_preflight_refuses_with_the_gate_switched_off(self):
        r = self._preflight({"EVIDENCE_DIR": str(self.dir), "EVIDENCE_GATE": "off"})
        self.assertEqual(r.returncode, 78, r.stdout + r.stderr)

    def test_preflight_needs_the_shared_folder_when_asked(self):
        r = self._preflight({"EVIDENCE_DIR": str(self.dir)}, "--need-share")
        self.assertEqual(r.returncode, 78, r.stdout + r.stderr)
        r = self._preflight({"EVIDENCE_DIR": str(self.dir), "YT_SHARE_DIR": str(self.dir)},
                            "--need-share")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_preflight_refuses_a_reader_without_the_gate(self):
        bare = self.dir / "bare_reader.py"
        bare.write_text("print('a reader with no gate')\n")
        env = {k: v for k, v in os.environ.items() if k not in ("EVIDENCE_GATE",)}
        env["EVIDENCE_DIR"] = str(self.dir)
        r = subprocess.run([sys.executable, "scripts/evidence_preflight.py", "--reader", str(bare)],
                           cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 78, r.stdout + r.stderr)

    def test_the_reader_itself_refuses_to_start(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("EVIDENCE_DIR", "EVIDENCE_GATE", "DATABASE_URL",
                            "RECOVERY_DATABASE_URL")}
        env["RECOVERY_CHECKPOINT_DIR"] = str(self.dir)
        r = subprocess.run([sys.executable, self.READER, "--limit", "1",
                            "--checkpoint-path", str(self.dir / "cp.json")],
                           cwd=BACKEND, env=env, capture_output=True, text=True, timeout=180)
        self.assertEqual(r.returncode, 78, r.stdout[-800:] + r.stderr[-800:])
        self.assertIn("NOT STARTING", r.stdout)


class Share(_Tmp):
    NOW = datetime(2026, 12, 25, 12, 0, 0, tzinfo=timezone.utc)

    def setUp(self):
        super().setUp()
        self.env(YT_SHARE_DIR=str(self.dir), YT_SHARE_DAILY_BUDGET=None, YT_SHARE_MIN_GAP_S=None)

    def _lines(self, n, who="captions", at=None):
        at = at or (self.NOW - timedelta(hours=1))
        for i in range(n):
            yt_share.note_request(who, f"v{i}", at)

    def test_off_without_the_folder(self):
        self.env(YT_SHARE_DIR=None)
        self.assertEqual(yt_share.may_request("worker")[:2], (True, "off"))
        self.assertTrue(yt_share.take_turn("worker", VID))
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_one_minute_gap_after_anyones_request(self):
        yt_share.note_request("captions", "v", self.NOW - timedelta(seconds=20))
        ok, why, wait = yt_share.may_request("worker", self.NOW)
        self.assertEqual((ok, why), (False, "gap"))
        self.assertAlmostEqual(wait, 40, delta=1)
        self.assertTrue(yt_share.may_request("worker", self.NOW + timedelta(seconds=41))[0])

    # A line exactly as the caption fetch wrote it on the collection PC on
    # 2026-12-25. The first version read only times ending in "Z", so the gap
    # rule ignored every request of the caption fetch (found on the PC before
    # the reader was started).
    CAPTION_LINE = ('{"at": "2026-12-25T16:24:25+00:00", "who": "captions", '
                    '"video_id": "fRMSeZ7L2u0"}')

    def _raw_line(self, line, day="2026-12-25"):
        folder = self.dir / yt_share.REQUESTS_DIR
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / f"{day}.jsonl", "a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def test_gap_after_a_line_written_by_the_caption_fetch(self):
        self._raw_line(self.CAPTION_LINE)
        now = datetime(2026, 12, 25, 16, 24, 45, tzinfo=timezone.utc)
        ok, why, wait = yt_share.may_request("worker", now)
        self.assertEqual((ok, why), (False, "gap"))
        self.assertAlmostEqual(wait, 40, delta=1)
        self.assertTrue(yt_share.may_request("worker", now + timedelta(seconds=41))[0])

    def test_every_spelling_of_the_time_is_read(self):
        want = datetime(2026, 12, 25, 16, 24, 25, tzinfo=timezone.utc)
        for text in ("2026-12-25T16:24:25Z", "2026-12-25T16:24:25+00:00",
                     "2026-12-25T18:24:25+02:00", "2026-12-25T16:24:25",
                     "2026-12-25 16:24:25+00:00"):
            self.assertEqual(yt_share._parse_at(text), want, text)
        self.assertEqual(yt_share._parse_at("2026-12-25T16:24:25.500000+00:00"),
                         want + timedelta(milliseconds=500))
        for text in ("", None, "yesterday", 12):
            self.assertIsNone(yt_share._parse_at(text), text)

    def test_both_programs_lines_in_one_file(self):
        self._raw_line(self.CAPTION_LINE)
        at = datetime(2026, 12, 25, 16, 30, 0, tzinfo=timezone.utc)
        self.assertTrue(yt_share.note_request("worker", VID, at))
        rows = yt_share._read_day(self.dir, at)
        self.assertEqual([who for _, who in rows], ["captions", "worker"])
        self.assertTrue(all(t is not None for t, _ in rows))
        self.assertEqual(yt_share.may_request("captions", at + timedelta(seconds=30))[1], "gap")

    def test_an_unreadable_newest_line_stops_requests(self):
        self._raw_line(self.CAPTION_LINE)
        self._raw_line('{"at": "soon", "who": "captions", "video_id": "x"}')
        now = datetime(2026, 12, 25, 17, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(yt_share.may_request("worker", now)[:2], (False, "error"))
        self._raw_line(self.CAPTION_LINE.replace("16:24:25", "16:40:00"))
        self.assertTrue(yt_share.may_request("worker", now)[0])

    def test_gap_holds_across_midnight(self):
        yt_share.note_request("captions", "v", datetime(2026, 12, 24, 23, 59, 50,
                                                        tzinfo=timezone.utc))
        now = datetime(2026, 12, 25, 0, 0, 5, tzinfo=timezone.utc)
        self.assertEqual(yt_share.may_request("worker", now)[1], "gap")

    def test_one_daily_budget_for_both(self):
        self._lines(100, "captions")
        self._lines(50, "worker")
        self.assertEqual(yt_share.may_request("worker", self.NOW)[1], "budget")
        self.assertEqual(yt_share.may_request("captions", self.NOW)[1], "budget")

    def test_the_worker_leaves_room_for_the_priority_fetch(self):
        self._lines(100)
        (self.dir / yt_share.PRIORITY_FILE).write_text("112\n")
        # 12 hours left = 72 caption slots; 100 + 72 is over 150.
        self.assertEqual(yt_share.may_request("worker", self.NOW)[1], "budget")
        self.assertTrue(yt_share.may_request("captions", self.NOW)[0])
        # With 30 minutes left only 3 slots are kept: 100 + 3 is under 150.
        late = self.NOW.replace(hour=23, minute=30)
        self.assertTrue(yt_share.may_request("worker", late)[0])
        # Priority list done: the worker goes first.
        (self.dir / yt_share.PRIORITY_FILE).write_text("0\n")
        self.assertTrue(yt_share.may_request("worker", self.NOW)[0])

    def test_an_unreadable_priority_file_keeps_every_slot_the_fetch_could_use(self):
        self._lines(100)
        self.assertTrue(yt_share.may_request("worker", self.NOW)[0])       # no file: free
        (self.dir / yt_share.PRIORITY_FILE).write_text("many\n")
        # 12 hours left = 72 slots, all kept: 100 + 72 is over 150.
        self.assertEqual(yt_share.may_request("worker", self.NOW)[1], "budget")

    def test_a_broken_line_still_counts_as_a_request(self):
        self._raw_line("not json")
        self._lines(149)
        self.assertEqual(yt_share.may_request("captions", self.NOW)[1], "budget")

    def test_stop_file_stops_everyone_and_the_first_writer_wins(self):
        yt_share.mark_blocked("captions", "v1", "IpBlocked")
        yt_share.mark_blocked("worker", "v2", "error: RequestBlocked")
        first = json.loads((self.dir / yt_share.BLOCK_FILE).read_text())
        self.assertEqual((first["who"], first["video_id"]), ("captions", "v1"))
        self.assertTrue(yt_share.blocked())
        self.assertEqual(yt_share.may_request("worker")[1], "blocked")
        self.assertFalse(yt_share.take_turn("worker", VID))
        self.assertFalse((self.dir / yt_share.REQUESTS_DIR).exists()
                         and any((self.dir / yt_share.REQUESTS_DIR).glob("*.jsonl")))

    def test_take_turn_writes_the_line_before_the_request(self):
        self.assertTrue(yt_share.take_turn("worker", VID))
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        (line,) = (self.dir / yt_share.REQUESTS_DIR / f"{day}.jsonl").read_text().splitlines()
        self.assertEqual(json.loads(line)["who"], "worker")
        # the next one must wait out the gap; with no time allowed it is refused
        self.assertFalse(yt_share.take_turn("worker", "other", max_wait_s=0, sleep=lambda s: None))

    def test_take_turn_waits_out_a_short_gap(self):
        yt_share.note_request("captions", "v", datetime.now(timezone.utc) - timedelta(seconds=58))
        slept = []
        import time as _t
        self.assertTrue(yt_share.take_turn(
            "worker", VID, sleep=lambda s: (slept.append(s), _t.sleep(min(s, 2.5)))))
        self.assertTrue(slept)

    def test_wait_until_free_ends_when_the_stop_file_goes(self):
        yt_share.mark_blocked("captions", "v1", "IpBlocked")
        said = []

        def fake_sleep(_s):
            (self.dir / yt_share.BLOCK_FILE).unlink()

        self.assertTrue(yt_share.wait_until_free("worker", sleep=fake_sleep, log=said.append))
        self.assertEqual(len(said), 1)
        self.assertIn("YT_BLOCKED", said[0])


class Hourly(_Tmp):
    def setUp(self):
        super().setUp()
        self.env(EVIDENCE_DIR=str(self.dir), EVIDENCE_GATE=None)
        self.now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
        self.log = self.dir / "progress.log"

    def test_reports_a_video_read_without_times(self):
        from scripts import evidence_hourly as eh
        ef.times_kept("goodvideo01", rich())
        self.log.write_text(
            "2026-12-25 17:00:00 [recover] video=goodvideo01 -> ok_inserted, 2 preds (attempt 1)\n"
            "2026-12-25 17:10:00 [recover] video=badvideo002 -> ok_no_predictions, 0 preds (attempt 1)\n"
            "2026-12-25 17:20:00 [recover] video=novideo0003 -> video_unavailable, 0 preds (attempt 1)\n"
            "2026-12-23 09:00:00 [recover] video=oldvideo004 -> ok_inserted, 1 preds (attempt 1)\n")
        r = eh.check(self.log, 24, self.now)
        self.assertEqual((r["read"], r["with_times"], r["missing"]), (2, 1, ["badvideo002"]))
        self.assertTrue(eh.status_line(r).split(" ", 1)[1].startswith("ALERT"))
        # reads from before the gate was switched on are not a fault
        r = eh.check(self.log, 24, self.now,
                     not_before=datetime(2026, 12, 25, 17, 15, 0, tzinfo=timezone.utc))
        self.assertEqual((r["read"], r["missing"]), (0, []))

    def test_all_good_is_ok_and_a_missing_log_is_not_ok(self):
        from scripts import evidence_hourly as eh
        ef.times_kept("goodvideo01", rich())
        self.log.write_text(
            "2026-12-25 17:00:00 [recover] video=goodvideo01 -> ok_inserted, 2 preds (attempt 1)\n")
        self.assertIn(" ok:", eh.status_line(eh.check(self.log, 24, self.now)))
        r = eh.check(self.dir / "gone.log", 24, self.now)
        self.assertTrue(r["problem"])
        status, alert = self.dir / "s.txt", self.dir / "a.txt"
        rc = eh.main(["--worker-log", str(self.dir / "gone.log"),
                      "--status-file", str(status), "--alert-file", str(alert)])
        self.assertEqual(rc, 1)
        self.assertIn("CANNOT CHECK", status.read_text())
        self.assertTrue(alert.exists())

    def test_export_writes_the_caption_shape_once(self):
        from scripts import evidence_hourly as eh
        ef.times_kept(VID, rich())
        out = self.dir / "timed_captions"
        self.assertEqual(eh.export(out), 1)
        doc = json.loads((out / f"{VID}.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["segments"][0],
                         {"text": "Tesla will hit 500 by June.", "start": 1.2, "duration": 3.0})
        self.assertEqual(doc["text"], "Tesla will hit 500 by June. I own it.")
        (out / f"{VID}.json").write_text("theirs")
        self.assertEqual(eh.export(out), 0)                       # never replaced
        self.assertEqual((out / f"{VID}.json").read_text(), "theirs")

    # the reader itself: gone for over two hours is a fault
    def _proc(self, *cmdlines):
        root = self.dir / "proc"
        for i, parts in enumerate(cmdlines, start=100):
            (root / str(i)).mkdir(parents=True)
            (root / str(i) / "cmdline").write_bytes(b"\0".join(p.encode() for p in parts) + b"\0")
        (root / "self").mkdir(parents=True, exist_ok=True)
        return root

    def test_the_reader_is_found_by_its_script_name_only(self):
        from scripts import evidence_hourly as eh
        reader = ["/usr/bin/python3", "backend/scripts/cc_recover_classifier_errors.py",
                  "--checkpoint-path", "x"]
        self.assertTrue(eh.reader_alive(self._proc(["bash", "launch_worker.sh"], reader)))
        self.tmp.cleanup(); self.dir.mkdir()
        # an editor or a tail on the same file is not the reader
        self.assertFalse(eh.reader_alive(self._proc(
            ["tail", "-f", "cc_recover_classifier_errors.py"],
            ["python3", "other.py", "--note", "about cc_recover_classifier_errors.py"])))
        self.assertIsNone(eh.reader_alive(self.dir / "no_such_proc"))

    def test_a_reader_gone_for_over_two_hours_is_a_fault(self):
        from scripts import evidence_hourly as eh
        ops = self.dir / "ops"
        ops.mkdir()
        t = self.now
        self.assertIsNone(eh.reader_state(ops, t, alive=True)["fault"])
        st = eh.reader_state(ops, t + timedelta(hours=1), alive=False)
        self.assertEqual((st["down_hours"], st["fault"]), (1.0, None))
        st = eh.reader_state(ops, t + timedelta(hours=2, minutes=30), alive=False)
        self.assertEqual(st["down_hours"], 2.5)
        self.assertIn("not been running for 2.5 h", st["fault"])
        self.assertEqual(st["last_seen"], "2026-12-25T18:00:00Z")
        # stopped on purpose is said, and is not a fault
        (ops / "recovery.disabled").write_text("")
        st = eh.reader_state(ops, t + timedelta(hours=9), alive=False)
        self.assertTrue(st["stopped_on_purpose"])
        self.assertIsNone(st["fault"])
        # back again: the clock starts over
        (ops / "recovery.disabled").unlink()
        self.assertIsNone(eh.reader_state(ops, t + timedelta(hours=10), alive=True)["fault"])
        self.assertIsNone(eh.reader_state(ops, t + timedelta(hours=11), alive=False)["fault"])

    def test_a_reader_never_seen_counts_from_the_first_check(self):
        from scripts import evidence_hourly as eh
        ops = self.dir / "ops"
        ops.mkdir()
        self.assertIsNone(eh.reader_state(ops, self.now, alive=False)["fault"])
        self.assertTrue(eh.reader_state(ops, self.now + timedelta(hours=3), alive=False)["fault"])

    def test_the_shared_stop_file_and_an_unreadable_process_list_are_faults(self):
        from scripts import evidence_hourly as eh
        ops = self.dir / "ops"
        ops.mkdir()
        (ops / "YT_BLOCKED").write_text("{}")
        st = eh.reader_state(ops, self.now, alive=True)
        self.assertIn("YouTube stop file", st["fault"])
        (ops / "YT_BLOCKED").unlink()
        st = eh.reader_state(ops, self.now, proc_root=self.dir / "no_such_proc")
        self.assertIn("process list", st["fault"])

    def test_main_reports_a_missing_reader_and_writes_the_result_file(self):
        from scripts import evidence_hourly as eh
        ops = self.dir / "ops"
        ops.mkdir()
        self.log.write_text("")
        (self.dir / eh.SEEN_NAME).write_text(json.dumps({"last_seen": "2026-12-20T00:00:00Z"}))
        status, alert, rep = self.dir / "s.txt", self.dir / "a.txt", self.dir / "r.json"
        with patch.object(eh, "reader_alive", return_value=False):
            rc = eh.main(["--worker-log", str(self.log), "--ops-dir", str(ops),
                          "--status-file", str(status), "--alert-file", str(alert),
                          "--report-json", str(rep)])
        self.assertEqual(rc, 1)
        self.assertIn("ALERT", status.read_text())
        self.assertIn("READER: the video reader has not been running", alert.read_text())
        doc = json.loads(rep.read_text())
        self.assertFalse(doc["reader"]["alive"])
        self.assertEqual(doc["missing_n"], 0)
        with patch.object(eh, "reader_alive", return_value=True):
            rc = eh.main(["--worker-log", str(self.log), "--ops-dir", str(ops),
                          "--status-file", str(status), "--report-json", str(rep)])
        self.assertEqual(rc, 0)
        self.assertIn("reader running", status.read_text())

    def test_the_report_row_carries_the_check_and_its_time(self):
        from scripts import evidence_report as er
        value = json.loads(er.build_value(
            {"at": "2026-12-25T18:47:00Z", "read": 3, "with_times": 3, "missing": [],
             "missing_n": 0, "held": 0, "problem": None, "hours": 24,
             "reader": {"alive": True}, "something_else": "dropped"}, self.now))
        self.assertEqual(value["reported_at"], "2026-12-25T18:00:00Z")
        self.assertEqual(value["read"], 3)
        self.assertNotIn("something_else", value)
        bad = self.dir / "bad.json"
        bad.write_text("{")
        self.assertEqual(er.main(["--json", str(bad)]), 1)
        good = self.dir / "good.json"
        good.write_text("{}")
        with patch.dict(os.environ, {"DATABASE_URL": "", "DATABASE_PUBLIC_URL": ""}):
            self.assertEqual(er.main(["--json", str(good)]), 1)
            # a dry run needs the same address the real run needs
            self.assertEqual(er.main(["--json", str(good), "--dry-run"]), 1)


class ReuseInTheReader(unittest.TestCase):
    """The reader looks for a kept times file before it asks YouTube."""

    def test_the_kept_file_is_tried_before_the_request(self):
        # works on the repository's reader and on the collection PC's own copy
        import re
        src = (BACKEND / "scripts" / "cc_recover_classifier_errors.py").read_text(encoding="utf-8")
        start = re.search(r"for vid in \(\[\] if \w+ else batch_ids\):", src)
        self.assertIsNotNone(start)
        loop = src[start.start():]
        loop = loop[:loop.index("# Trim the batch to a char budget")]
        kept = loop.index("_kept = evidence_files.load_rich(vid)")
        turn = loop.index('yt_share.take_turn("worker", vid')
        fetch = loop.index("fetch_transcript_guarded(vid)")
        self.assertLess(kept, turn)
        self.assertLess(turn, fetch)
        # no turn, no request and no pause for a video taken from disk
        self.assertRegex(loop[kept:turn], r"if \w+ and _kept is None:")
        self.assertIn("if _kept is None:", loop[turn:fetch])
        self.assertRegex(loop[fetch:], r"_kept is None:\n\s+time\.sleep\(TRANSCRIPT_FETCH_PACING\)")
        # the gate still runs on what was taken from disk
        self.assertLess(fetch, loop.index("evidence_files.times_kept(vid, _d)"))


if __name__ == "__main__":
    unittest.main()
