"""Most accurate on one stock: 10 checked calls, 5 when fewer than 3 reach 10."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.ticker_ranking import STOCK_MIN_STEPS, STOCK_STEP_DOWN_BELOW, rank_ticker_forecasters


class TestStockSteps(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(STOCK_MIN_STEPS, (10, 5))
        self.assertEqual(STOCK_STEP_DOWN_BELOW, 3)

    def test_ten_then_five(self):
        stats = [(1, 12, 8, 0), (2, 11, 5, 1), (3, 7, 6, 0), (4, 4, 4, 0)]
        self.assertEqual([r["forecaster_id"] for r in rank_ticker_forecasters(stats, min_scored=10)], [1, 2])
        five = rank_ticker_forecasters(stats, min_scored=5)
        self.assertEqual(sorted(r["forecaster_id"] for r in five), [1, 2, 3])



from services.ticker_ranking import rank_with_stock_minimum


class TestStockMinimum(unittest.TestCase):
    def test_ten_when_three_reach_it(self):
        stats = [(1, 12, 8, 0), (2, 11, 5, 1), (3, 10, 6, 0), (4, 7, 7, 0)]
        ranked, used, note = rank_with_stock_minimum(stats, "NVDA")
        self.assertEqual((used, note), (10, None))
        self.assertEqual(sorted(r["forecaster_id"] for r in ranked), [1, 2, 3])

    def test_five_with_a_note_when_fewer_than_three_reach_ten(self):
        stats = [(1, 12, 8, 0), (2, 6, 5, 1), (3, 4, 4, 0)]
        ranked, used, note = rank_with_stock_minimum(stats, "XYZ")
        self.assertEqual(used, 5)
        self.assertEqual(sorted(r["forecaster_id"] for r in ranked), [1, 2])
        self.assertIn("XYZ", note)
        self.assertIn("5+", note)

    def test_never_below_five_and_nobody_is_listed_on_four_calls(self):
        ranked, used, note = rank_with_stock_minimum([(3, 4, 4, 0)], "XYZ")
        self.assertEqual((ranked, used, note), ([], 5, None))

    def test_an_asked_minimum_is_used_as_is(self):
        ranked, used, note = rank_with_stock_minimum([(3, 4, 4, 0)], "XYZ", asked=3)
        self.assertEqual((len(ranked), used, note), (1, 3, None))


if __name__ == "__main__":
    unittest.main()
