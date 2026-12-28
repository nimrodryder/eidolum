"""Rows taken out of scoring show no return (12-27, SFUN 170305)."""
import os
import unittest

from services.return_display import stored_return_for_list

HERE = os.path.dirname(os.path.abspath(__file__))


class StoredReturnForListTest(unittest.TestCase):
    def test_unresolved_and_review_show_none(self):
        self.assertIsNone(stored_return_for_list("unresolved", -100.0))
        self.assertIsNone(stored_return_for_list("needs_review", 12.0))

    def test_rechecking_shows_none_even_if_scored_label(self):
        self.assertIsNone(stored_return_for_list("miss", -100.0, True, "rechecking_price"))

    def test_other_rows_keep_their_value(self):
        self.assertEqual(stored_return_for_list("pending", None), None)
        self.assertEqual(stored_return_for_list("expired", 4.2), 4.2)
        self.assertEqual(stored_return_for_list("miss", 3.0, True, "waiting_for_bar"), 3.0)

    def test_routes_use_the_rule(self):
        src = open(os.path.join(HERE, "..", "routers", "forecasters.py")).read()
        self.assertIn("stored_return_for_list(p[8], p[9], p[52], p[53])", src)
        det = open(os.path.join(HERE, "..", "routers", "prediction_detail.py")).read()
        self.assertIn('startswith("rechecking")', det)
        self.assertNotIn('if pred.outcome and pred.outcome != "pending":', det)


if __name__ == "__main__":
    unittest.main()
