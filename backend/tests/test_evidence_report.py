"""The hourly status row's script: which database address it accepts, and a
dry run that proves the connection.

Why: on 2026-12-25 the first hand-over named a command whose environment held
only the address that works inside the hosting network. The dry run passed,
because it never looked for an address; the real run would have failed every
hour and the health email would have shown the report as stale.
"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from scripts import evidence_report as er  # noqa: E402

PUBLIC = "postgresql://someone:hidden-word@db.example.net:5432/main"
INTERNAL = "postgresql://someone:hidden-word@postgres.railway.internal:5432/main"


class _Cursor:
    def __init__(self, log):
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.log.append((" ".join(sql.split()), params))

    def fetchone(self):
        return (1,)


class _Conn:
    def __init__(self, log):
        self.log = log
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return _Cursor(self.log)

    def close(self):
        self.closed = True


class Address(unittest.TestCase):
    def test_the_public_address_wins(self):
        url, problem = er.pick_address({"DATABASE_PUBLIC_URL": PUBLIC, "DATABASE_URL": INTERNAL})
        self.assertEqual((url, problem), (PUBLIC, None))

    def test_an_address_inside_the_hosting_network_is_refused(self):
        # the environment of the first hand-over: only the internal address
        url, problem = er.pick_address({"DATABASE_URL": INTERNAL})
        self.assertIsNone(url)
        self.assertIn("inside the hosting network", problem)
        self.assertIn("no DATABASE_PUBLIC_URL", problem)

    def test_the_refusal_names_no_part_of_the_address(self):
        for env in ({"DATABASE_URL": INTERNAL}, {"DATABASE_PUBLIC_URL": INTERNAL}):
            _, problem = er.pick_address(env)
            for part in ("hidden-word", "someone", "railway.internal", "5432"):
                self.assertNotIn(part, problem)

    def test_no_address_at_all(self):
        self.assertEqual(er.pick_address({}), (None, "no database address in the environment"))


class DryRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.result = Path(self.tmp.name) / "hourly_last.json"
        self.result.write_text(json.dumps({"at": "2026-12-25T19:41:30Z", "read": 12, "with_times": 12}))

    def run_it(self, env, args=(), connect=None):
        out = io.StringIO()
        with patch.dict(os.environ, env, clear=True), redirect_stdout(out):
            rc = er.main(["--json", str(self.result), *args], connect=connect)
        return rc, out.getvalue()

    def test_dry_run_fails_on_the_environment_of_the_first_hand_over(self):
        def never(url):
            raise AssertionError("no connection may be tried with an internal address")
        rc, out = self.run_it({"DATABASE_URL": INTERNAL}, ["--dry-run"], connect=never)
        self.assertEqual(rc, 1)
        self.assertIn("inside the hosting network", out)
        self.assertNotIn("hidden-word", out)

    def test_dry_run_opens_the_connection_and_writes_nothing(self):
        log, conns = [], []

        def connect(url):
            self.assertEqual(url, PUBLIC)
            conns.append(_Conn(log))
            return conns[-1]
        rc, out = self.run_it({"DATABASE_PUBLIC_URL": PUBLIC}, ["--dry-run"], connect=connect)
        self.assertEqual(rc, 0)
        self.assertIn("the database answered", out)
        self.assertEqual(len(conns), 1)
        self.assertTrue(conns[0].closed)
        statements = [s for s, _ in log]
        self.assertIn("SELECT 1", statements)
        self.assertIn("SET default_transaction_read_only = on", statements)
        self.assertFalse([s for s in statements if "INSERT" in s or "UPDATE" in s])

    def test_dry_run_fails_when_the_database_does_not_answer(self):
        def refuse(url):
            raise OSError(f"could not reach {url}")
        rc, out = self.run_it({"DATABASE_PUBLIC_URL": PUBLIC}, ["--dry-run"], connect=refuse)
        self.assertEqual(rc, 1)
        self.assertIn("dry run FAILED", out)
        self.assertIn("OSError", out)
        self.assertNotIn("hidden-word", out)
        self.assertNotIn("example.net", out)

    def test_the_real_run_writes_one_row_under_the_one_key(self):
        log = []
        rc, out = self.run_it({"DATABASE_PUBLIC_URL": PUBLIC}, connect=lambda url: _Conn(log))
        self.assertEqual(rc, 0)
        self.assertIn("stored under config key evidence_hourly_last", out)
        writes = [(s, p) for s, p in log if s.startswith("INSERT")]
        self.assertEqual(len(writes), 1)
        self.assertIn("ON CONFLICT (key) DO UPDATE", writes[0][0])
        self.assertEqual(writes[0][1][0], "evidence_hourly_last")
        self.assertEqual(json.loads(writes[0][1][1])["read"], 12)

    def test_the_real_run_refuses_the_internal_address_too(self):
        rc, out = self.run_it({"DATABASE_URL": INTERNAL}, connect=lambda url: self.fail("connected"))
        self.assertEqual(rc, 1)
        self.assertIn("not written", out)


if __name__ == "__main__":
    unittest.main()
