"""A call being re-checked (outcome unresolved) must not show its old result
sentence: live re-check 2026-12-26 found IESC 322832 with the "Being
re-checked" badge next to "ended at ... +144.1% ✓".

Run with:
    cd backend
    python -m unittest tests.test_summary_rechecking -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from routers.forecasters import summary_for_outcome  # noqa: E402


class SummaryTest(unittest.TestCase):
    def test_scored_call_keeps_its_sentence(self):
        for o in ("hit", "near", "miss", "correct", "incorrect"):
            self.assertEqual(summary_for_outcome(o, "ended at $10 ✓"), "ended at $10 ✓")

    def test_rechecked_or_pending_call_shows_none(self):
        for o in ("unresolved", "pending", None, "no_data"):
            self.assertIsNone(summary_for_outcome(o, "ended at $722.97 +144.1% ✓"))


if __name__ == "__main__":
    unittest.main()
