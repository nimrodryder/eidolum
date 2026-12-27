"""A swapped-in quote keeps its own second, or the swap is refused (785826, 2026-12-27)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobs.quote_swap_check import checked_swap  # noqa: E402


def _transcript(lines):
    """lines: [(second, text)] -> transcript_data with word-level times."""
    segs, words = [], []
    for sec, text in lines:
        segs.append({"start_ms": sec * 1000, "duration_ms": 2000, "text": text})
        for i, w in enumerate(text.split()):
            words.append({"start_ms": sec * 1000 + i * 150, "text": " " + w})
    return {"segments": segs, "words": words, "has_word_level": True,
            "text": " ".join(t for _, t in lines)}


TD = _transcript([
    (170, "there could be a little bit of chop or downside here"),
    (176, "I really do believe stocks have more room higher once that is over"),
    (200, "now let us look at the weekly chart of the index"),
    (252, "eventually the index should make that next move up toward 75 to 7600"),
    (258, "what is interesting about that level is the old trend line"),
])
ORIG = {"source_timestamp_seconds": 252, "source_timestamp_method": "word_level",
        "source_timestamp_confidence": 1.0,
        "source_verbatim_quote": "eventually the index should make that next move up toward 75 to 7600"}


class TestCheckedSwap(unittest.TestCase):
    def test_far_swap_that_drops_the_target_is_refused(self):
        out, why = checked_swap(ORIG, "I really do believe stocks have more room higher once that is over",
                                TD, target_price=7600)
        self.assertEqual(why, "refused_loses_target")
        self.assertEqual(out, ORIG)

    def test_far_swap_is_refused_even_without_a_target(self):
        out, why = checked_swap(ORIG, "I really do believe stocks have more room higher once that is over", TD)
        self.assertEqual(why, "refused_far")              # 176 vs 252: 76 s away
        self.assertEqual(out, ORIG)

    def test_near_swap_gets_its_own_second(self):
        out, why = checked_swap(ORIG, "what is interesting about that level is the old trend line", TD)
        self.assertEqual(why, "accepted")
        self.assertEqual(out["source_timestamp_seconds"], 258)
        self.assertEqual(out["source_timestamp_method"], "word_level")
        self.assertTrue(out["source_verbatim_quote"].startswith("what is interesting"))

    def test_swap_keeping_the_target_shorthand_is_judged_on_time(self):
        out, why = checked_swap(ORIG, "the index should make that next move up toward 75 to 7600", TD,
                                target_price=7600)
        self.assertEqual(why, "accepted")
        self.assertEqual(out["source_timestamp_seconds"], 252)

    def test_quote_not_in_captions_is_refused(self):
        out, why = checked_swap(ORIG, "completely different words that nobody ever said on this show", TD)
        self.assertEqual(why, "refused_not_placed")
        self.assertEqual(out, ORIG)

    def test_switch_off_restores_old_behaviour(self):
        os.environ["QUOTE_SWAP_CHECK"] = "off"
        try:
            out, why = checked_swap(ORIG, "I really do believe stocks have more room higher once that is over", TD)
        finally:
            del os.environ["QUOTE_SWAP_CHECK"]
        self.assertEqual(why, "check_off")
        self.assertEqual(out["source_timestamp_seconds"], 252)
        self.assertTrue(out["source_verbatim_quote"].startswith("I really"))

    def test_no_second_keeps_video_link_only(self):
        f = {**ORIG, "source_timestamp_seconds": None}
        out, why = checked_swap(f, "anything at all said in the show today here", TD)
        self.assertEqual(why, "no_second")


class TestIndexLevel(unittest.TestCase):
    def test_levels(self):
        from jobs.youtube_classifier import index_level_on_etf
        self.assertEqual(index_level_on_etf("SPY", 7600), 7600.0)
        self.assertEqual(index_level_on_etf("$qqq", 25000), 25000.0)
        self.assertIsNone(index_level_on_etf("SPY", 720))
        self.assertIsNone(index_level_on_etf("AAPL", 7600))
        self.assertIsNone(index_level_on_etf("SPY", None))


class TestWiredIn(unittest.TestCase):
    def test_classifier_uses_the_check(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "jobs", "youtube_classifier.py")).read()
        self.assertIn("checked_swap(_ts_fields, _gd[\"verbatim\"]", src)
        self.assertNotIn('_ts_fields["source_verbatim_quote"] = _gd["verbatim"]', src)
        self.assertIn('"rechecking:index_level_target"', src)


if __name__ == "__main__":
    unittest.main()
