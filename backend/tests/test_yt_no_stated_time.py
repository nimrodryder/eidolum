"""A YouTube call is scored only when the speaker stated the time.

Guessed periods (category_default), vague-phrase mappings (inferred) and
calls with no timeframe at all are stored as evaluation_deferred with
reason 'no_date', which the evaluator skips and the site shows as
"No date given, not scored".
"""
import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from jobs import youtube_classifier as yc  # noqa: E402

PUB = datetime(2026, 4, 16)


def _resolve(pred, stats=None):
    return yc._resolve_metadata_enrichment(
        pred, stats, publish_date=PUB, default_window_days=90)


class NoStatedTimeTest(unittest.TestCase):
    def setUp(self):
        self._old = yc.SCORE_ONLY_STATED_TIME
        yc.SCORE_ONLY_STATED_TIME = True

    def tearDown(self):
        yc.SCORE_ONLY_STATED_TIME = self._old

    def test_category_default_is_unscored(self):
        stats = {}
        fields, window, _ = _resolve({
            "inferred_timeframe_days": 180,
            "timeframe_source": "category_default",
            "timeframe_category": "cyclical_medium",
        }, stats)
        self.assertTrue(fields["evaluation_deferred"])
        self.assertEqual(fields["evaluation_deferred_reason"], "no_date")
        self.assertEqual(window, 180)
        self.assertEqual(stats["no_stated_time_unscored"], 1)

    def test_vague_phrase_is_unscored(self):
        fields, _, _ = _resolve({
            "inferred_timeframe_days": 365,
            "timeframe_source": "inferred",
        })
        self.assertEqual(fields["evaluation_deferred_reason"], "no_date")

    def test_no_timeframe_at_all_is_unscored(self):
        fields, window, _ = _resolve({"conviction_level": "strong"})
        self.assertTrue(fields["evaluation_deferred"])
        self.assertEqual(fields["evaluation_deferred_reason"], "no_date")
        self.assertEqual(window, 90)

    def test_stated_time_is_scored(self):
        stats = {}
        fields, window, eval_date = _resolve({
            "inferred_timeframe_days": 260,
            "timeframe_source": "explicit",
        }, stats)
        self.assertNotIn("evaluation_deferred", fields)
        self.assertEqual(window, 260)
        self.assertEqual((eval_date - PUB).days, 260)
        self.assertNotIn("no_stated_time_unscored", stats)

    def test_long_horizon_keeps_its_reason(self):
        fields, _, _ = _resolve({
            "inferred_timeframe_days": 1825,
            "timeframe_source": "inferred",
            "_evaluation_deferred": True,
            "_evaluation_deferred_reason": "long_horizon_thesis",
        })
        self.assertEqual(
            fields["evaluation_deferred_reason"], "long_horizon_thesis")

    def test_switch_off_restores_old_behaviour(self):
        yc.SCORE_ONLY_STATED_TIME = False
        fields, _, _ = _resolve({
            "inferred_timeframe_days": 180,
            "timeframe_source": "category_default",
        })
        self.assertNotIn("evaluation_deferred", fields)

    def test_reason_is_one_the_site_treats_as_unscored(self):
        from services.prediction_visibility import UNSCORED_REASONS
        self.assertIn("no_date", UNSCORED_REASONS)


if __name__ == "__main__":
    unittest.main()
