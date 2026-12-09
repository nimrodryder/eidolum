"""Per-ticker "most accurate" list: three-tier accuracy + shrinkage ranking.

Regression for the NVDA list that showed five forecasters at 100% on 3-4
calls each above records with real sample sizes.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.ticker_ranking import rank_ticker_forecasters, three_tier_accuracy


class TestTickerRanking(unittest.TestCase):
    def test_three_tier(self):
        # 3,974 right, 1,012 close of 9,095 scored = UBS profile figure.
        self.assertEqual(three_tier_accuracy(3974, 1012, 9095), 49.3)
        self.assertEqual(three_tier_accuracy(0, 0, 0), 0.0)

    def test_tiny_perfect_samples_do_not_top_the_list(self):
        stats = [
            # (forecaster_id, scored, right, close)
            (1, 3, 3, 0),     # 100% on 3
            (2, 4, 4, 0),     # 100% on 4
            (3, 60, 42, 6),   # 75% on 60
            (4, 120, 66, 12), # 60% on 120
            (5, 40, 14, 4),   # 40% on 40
        ]
        ranked = rank_ticker_forecasters(stats, min_scored=3, shrink_c=20)
        self.assertEqual(ranked[0]["forecaster_id"], 3)
        # raw accuracy is what is shown, never the adjusted score
        self.assertEqual(ranked[0]["accuracy"], 75.0)
        ids = [r["forecaster_id"] for r in ranked]
        self.assertLess(ids.index(3), ids.index(2))
        self.assertLess(ids.index(3), ids.index(1))

    def test_floor_drops_one_and_two_call_records(self):
        ranked = rank_ticker_forecasters([(1, 2, 2, 0), (2, 5, 3, 0)], min_scored=3)
        self.assertEqual([r["forecaster_id"] for r in ranked], [2])

    def test_min_scored_param(self):
        ranked = rank_ticker_forecasters([(1, 9, 9, 0), (2, 10, 6, 0)], min_scored=10)
        self.assertEqual([r["forecaster_id"] for r in ranked], [2])

    def test_close_counts_half(self):
        ranked = rank_ticker_forecasters([(1, 10, 4, 2)], min_scored=3)
        self.assertEqual(ranked[0]["accuracy"], 50.0)
        self.assertEqual(ranked[0]["close"], 2)

    def test_empty(self):
        self.assertEqual(rank_ticker_forecasters([]), [])


if __name__ == "__main__":
    unittest.main()
