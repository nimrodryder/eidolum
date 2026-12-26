"""One cached stats refresh at a time (12-25: a PC refresh held forecasters
for ~69 min and the worker's refresh failed twice on its locks; two worker
runs also overlapped). A second caller must skip, not fight for the rows.

The Postgres part runs when TEST_PG_URL is set."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobs import historical_evaluator as he  # noqa: E402


class TestGuard(unittest.TestCase):
    def test_second_caller_skips(self):
        body = mock.Mock(return_value={"updated": 3})
        with mock.patch.object(he, "_try_stats_lock", return_value=(None, False)), \
                mock.patch.object(he, "_refresh_all_forecaster_stats_unlocked", body):
            r = he.refresh_all_forecaster_stats()
        self.assertIn("skipped", r)
        body.assert_not_called()

    def test_lock_released_after_error(self):
        conn = object()
        rel = mock.Mock()
        with mock.patch.object(he, "_try_stats_lock", return_value=(conn, True)), \
                mock.patch.object(he, "_release_stats_lock", rel), \
                mock.patch.object(he, "_refresh_all_forecaster_stats_unlocked", side_effect=RuntimeError("x")):
            with self.assertRaises(RuntimeError):
                he.refresh_all_forecaster_stats()
        rel.assert_called_once_with(conn)


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "needs TEST_PG_URL")
class TestGuardOnPostgres(unittest.TestCase):
    def test_lock_is_exclusive_and_released(self):
        import database
        from sqlalchemy import create_engine
        eng = create_engine(os.environ["TEST_PG_URL"].replace("postgresql://", "postgresql+psycopg2://", 1))
        with mock.patch.object(database, "bg_engine", eng):
            c1, got1 = he._try_stats_lock()
            c2, got2 = he._try_stats_lock()
            self.assertTrue(got1)
            self.assertFalse(got2)
            self.assertIsNone(c2)
            he._release_stats_lock(c1)
            c3, got3 = he._try_stats_lock()
            self.assertTrue(got3)
            he._release_stats_lock(c3)
