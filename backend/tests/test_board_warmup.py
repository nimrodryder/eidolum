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

    def test_the_cache_holds_every_warmed_and_asked_board_with_room_to_spare(self):
        # Past the cap the oldest builds are dropped; the warmed boards must
        # never be the ones that go.
        room = len(bw.warm_list(TODAY)) + bw.ASKED_MAX
        self.assertLessEqual(room + 50, lb.BOARD_ANSWERS_MAX)

    def test_two_filter_boards_from_the_live_check_are_in_it(self):
        # Live 2026-12-25: cold, 3.3-7.8 s each, two of them a 503 first.
        keys = {lb.board_key(lb.board_args(**b)) for b in bw.warm_list(TODAY)}
        up = dict(limit=25, min_predictions=30)
        acc = dict(limit=25, sort="accuracy")
        for b in (
            dict(acc, source="youtube", sector="Technology"),
            dict(up, source="youtube", sector="Technology"),
            dict(up, source="x", sector="Technology"),
            dict(up, source="youtube", timeframe="short"),
            dict(acc, sector="Healthcare", timeframe="short"),
            dict(acc, source="x", sector="Energy"),
            dict(up, source="wallst", date_from="2026-01-01", date_to="2026-12-16"),
            # three filters, live 2026-12-25 after the two-filter boards: 12.2 s / 9.5 s
            dict(up, source="wallst", sector="Technology", timeframe="short"),
            dict(acc, source="x", sector="Technology", timeframe="short"),
            dict(up, direction="bearish", date_from="2025-01-01", date_to="2025-12-31"),
        ):
            self.assertIn(lb.board_key(lb.board_args(**b)), keys, b)

    def test_boards_with_fewer_filters_come_first(self):
        boards = bw.warm_list(TODAY)
        three = [i for i, b in enumerate(boards)
                 if all(k in b for k in ("source", "sector", "timeframe"))]
        self.assertEqual(three, list(range(len(boards) - len(three), len(boards))))

    def test_single_filter_boards_come_before_two_filter_boards(self):
        boards = bw.warm_list(TODAY)
        n = [sum(k in b for k in ("source", "sector", "timeframe", "direction", "date_from"))
             for b in boards]
        last_single = max(i for i, k in enumerate(n) if k <= 1)
        first_new_pair = min(i for i, b in enumerate(boards) if n[i] == 2 and "timeframe" in b)
        self.assertLess(last_single, first_new_pair)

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

        bw._asked.clear()
        built, asked = bw.warm_once(TODAY, warm=warm)
        self.assertEqual(asked, len(bw.warm_list(TODAY)))
        self.assertEqual(built, asked - 1)

    def test_a_board_someone_asked_for_is_built_in_the_next_round(self):
        bw._asked.clear()
        bw._listed = None
        odd = lb.board_args(limit=25, sort="accuracy", source="x", sector="Energy",
                            timeframe="short", direction="bearish")
        listed = lb.board_args(limit=25, sort="accuracy", source="x")
        bw.note_asked(lb.board_key(odd), odd)
        bw.note_asked(lb.board_key(listed), listed)  # already warmed: not kept twice
        self.assertEqual(bw.asked_boards(), [odd])
        boards = bw.round_list(TODAY)
        self.assertEqual(boards[-1], odd)
        self.assertEqual(len(boards), len(bw.warm_list(TODAY)) + 1)
        bw._asked.clear()

    def test_asked_boards_keep_the_newest(self):
        bw._asked.clear()
        bw._listed = set()
        for i in range(bw.ASKED_MAX + 5):
            a = lb.board_args(limit=26 + i % 75, period_days=i + 1)
            bw.note_asked(lb.board_key(a), a)
        got = bw.asked_boards()
        self.assertEqual(len(got), bw.ASKED_MAX)
        self.assertEqual(got[0]["period_days"], bw.ASKED_MAX + 5)  # newest first
        self.assertNotIn(1, [g["period_days"] for g in got])
        bw._asked.clear()
        bw._listed = None

    def test_a_request_is_noted_for_the_next_round(self):
        bw._asked.clear()
        bw._listed = set()
        lb._board_answers.clear()
        orig = hc._heavy
        hc._heavy = lambda fn, gate: fn("bg-db")
        try:
            with patch.object(lb, "leaderboard_answer", return_value=[{"id": 1}]):
                _endpoint(limit=25, source="youtube", sector="Technology", sort="accuracy")
        finally:
            hc._heavy = orig
            lb._board_answers.clear()
        self.assertEqual([(a["source"], a["sector"]) for a in bw.asked_boards()],
                         [("youtube", "Technology")])
        bw._asked.clear()
        bw._listed = None

    def test_off_switch(self):
        with patch.dict(os.environ, {"BOARD_WARMUP": "off"}), \
             patch.object(bw.threading, "Thread") as t:
            self.assertFalse(bw.start())
        t.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class TestWarmupStatus(unittest.TestCase):
    """2026-12-25: live checks right after a deploy reported a board that the
    first warm-up round had not reached yet (Utilities + down, index 57 of
    530) as a fault. The round's progress is counted so a check can wait."""

    def test_progress_is_counted_and_the_first_round_marked_done(self):
        seen = []

        def warm(**b):
            seen.append(bw.status()["done_in_round"])
            return True

        with patch.object(bw, "round_list", return_value=[{"a": 1}, {"a": 2}, {"a": 3}]):
            before = bw.status()["round"]
            bw._set(first_round_done=False)
            self.assertEqual(bw.warm_once(TODAY, warm=warm), (3, 3))
        st = bw.status()
        self.assertEqual(seen, [0, 1, 2])            # counted after each board
        self.assertEqual(st["round"], before + 1)
        self.assertEqual((st["done_in_round"], st["total"]), (3, 3))
        self.assertTrue(st["first_round_done"])
        self.assertIsInstance(st["last_round_seconds"], int)

    def test_status_holds_counts_only(self):
        st = bw.status()
        self.assertEqual(set(st), {"on", "round", "done_in_round", "total",
                                   "first_round_done", "last_round_seconds"})
        st["round"] = -5                              # a copy, not the live dict
        self.assertNotEqual(bw.status()["round"], -5)
