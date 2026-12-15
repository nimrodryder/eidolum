"""Homepage trust fixes (2026-12-14).

- "Top experts" is the default leaderboard (30 -> 20 -> 10 checked-call
  steps), minus anyone right on half their checked calls or fewer.
- "Most divided" counts each expert's latest call from the last year and
  only plain US-style symbols, so London codes like 0KE0.L never show.
"""
import os
import re
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers import leaderboard as lb


def _row(i, acc, checked=40):
    return {"id": i, "name": f"E{i}", "accuracy_rate": acc, "evaluated_predictions": checked, "rank": i}


class TestHomepageTopExperts(unittest.TestCase):
    def test_drops_coin_flip_records_and_keeps_order(self):
        rows = [_row(1, 70.9), _row(2, 50.0), _row(3, 68.1), _row(4, 65.4), _row(5, 48.3), _row(6, 61.0), _row(7, 55.0)]
        out = lb.homepage_top_experts(rows)
        self.assertEqual([r["id"] for r in out], [1, 3, 4, 6, 7])

    def test_drops_rows_with_no_checked_call(self):
        out = lb.homepage_top_experts([_row(1, 90.0, checked=0), _row(2, 60.0)])
        self.assertEqual([r["id"] for r in out], [2])

    def test_short_input_returns_what_it_has(self):
        self.assertEqual(lb.homepage_top_experts([]), [])
        self.assertEqual(len(lb.homepage_top_experts([_row(1, 60.0)])), 1)


class TestHomepagePayloadTop5(unittest.TestCase):
    def setUp(self):
        lb._filtered_cache.clear()
        lb._alpha_unavailable_until = 0

    tearDown = setUp

    def _payload(self, boards):
        """boards: rows the alpha board returns for each minimum."""
        alpha = MagicMock(side_effect=lambda db, **k: boards.get(k.get("min_predictions")))
        with patch.object(lb, "_alpha_leaderboard_cached", alpha), \
             patch.object(lb, "_homepage_stats_payload", return_value={}), \
             patch.object(lb, "_apply_dormancy", side_effect=lambda db, rows, include_dormant: rows):
            out = lb.compute_homepage_payload(MagicMock())
        return out, [c.kwargs.get("min_predictions") for c in alpha.call_args_list]

    def test_uses_the_30_call_board_first(self):
        board = [_row(i, 60.0 + i) for i in range(1, 12)]
        out, tried = self._payload({30: board})
        self.assertEqual(tried, [30])
        self.assertEqual([r["rank"] for r in out["top_analysts"]], [1, 2, 3, 4, 5])

    def test_steps_down_when_the_30_board_is_unavailable(self):
        board = [_row(i, 60.0) for i in range(1, 12)]
        out, tried = self._payload({30: None, 20: board})
        self.assertEqual(tried, [30, 20])
        self.assertEqual(len(out["top_analysts"]), 5)

    def test_no_top_expert_at_or_below_half_right(self):
        board = [_row(1, 70.9), _row(2, 50.0), _row(3, 68.1), _row(4, 65.4), _row(5, 48.3),
                 _row(6, 61.0), _row(7, 55.0), _row(8, 52.0), _row(9, 51.0), _row(10, 49.0)]
        out, _ = self._payload({30: board})
        self.assertTrue(all(r["accuracy_rate"] > 50 for r in out["top_analysts"]))
        self.assertEqual([r["name"] for r in out["top_analysts"]], ["E1", "E3", "E4", "E6", "E7"])


class TestMostDividedQuery(unittest.TestCase):
    def _symbol_re(self):
        sql = lb._MOST_DIVIDED_SQL.format(hedged="")
        m = re.search(r"ticker ~ '([^']+)'", sql)
        self.assertIsNotNone(m)
        return re.compile(m.group(1))

    def test_symbol_rule_rejects_exchange_codes(self):
        rx = self._symbol_re()
        for bad in ["0KE0.L", "0IJR.L", "0K7X.L", "0HGM.L", "0LEC.L", "BTC-USD", "7203.T", "SHEL.LN"]:
            self.assertIsNone(rx.match(bad), bad)
        for good in ["AAPL", "NVDA", "BRK.B", "BRK-B", "F", "GOOGL"]:
            self.assertIsNotNone(rx.match(good), good)

    def test_counts_people_latest_call_recent_window(self):
        sql = lb._MOST_DIVIDED_SQL.format(hedged=" AND 1=1")
        self.assertIn("DISTINCT ON (forecaster_id, ticker)", sql)
        self.assertIn("prediction_date DESC", sql)
        self.assertIn("make_interval(days => :days)", sql)
        self.assertIn("HAVING COUNT(*) >= :min_people", sql)
        self.assertIn(" AND 1=1", sql)
        self.assertGreaterEqual(lb.MOST_DIVIDED_MIN_PEOPLE, 5)

    def test_payload_passes_the_window_and_minimum(self):
        db = MagicMock()
        with patch.object(lb, "_alpha_leaderboard_cached", return_value=None), \
             patch.object(lb, "_homepage_stats_payload", return_value={}), \
             patch.object(lb, "_refresh_leaderboard", return_value=[]):
            lb.compute_homepage_payload(db)
        calls = [c for c in db.execute.call_args_list
                 if len(c.args) > 1 and isinstance(c.args[1], dict) and "min_people" in c.args[1]]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args[1], {"days": lb.MOST_DIVIDED_DAYS, "min_people": lb.MOST_DIVIDED_MIN_PEOPLE})


if __name__ == "__main__":
    unittest.main()
