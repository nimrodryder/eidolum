"""Filtered "most accurate" lists: 30 checked calls first, fewer only when short.

Decided 2026-12-11: on a slice (sector, source, timeframe, call type or
period) sorted by accuracy, a forecaster needs 30+ checked calls in the
slice. When fewer than 10 names pass, the list steps down to 20, then 10,
and every row says which minimum was used. An explicit min_predictions is
used as asked, and the other boards keep their minimums.
"""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers import leaderboard as lb


def _rows(n):
    return [{"id": i, "accuracy_rate": 50.0} for i in range(n)]


class TestAccuracyMinimum(unittest.TestCase):
    def setUp(self):
        lb._filtered_cache.clear()
        lb._alpha_unavailable_until = 0

    tearDown = setUp

    def _call(self, sizes, **kw):
        """sizes: rows the builder returns for each minimum."""
        args = dict(request=MagicMock(), db=MagicMock(), sector=None, period_days=None, direction=None,
                    tab=None, filter=None, call_type=None, sort="accuracy", limit=100,
                    min_predictions=None, timeframe=None, source=None, include_dormant=False,
                    date_from=None, date_to=None)
        args.update(kw)
        fn = getattr(lb.get_leaderboard, "__wrapped__", lb.get_leaderboard)
        build = MagicMock(side_effect=lambda db, **k: _rows(sizes.get(k["min_predictions"], 0)))
        with patch.object(lb, "_build_filtered_leaderboard", build), \
             patch.object(lb, "_apply_dormancy", side_effect=lambda db, rows, inc: rows):
            out = fn(**args)
        return out, [c.kwargs["min_predictions"] for c in build.call_args_list]

    def test_a_full_list_uses_30_and_says_so(self):
        out, tried = self._call({30: 40, 20: 60, 10: 90}, sector="Technology")
        self.assertEqual(tried, [30])
        self.assertEqual(len(out), 40)
        self.assertTrue(all(r["min_calls"] == 30 and r["min_calls_note"] is None for r in out))

    def test_a_short_list_steps_down_to_20_then_10(self):
        out, tried = self._call({30: 4, 20: 12}, source="wallst")
        self.assertEqual(tried, [30, 20])
        self.assertEqual(out[0]["min_calls"], 20)
        self.assertIn("20+", out[0]["min_calls_note"])

        lb._filtered_cache.clear()
        out, tried = self._call({30: 2, 20: 5, 10: 7}, sector="Energy")
        self.assertEqual(tried, [30, 20, 10])
        self.assertEqual(len(out), 7)
        self.assertEqual(out[0]["min_calls"], 10)
        self.assertIn("10+", out[0]["min_calls_note"])

    def test_nine_names_is_too_short_and_ten_is_enough(self):
        _, tried = self._call({30: 9, 20: 10}, timeframe="long")
        self.assertEqual(tried, [30, 20])
        lb._filtered_cache.clear()
        _, tried = self._call({30: 10}, timeframe="long")
        self.assertEqual(tried, [30])

    def test_an_asked_minimum_is_used_as_asked(self):
        out, tried = self._call({10: 3}, sector="Technology", min_predictions=10)
        self.assertEqual(tried, [10])
        self.assertNotIn("min_calls", out[0])

    def test_a_period_board_ranked_by_accuracy_uses_the_steps_too(self):
        _, tried = self._call({30: 25}, date_from="2025-01-01", date_to="2025-12-31")
        self.assertEqual(tried, [30])

    def test_other_sorts_keep_their_minimums(self):
        _, tried = self._call({10: 3}, sector="Technology", sort="avg_return")
        self.assertEqual(tried, [10])
        lb._filtered_cache.clear()
        # Direction alone is not a slice: the 35 floor of the main board.
        _, tried = self._call({35: 3}, direction="bearish")
        self.assertEqual(tried, [35])

    def test_the_cache_keeps_the_marks(self):
        self._call({30: 3, 20: 3, 10: 11}, sector="Healthcare")
        out, tried = self._call({}, sector="Healthcare")
        self.assertEqual(tried, [])
        self.assertEqual(out[0]["min_calls"], 10)



def _alpha_rows(n, checked=5):
    return [{"id": i, "rank": i + 1, "evaluated_predictions": checked, "ranked_by": "alpha"}
            for i in range(n)]


class TestBestBoardMinimum(unittest.TestCase):
    """The site's Best board with "30+ calls": 30 measured calls first, 20 / 10
    only when the board is too thin; rows with no checked call are left out."""

    def setUp(self):
        lb._filtered_cache.clear()
        lb._alpha_unavailable_until = 0

    tearDown = setUp

    def _call(self, boards, **kw):
        args = dict(request=MagicMock(), db=MagicMock(), sector=None, period_days=None, direction=None,
                    tab=None, filter=None, call_type=None, sort=None, limit=100,
                    min_predictions=None, timeframe=None, source=None, include_dormant=False,
                    date_from=None, date_to=None)
        args.update(kw)
        fn = getattr(lb.get_leaderboard, "__wrapped__", lb.get_leaderboard)
        alpha = MagicMock(side_effect=lambda db, **k: boards.get(k["min_predictions"]))
        with patch.object(lb, "_alpha_leaderboard_cached", alpha), \
             patch.object(lb, "_apply_dormancy", side_effect=lambda db, rows, inc: rows):
            out = fn(**args)
        return out, [c.kwargs["min_predictions"] for c in alpha.call_args_list]

    def test_30_is_used_when_the_board_is_full(self):
        out, tried = self._call({30: _alpha_rows(40)}, min_predictions=30)
        self.assertEqual(tried, [30])
        self.assertEqual(out[0]["min_calls"], 30)
        self.assertIsNone(out[0]["min_calls_note"])

    def test_a_thin_board_steps_down_and_says_so(self):
        out, tried = self._call({30: None, 20: None, 10: _alpha_rows(12)}, min_predictions=30, source="x")
        self.assertEqual(tried, [30, 20, 10])
        self.assertEqual(out[0]["min_calls"], 10)
        self.assertIn("10+", out[0]["min_calls_note"])

    def test_rows_with_no_checked_call_are_left_out_and_ranks_close_up(self):
        rows = _alpha_rows(12)
        rows[1]["evaluated_predictions"] = 0
        out, _ = self._call({None: rows})
        self.assertEqual(len(out), 11)
        self.assertEqual([r["rank"] for r in out[:3]], [1, 2, 3])
        self.assertNotIn(1, [r["id"] for r in out])

    def test_other_minimums_are_used_as_asked(self):
        _, tried = self._call({10: _alpha_rows(12)}, min_predictions=10)
        self.assertEqual(tried, [10])
        _, tried = self._call({None: _alpha_rows(12)})
        self.assertEqual(tried, [None])

    def test_avg_return_keeps_an_asked_30(self):
        build = MagicMock(return_value=_rows(3))
        fn = getattr(lb.get_leaderboard, "__wrapped__", lb.get_leaderboard)
        with patch.object(lb, "_build_filtered_leaderboard", build), \
             patch.object(lb, "_apply_dormancy", side_effect=lambda db, rows, inc: rows):
            fn(request=MagicMock(), db=MagicMock(), sector=None, period_days=None, direction=None,
               tab=None, filter=None, call_type=None, sort="avg_return", limit=100,
               min_predictions=30, timeframe=None, source=None, include_dormant=False,
               date_from=None, date_to=None)
        self.assertEqual(build.call_args.kwargs["min_predictions"], 30)


if __name__ == "__main__":
    unittest.main()
