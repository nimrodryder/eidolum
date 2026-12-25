"""The alpha board stays up through a passing database error.

Live 2026-12-15 ~21:40 UTC: one failed alpha query (most likely the 5 s
statement timeout while worker jobs loaded the database) switched the alpha
ranking off for 10 minutes on that API worker, so the site's default board
and the plug-in showed the old accuracy list with 2018 analysts on top.
"""
import unittest
from unittest.mock import MagicMock, patch

import routers.leaderboard as lb
import routers.simple_views as sv


def _board(n=12):
    return [{"id": i, "alpha": 10 - i * 0.1, "evaluated_predictions": 40} for i in range(n)]


class TestAlphaBoardResilience(unittest.TestCase):
    def setUp(self):
        lb._filtered_cache.clear()
        lb._alpha_last_good.clear()
        lb._alpha_key_retry_at.clear()
        lb._alpha_thin_keys.clear()
        lb._alpha_unavailable_until = 0

    tearDown = setUp

    def _expire_cache(self):
        for k, (v, _t) in list(lb._filtered_cache.items()):
            lb._filtered_cache[k] = (v, 0)

    def test_a_timeout_keeps_the_last_good_board(self):
        good = _board()
        with patch.object(lb, "_build_alpha_leaderboard", return_value=good):
            self.assertIs(lb._alpha_leaderboard_cached(MagicMock(), min_predictions=30), good)
        self._expire_cache()
        boom = MagicMock(side_effect=Exception("canceling statement due to statement timeout"))
        with patch.object(lb, "_build_alpha_leaderboard", boom):
            self.assertIs(lb._alpha_leaderboard_cached(MagicMock(), min_predictions=30), good)
        # Not switched off for everyone: another board still builds.
        self.assertEqual(lb._alpha_unavailable_until, 0)
        other = _board(15)
        with patch.object(lb, "_build_alpha_leaderboard", return_value=other):
            self.assertIs(lb._alpha_leaderboard_cached(MagicMock(), min_predictions=20), other)

    def test_a_failed_board_waits_a_minute_before_the_next_try(self):
        boom = MagicMock(side_effect=Exception("canceling statement due to statement timeout"))
        with patch.object(lb, "_build_alpha_leaderboard", boom):
            self.assertIsNone(lb._alpha_leaderboard_cached(MagicMock(), min_predictions=30))
            self.assertIsNone(lb._alpha_leaderboard_cached(MagicMock(), min_predictions=30))
        self.assertEqual(boom.call_count, 1)
        # After the pause it is tried again and recovers.
        lb._alpha_key_retry_at.clear()
        good = _board()
        with patch.object(lb, "_build_alpha_leaderboard", return_value=good):
            self.assertIs(lb._alpha_leaderboard_cached(MagicMock(), min_predictions=30), good)

    def test_a_thin_board_is_told_apart_from_a_failed_one(self):
        # Too few rows to rank by alpha: accuracy on purpose, not "rebuilding".
        kw = dict(min_predictions=10, direction="bearish", source="youtube")
        with patch.object(lb, "_build_alpha_leaderboard", return_value=_board(3)):
            self.assertIsNone(lb._alpha_leaderboard_cached(MagicMock(), **kw))
        self.assertTrue(lb._alpha_board_was_thin(**kw))
        # A failed build of another board is not thin.
        other = dict(min_predictions=10, direction="bearish", source="x")
        boom = MagicMock(side_effect=Exception("canceling statement due to statement timeout"))
        with patch.object(lb, "_build_alpha_leaderboard", boom):
            self.assertIsNone(lb._alpha_leaderboard_cached(MagicMock(), **other))
        self.assertFalse(lb._alpha_board_was_thin(**other))
        # Once the slice fills up again it is no longer thin.
        self._expire_cache()
        with patch.object(lb, "_build_alpha_leaderboard", return_value=_board(15)):
            self.assertIsNotNone(lb._alpha_leaderboard_cached(MagicMock(), **kw))
        self.assertFalse(lb._alpha_board_was_thin(**kw))

    def test_thin_key_ignores_the_asked_limit(self):
        # The build always asks at least ALPHA_MIN_BOARD rows, so limit=5 and
        # limit=10 are the same board.
        with patch.object(lb, "_build_alpha_leaderboard", return_value=_board(2)):
            lb._alpha_leaderboard_cached(MagicMock(), limit=5, min_predictions=10, source="x")
        self.assertTrue(lb._alpha_board_was_thin(limit=10, min_predictions=10, source="x"))

    def test_a_missing_table_still_backs_off_for_every_board(self):
        boom = MagicMock(side_effect=Exception(
            'relation "prediction_alpha_13w" does not exist'))
        with patch.object(lb, "_build_alpha_leaderboard", boom):
            self.assertIsNone(lb._alpha_leaderboard_cached(MagicMock(), min_predictions=30))
        self.assertGreater(lb._alpha_unavailable_until, 0)
        with patch.object(lb, "_build_alpha_leaderboard", return_value=_board()) as b:
            self.assertIsNone(lb._alpha_leaderboard_cached(MagicMock(), min_predictions=20))
        b.assert_not_called()

    def test_the_build_gets_a_longer_timeout(self):
        db = MagicMock()
        with patch.object(lb, "_build_alpha_leaderboard", return_value=_board()):
            lb._alpha_leaderboard_cached(db, min_predictions=30)
        sent = " ".join(str(c.args[0]) for c in db.execute.call_args_list)
        self.assertIn("SET LOCAL statement_timeout", sent)


class TestTopExpertsNotCachedWhenUnavailable(unittest.TestCase):
    def setUp(self):
        sv._cache.clear()

    tearDown = setUp

    def test_an_unavailable_answer_is_not_kept_and_the_last_good_one_serves(self):
        good = {"available": True, "stocks": [{"ticker": "MU"}]}
        self.assertIs(sv._cached("k", lambda: good), good)
        sv._cache["k"] = (good, 0)  # expired
        down = {"available": False, "stocks": []}
        self.assertIs(sv._cached("k", lambda: down), good)
        sv._cache.clear()
        self.assertIs(sv._cached("k", lambda: down), down)
        self.assertNotIn("k", sv._cache)


if __name__ == "__main__":
    unittest.main()


class TestFallbackMarker(unittest.TestCase):
    """Rows of the accuracy board shown in place of the alpha board say so,
    so the plug-in can tell 'the ranking is rebuilding' from a real board."""

    def test_fallback_rows_are_marked(self):
        rows = [{"id": 1, "accuracy": 80}, {"id": 2, "accuracy": 70}]
        out = lb._mark_fallback(rows, True)
        self.assertEqual([r["ranked_by"] for r in out], ["accuracy_fallback"] * 2)
        # The cached rows themselves are not changed.
        self.assertNotIn("ranked_by", rows[0])

    def test_normal_rows_are_left_alone(self):
        rows = [{"id": 1, "ranked_by": "alpha"}]
        self.assertIs(lb._mark_fallback(rows, False), rows)
