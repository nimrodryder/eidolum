"""The count of processes that hold a database address in their ARGUMENTS
(scripts/evidence_hourly.py, ops/pc/argv_address_scan.py, the health email
line). Every address here is made up.

Two shapes come from the collection machine:
  * 2026-12-26: the watchdog's launching shell held the whole address, with
    the password, in its arguments for as long as the reader ran. Must count.
  * 2026-12-27 10:51 UTC: a command held only a variable's NAME
    (DATABASE_URL="$DATABASE_PUBLIC_URL" inside single quotes). The first
    scan flagged it; that was a false alarm. Must NOT count.
"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from scripts import evidence_hourly as eh  # noqa: E402
from scripts import evidence_report as er  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
SECRET = "s3cretPW"
HOST = "db.example.test"
FULL = f"postgresql://appuser:{SECRET}@{HOST}:5432/app?sslmode=require"

WATCHDOG_SHELL = ["bash", "-c",
                  f"cd /x && env RECOVERY_DATABASE_URL='{FULL}' railway run -s svc "
                  "bash launch_worker.sh /x/checkpoint.json"]
NAME_ONLY = ["railway", "run", "--service", "Postgres", "--", "bash", "-c",
             'export DATABASE_URL="$DATABASE_PUBLIC_URL"; exec python3 count.py']
NAME_ONLY_NODE = ["node", "/usr/bin/railway"] + NAME_ONLY[1:]
NO_PASSWORD = ["python3", "t.py", "--url", "postgresql+psycopg2://tester@/postgres?host=/tmp/s"]
SCHEME_WORD = ["grep", "-c", "postgresql://", "notes.txt"]
UNEXPANDED = ["bash", "-c", 'psql "postgres://$PGUSER@$PGHOST/app"']
PLAIN = ["python3", "backend/scripts/cc_recover_classifier_errors.py", "--checkpoint-path", "x"]


def scan_file():
    spec = importlib.util.spec_from_file_location(
        "argv_address_scan", REPO / "ops" / "pc" / "argv_address_scan.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Proc(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.n = 0

    def proc(self, *cmdlines, names=None):
        self.n += 1
        root = self.dir / f"proc{self.n}"
        for i, parts in enumerate(cmdlines):
            d = root / str(100 + i)
            d.mkdir(parents=True)
            (d / "cmdline").write_bytes(b"\0".join(p.encode() for p in parts) + b"\0")
            name = names[i] if names else os.path.basename(parts[0])
            (d / "comm").write_text(name + "\n")
        (root / "self").mkdir(parents=True, exist_ok=True)      # not a number: ignored
        return root

    def assertNoSecret(self, *texts):
        for t in texts:
            for piece in (SECRET, HOST, "appuser", "sslmode", "checkpoint.json"):
                self.assertNotIn(piece, t)


class WhatCounts(_Proc):
    def both(self, root):
        return eh.address_in_arguments(root, me=-1)["count"], len(scan_file().scan(str(root), me=-1))

    def test_the_watchdog_shape_counts_with_its_password(self):
        root = self.proc(PLAIN, WATCHDOG_SHELL)
        got = eh.address_in_arguments(root, me=-1)
        self.assertEqual(got, {"count": 1, "with_password": 1, "programs": ["bash"]})
        self.assertEqual(scan_file().scan(str(root), me=-1), [(101, "bash", True)])

    def test_a_variable_name_alone_is_not_an_address(self):
        root = self.proc(NAME_ONLY, NAME_ONLY_NODE, PLAIN)
        self.assertEqual(self.both(root), (0, 0))

    def test_an_address_without_a_password_counts_and_says_so(self):
        root = self.proc(NO_PASSWORD)
        self.assertEqual(eh.address_in_arguments(root, me=-1),
                         {"count": 1, "with_password": 0, "programs": ["python3"]})
        self.assertEqual(scan_file().scan(str(root), me=-1), [(100, "python3", False)])

    def test_the_bare_scheme_word_and_an_unexpanded_reference_do_not_count(self):
        self.assertEqual(self.both(self.proc(SCHEME_WORD, UNEXPANDED)), (0, 0))

    def test_the_two_files_use_the_same_patterns_and_agree(self):
        sf = scan_file()
        self.assertEqual(sf.ADDRESS.pattern, eh.ADDRESS.pattern)
        self.assertEqual(sf.ADDRESS_WITH_PASSWORD.pattern, eh.ADDRESS_WITH_PASSWORD.pattern)
        root = self.proc(PLAIN, WATCHDOG_SHELL, NAME_ONLY, NO_PASSWORD, SCHEME_WORD, UNEXPANDED)
        self.assertEqual(self.both(root), (2, 2))

    def test_the_scanning_process_itself_is_skipped(self):
        root = self.proc(WATCHDOG_SHELL)
        self.assertEqual(eh.address_in_arguments(root, me=100)["count"], 0)

    def test_an_unreadable_process_list_is_not_zero(self):
        got = eh.address_in_arguments(self.dir / "no_such_proc")
        self.assertIsNone(got["count"])
        self.assertIn("cannot read the process list",
                      eh.address_state(None, 24, proc_root=self.dir / "no_such_proc")["fault"])

    def test_a_process_that_ends_during_the_scan_is_skipped(self):
        root = self.proc(WATCHDOG_SHELL, PLAIN)
        (root / "101" / "cmdline").unlink()
        self.assertEqual(eh.address_in_arguments(root, me=-1)["count"], 1)

    def test_program_names_are_short_and_plain(self):
        root = self.proc(WATCHDOG_SHELL, names=[f"odd name;{SECRET}{SECRET}{SECRET}"])
        (name,) = eh.address_in_arguments(root, me=-1)["programs"]
        self.assertLessEqual(len(name), 20)
        self.assertRegex(name, r"^[A-Za-z0-9._+?-]+$")


class NothingOfTheArgumentsLeaves(_Proc):
    def test_result_status_row_and_sample_hold_no_part_of_the_arguments(self):
        root = self.proc(WATCHDOG_SHELL, NO_PASSWORD)
        samples = self.dir / "samples.jsonl"
        now = datetime(2026, 12, 27, 11, 0, 0, tzinfo=timezone.utc)
        eh.address_sample(samples, now, proc_root=root)
        state = eh.address_state(samples, 24, now, proc_root=root)
        r = {"at": "2026-12-27T11:00:00Z", "hours": 24, "read": 1, "with_times": 1,
             "missing": [], "held": 0, "problem": None, "arguments": state}
        self.assertNoSecret(json.dumps(state), eh.status_line(r), samples.read_text(),
                            er.build_value(r, now))
        self.assertEqual(sorted(json.loads(samples.read_text())),
                         ["at", "count", "programs", "with_password"])

    def test_the_scan_file_prints_names_and_counts_only(self):
        sf = scan_file()
        root = self.proc(WATCHDOG_SHELL, NO_PASSWORD, NAME_ONLY)
        out = io.StringIO()
        hits = sf.scan(str(root), me=-1)
        with patch.object(sf, "scan", return_value=hits), redirect_stdout(out):
            rc = sf.main()
        self.assertEqual(rc, 1)
        self.assertNoSecret(out.getvalue())
        self.assertIn("WITH a password", out.getvalue())
        self.assertIn("processes with a database address in their arguments: 2", out.getvalue())
        with patch.object(sf, "scan", return_value=[]), redirect_stdout(io.StringIO()) as quiet:
            self.assertEqual(sf.main(), 0)
        self.assertIn(": 0", quiet.getvalue())


class SamplerAndWindow(_Proc):
    def setUp(self):
        super().setUp()
        self.now = datetime(2026, 12, 27, 11, 47, 0, tzinfo=timezone.utc)
        self.samples = self.dir / "ev" / "address_in_arguments.jsonl"

    def test_the_sampler_writes_only_when_it_finds_one(self):
        eh.address_sample(self.samples, self.now, proc_root=self.proc(PLAIN, NAME_ONLY))
        self.assertFalse(self.samples.exists())
        eh.address_sample(self.samples, self.now, proc_root=self.proc(WATCHDOG_SHELL))
        eh.address_sample(self.samples, self.now + timedelta(minutes=1),
                          proc_root=self.proc(WATCHDOG_SHELL))
        self.assertEqual(len(self.samples.read_text().splitlines()), 2)

    def test_a_job_that_ran_for_a_minute_hours_ago_is_still_reported(self):
        eh.address_sample(self.samples, self.now - timedelta(hours=5),
                          proc_root=self.proc(WATCHDOG_SHELL))
        st = eh.address_state(self.samples, 24, self.now, proc_root=self.proc(PLAIN))
        self.assertEqual((st["now"], st["samples"], st["samples_with_password"]), (0, 1, 1))
        self.assertEqual(st["last_seen"], "2026-12-27T06:47:00Z")
        self.assertEqual(st["programs_seen"], ["bash"])
        self.assertIn("seen in 1 minute sample(s) in the last 24 h", st["fault"])

    def test_samples_older_than_the_window_are_not_counted(self):
        eh.address_sample(self.samples, self.now - timedelta(hours=25),
                          proc_root=self.proc(WATCHDOG_SHELL))
        st = eh.address_state(self.samples, 24, self.now, proc_root=self.proc(PLAIN))
        self.assertEqual(st["samples"], 0)
        self.assertIsNone(st["fault"])

    def test_no_sample_file_and_nothing_running_is_clean(self):
        st = eh.address_state(self.samples, 24, self.now, proc_root=self.proc(PLAIN, NAME_ONLY))
        self.assertIsNone(st["fault"])
        self.assertEqual(st["now"], 0)

    def test_running_now_is_a_fault_with_the_program_name(self):
        st = eh.address_state(self.samples, 24, self.now, proc_root=self.proc(WATCHDOG_SHELL))
        self.assertIn("1 running process(es) hold a database address", st["fault"])
        self.assertIn("1 with a password; programs: bash", st["fault"])

    def test_a_line_that_cannot_be_read_is_reported_not_skipped(self):
        self.samples.parent.mkdir(parents=True)
        self.samples.write_text('{"at": "2026-12-27T11:00:00Z", "count": 1}\nnot json\n\n')
        st = eh.address_state(self.samples, 24, self.now, proc_root=self.proc(PLAIN))
        self.assertEqual((st["samples"], st["unreadable_lines"]), (1, 1))
        self.assertIn("cannot be read", st["fault"])


class MainAndReport(_Proc):
    def run_main(self, found, extra=()):
        self.status, self.alert = self.dir / "s.txt", self.dir / "a.txt"
        self.rep, log = self.dir / "r.json", self.dir / "progress.log"
        log.write_text("")
        with patch.dict(os.environ, {"EVIDENCE_DIR": str(self.dir)}), \
                patch.object(eh, "address_in_arguments", return_value=found), \
                redirect_stdout(io.StringIO()):
            return eh.main(["--worker-log", str(log), "--status-file", str(self.status),
                            "--alert-file", str(self.alert), "--report-json", str(self.rep),
                            "--address-scan", str(self.dir / "samples.jsonl"), *extra])

    def test_clean_is_ok_and_says_so(self):
        rc = self.run_main({"count": 0, "with_password": 0, "programs": []})
        self.assertEqual(rc, 0)
        self.assertIn("ok:", self.status.read_text())
        self.assertIn("no database address in any process's arguments", self.status.read_text())
        self.assertFalse(self.alert.exists())
        self.assertEqual(json.loads(self.rep.read_text())["arguments"]["now"], 0)

    def test_found_is_an_alert_in_the_status_the_alert_file_and_the_row(self):
        rc = self.run_main({"count": 2, "with_password": 1, "programs": ["bash", "node"]})
        self.assertEqual(rc, 1)
        self.assertIn("ALERT", self.status.read_text())
        self.assertIn("ADDRESS IN ARGUMENTS: 2 running process(es)", self.alert.read_text())
        row = json.loads(er.build_value(json.loads(self.rep.read_text())))
        self.assertEqual(row["arguments"]["now"], 2)
        self.assertEqual(row["arguments"]["programs_now"], ["bash", "node"])

    def test_without_the_option_the_check_is_as_before(self):
        log = self.dir / "progress.log"
        log.write_text("")
        rep = self.dir / "r.json"
        with patch.dict(os.environ, {"EVIDENCE_DIR": str(self.dir)}), \
                patch.object(eh, "address_in_arguments", side_effect=AssertionError("not asked")), \
                redirect_stdout(io.StringIO()) as out:
            rc = eh.main(["--worker-log", str(log), "--report-json", str(rep)])
        self.assertEqual(rc, 0)
        self.assertNotIn("arguments", json.loads(rep.read_text()))
        self.assertNotIn("address", out.getvalue())

    def test_the_sampler_mode_does_only_the_scan(self):
        samples = self.dir / "samples.jsonl"
        with patch.object(eh, "check", side_effect=AssertionError("not in this mode")), \
                patch.object(eh, "address_in_arguments",
                             return_value={"count": 1, "with_password": 1, "programs": ["bash"]}), \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(eh.main(["--address-sample", str(samples)]), 0)
        self.assertEqual(json.loads(samples.read_text())["count"], 1)
        self.assertIn("1 process(es)", out.getvalue())
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()), \
                patch("sys.stderr", io.StringIO()):
            eh.main([])                                   # the hourly mode still needs its log

    def test_the_hourly_wrapper_switches_the_scan_on(self):
        src = (REPO / "ops" / "pc" / "evidence_hourly.sh").read_text()
        self.assertIn('--address-scan "$EVIDENCE_DIR/address_in_arguments.jsonl"', src)


class HealthEmailLine(unittest.TestCase):
    NAME = "מחשב: כתובת מסד הנתונים בפרטי תהליך"

    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.text = text
        eng = create_engine(f"sqlite:///{Path(self.tmp.name) / 'h.db'}")
        self.db = sessionmaker(bind=eng)()
        self.addCleanup(self.db.close)
        self.db.execute(text("CREATE TABLE youtube_videos (youtube_video_id TEXT, "
                             "transcript_status TEXT, processed_at TIMESTAMP)"))
        self.db.execute(text("CREATE TABLE config (key TEXT PRIMARY KEY, value TEXT)"))
        self.now = datetime(2026, 12, 27, 12, 0, 0)

    def lines(self, arguments="absent"):
        from jobs import evidence_health as health
        base = {"at": "2026-12-27T11:47:00Z", "hours": 24, "read": 4, "with_times": 4,
                "missing": [], "missing_n": 0, "held": 0, "problem": None,
                "reader": {"alive": True}}
        if arguments != "absent":
            base["arguments"] = arguments
        value = er.build_value(base, datetime(2026, 12, 27, 11, 47, 0, tzinfo=timezone.utc))
        self.db.execute(self.text("DELETE FROM config"))
        self.db.execute(self.text("INSERT INTO config VALUES ('evidence_hourly_last', :v)"),
                        {"v": value})
        return {n: (ok, d) for n, ok, d in health.health_lines(self.db, self.now)}

    def state(self, **kv):
        base = {"now": 0, "with_password_now": 0, "programs_now": [], "hours": 24, "samples": 0,
                "samples_with_password": 0, "last_seen": None, "programs_seen": [],
                "unreadable_lines": 0, "fault": None}
        base.update(kv)
        return base

    def test_a_report_from_an_older_check_gives_no_line(self):
        self.assertNotIn(self.NAME, self.lines())

    def test_clean_is_green(self):
        ok, detail = self.lines(self.state())[self.NAME]
        self.assertTrue(ok)
        self.assertIn("24", detail)

    def test_running_now_is_red_with_the_programs(self):
        ok, detail = self.lines(self.state(now=2, with_password_now=1,
                                           programs_now=["bash", "node"]))[self.NAME]
        self.assertFalse(ok)
        self.assertIn("bash, node", detail)
        self.assertIn("2", detail)

    def test_seen_by_the_sampler_is_red_with_the_last_time(self):
        ok, detail = self.lines(self.state(samples=3, samples_with_password=3,
                                           last_seen="2026-12-27T06:47:00Z",
                                           programs_seen=["bash"]))[self.NAME]
        self.assertFalse(ok)
        self.assertIn("2026-12-27T06:47:00Z", detail)

    def test_an_unreadable_process_list_is_red(self):
        self.assertFalse(self.lines(self.state(now=None))[self.NAME][0])


if __name__ == "__main__":
    unittest.main()
