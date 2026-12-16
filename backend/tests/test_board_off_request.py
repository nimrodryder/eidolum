"""/api/leaderboard builds a board off the request (services/heavy_cache.py).

Live 2026-12-16 the strict plug-in sweep got HTTP 504 after 8 s on six cold
filtered boards (and one 500 from the 5 s user-query limit), each asked again
and cut again. Now a board is built once, on the background pool, and the
request waits at most a few seconds.
"""
import os
import sys
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi import HTTPException  # noqa: E402

from routers import leaderboard as lb  # noqa: E402
from services import heavy_cache as hc  # noqa: E402

ARGS = dict(request=MagicMock(), db=MagicMock(), sector=None, period_days=None, direction=None,
            tab=None, filter=None, call_type=None, sort=None, limit=10, min_predictions=None,
            timeframe=None, source=None, include_dormant=False, date_from=None, date_to=None)
ENDPOINT = getattr(lb.get_leaderboard, "__wrapped__", lb.get_leaderboard)


class TestBoardOffRequest(unittest.TestCase):
    def setUp(self):
        lb._board_answers.clear()
        hc._building.clear()
        self._orig = hc._heavy
        hc._heavy = lambda fn, gate: fn("bg-db")

    def tearDown(self):
        hc._heavy = self._orig
        lb._board_answers.clear()

    def test_the_board_is_built_with_the_background_session_and_cached(self):
        seen = []
        with patch.object(lb, "leaderboard_answer", side_effect=lambda db, **kw: seen.append((db, kw)) or [{"id": 1}]):
            out = ENDPOINT(**dict(ARGS, sector="Healthcare", sort="accuracy"))
            again = ENDPOINT(**dict(ARGS, sector="Healthcare", sort="accuracy"))
        self.assertEqual(out, [{"id": 1}])
        self.assertEqual(again, out)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], "bg-db")
        self.assertEqual(seen[0][1]["sector"], "Healthcare")

    def test_a_slow_board_answers_503_and_the_next_ask_gets_it(self):
        def slow(db, **kw):
            time.sleep(0.4)
            return [{"id": 2}]

        with patch.object(lb, "leaderboard_answer", side_effect=slow), \
             patch.object(hc, "WAIT_S", 0.05):
            with self.assertRaises(HTTPException) as e:
                ENDPOINT(**dict(ARGS, date_from="2025-01-01", date_to="2025-12-31"))
            self.assertEqual(e.exception.status_code, 503)
            time.sleep(0.6)
            self.assertEqual(ENDPOINT(**dict(ARGS, date_from="2025-01-01", date_to="2025-12-31")), [{"id": 2}])

    def test_a_bad_period_is_400_at_once(self):
        with patch.object(lb, "leaderboard_answer") as build:
            with self.assertRaises(HTTPException) as e:
                ENDPOINT(**dict(ARGS, date_from="2025-02-30"))
        self.assertEqual(e.exception.status_code, 400)
        build.assert_not_called()

    def test_this_week_tab_stays_on_the_request(self):
        with patch.object(lb, "leaderboard_answer", return_value=[]) as build:
            ENDPOINT(**dict(ARGS, tab="week"))
        self.assertIs(build.call_args.args[0], ARGS["db"])

    def test_boards_with_different_filters_build_at_the_same_time(self):
        def slow(db, **kw):
            time.sleep(0.3)
            return [kw["sector"]]

        out = []
        with patch.object(lb, "leaderboard_answer", side_effect=slow):
            threads = [threading.Thread(target=lambda s=s: out.append(ENDPOINT(**dict(ARGS, sector=s))))
                       for s in ("Energy", "Utilities", "Technology")]
            t0 = time.time()
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(sorted(x[0] for x in out), ["Energy", "Technology", "Utilities"])
        self.assertLess(time.time() - t0, 0.8)


if __name__ == "__main__":
    unittest.main()
