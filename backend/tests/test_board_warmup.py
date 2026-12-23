"""The common filtered boards are built before anyone asks (services/board_warmup.py).

Live 2026-12-16 14:19 UTC the first answer of a cold filtered board took 9.86 s
(6 s wait, 503, the plug-in's retry), next to the plug-in's 10 s limit.
"""
import ast
import datetime
import os
import sys
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers import leaderboard as lb  # noqa: E402
from services import board_warmup as bw  # noqa: E402
from services import heavy_cache as hc  # noqa: E402

ENDPOINT = getattr(lb.get_leaderboard, "__wrapped__", lb.get_leaderboard)
SHAPE = os.path.join(os.path.dirname(__file__), "..", "..", "mcp", "src", "eidolum_mcp", "shape.py")
TODAY = datetime.date(2026, 12, 16)


def _endpoint(**given):
    args = dict(lb.BOARD_ARG_DEFAULTS, **given)
    return ENDPOINT(request=MagicMock(), db=MagicMock(), **args)


class TestWarmBoard(unittest.TestCase):
    def setUp(self):
        lb._board_answers.clear()
        hc._building.clear()
        self._orig = hc._heavy
        hc._heavy = lambda fn, gate: fn("bg-db")

    def tearDown(self):
        hc._heavy = self._orig
        lb._board_answers.clear()

    def test_a_warmed_board_is_what_the_request_gets_without_a_build(self):
        calls = []
        with patch.object(lb, "leaderboard_answer",
                          side_effect=lambda db, **kw: calls.append(kw) or [{"id": len(calls)}]):
            self.assertTrue(lb.warm_board(limit=25, sector="Utilities", direction="bearish",
                                          min_predictions=30))
            out = _endpoint(limit=25, sector="Utilities", direction="bearish", min_predictions=30)
        self.assertEqual(out, [{"id": 1}])
        self.assertEqual(len(calls), 1)

    def test_warming_again_rebuilds_a_fresh_board(self):
        calls = []
        with patch.object(lb, "leaderboard_answer",
                          side_effect=lambda db, **kw: calls.append(kw) or [{"id": len(calls)}]):
            lb.warm_board(sort="accuracy")
            lb.warm_board(sort="accuracy")
            out = _endpoint(sort="accuracy")
        self.assertEqual(len(calls), 2)
        self.assertEqual(out, [{"id": 2}])

    def test_a_failed_build_says_not_built(self):
        with patch.object(lb, "leaderboard_answer", side_effect=RuntimeError("db gone")):
            self.assertFalse(lb.warm_board(sector="Energy", timeout=2))

    def test_an_unknown_filter_is_a_bug_not_a_new_key(self):
        with self.assertRaises(TypeError):
            lb.warm_board(sectors="Energy")


class TestWarmList(unittest.TestCase):
    def test_the_sites_default_boards_are_built_first(self):
        # Live 2026-12-23: the first visitor to the site's accuracy board after
        # a restart got 503 because it was near the end of the list.
        first = [lb.board_key(lb.board_args(**b)) for b in bw.warm_list(TODAY)[:2]]
        self.assertEqual(first, [lb.board_key(lb.board_args(min_predictions=30)),
                                 lb.board_key(lb.board_args(sort="accuracy"))])
        site_sector = lb.board_key(lb.board_args(sort="accuracy", sector="Technology"))
        keys = [lb.board_key(lb.board_args(**b)) for b in bw.warm_list(TODAY)]
        self.assertLess(keys.index(site_sector), 2 + 2 * len(bw.SECTORS))

    def test_every_board_is_a_valid_filter_set_and_unique(self):
        boards = bw.warm_list(TODAY)
        keys = {lb.board_key(lb.board_args(**b)) for b in boards}
        self.assertEqual(len(keys), len(boards))
        self.assertLessEqual(len(boards), lb.BOARD_ANSWERS_MAX // 2)

    def test_the_slow_boards_from_the_live_sweep_are_in_it(self):
        keys = {lb.board_key(lb.board_args(**b)) for b in bw.warm_list(TODAY)}
        for b in (
            dict(limit=25, min_predictions=30, sector="Utilities", direction="bearish"),
            dict(limit=25, sort="accuracy", sector="Energy"),
            dict(limit=25, sort="accuracy", source="wallst", sector="Healthcare"),
            dict(limit=25, sort="accuracy", date_from="2026-01-01", date_to="2026-12-16"),
            dict(limit=25, min_predictions=30, date_from="2025-01-01", date_to="2025-12-31"),
            dict(min_predictions=30, sector="Technology"),  # the site's page
        ):
            self.assertIn(lb.board_key(lb.board_args(**b)), keys, b)

    def test_the_plugin_sends_these_names_and_numbers(self):
        if not os.path.exists(SHAPE):
            self.skipTest("mcp folder not here")
        tree = ast.parse(open(SHAPE, encoding="utf-8").read())
        consts = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                try:
                    consts[node.targets[0].id] = ast.literal_eval(node.value)
                except ValueError:
                    pass
        self.assertEqual(tuple(consts["SECTORS"]), bw.SECTORS)
        self.assertEqual(consts["BOARD_FETCH_ROWS"], bw.PLUGIN_ROWS)
        self.assertEqual(consts["BOARD_MIN_UP_CALLS"], bw.PLUGIN_MIN_UP_CALLS)

    def test_warm_once_counts_and_survives_a_failure(self):
        seen = []

        def warm(**b):
            seen.append(b)
            if len(seen) == 2:
                raise RuntimeError("boom")
            return True

        built, asked = bw.warm_once(TODAY, warm=warm)
        self.assertEqual(asked, len(bw.warm_list(TODAY)))
        self.assertEqual(built, asked - 1)

    def test_off_switch(self):
        with patch.dict(os.environ, {"BOARD_WARMUP": "off"}), \
             patch.object(bw.threading, "Thread") as t:
            self.assertFalse(bw.start())
        t.assert_not_called()


if __name__ == "__main__":
    unittest.main()
