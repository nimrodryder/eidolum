"""Part I4 and I5: a portfolio check counted as numbers only (closed lists,
never the symbols), and the first page's add_after_try word."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import mcp_usage as u  # noqa: E402


class PortfolioNumbersTest(unittest.TestCase):
    def test_portfolio_numbers_and_new_page_word(self):
        b = u.buckets("eidolum_portfolio_check", "hosted", "claude", outcome="ok",
                      pf_size="6-10", pf_answered="most")
        self.assertIn("pf|size|6-10", b)
        self.assertIn("pf|answered|most", b)
        self.assertEqual([x for x in u.buckets("eidolum_ticker_calls", "hosted", "claude",
                                               pf_size="1", pf_answered="all") if x.startswith("pf")], [])
        self.assertEqual([x for x in u.buckets("eidolum_portfolio_check", "hosted", "claude",
                                               pf_size="NVDA", pf_answered="12") if x.startswith("pf")], [])
        self.assertEqual(u.buckets("page", "hosted", None, outcome="add_after_try"),
                         ["p|page|add_after_try"])
        # test calls keep nothing but the test line
        self.assertEqual(u.buckets("eidolum_portfolio_check", "hosted", "claude", test=True,
                                   pf_size="1"), ["test|eidolum_portfolio_check|claude"])


    def test_window_and_prompt_words_from_closed_lists_only(self):
        b = u.buckets("eidolum_portfolio_check", "local", "cursor", outcome="ok", pf_window="7")
        self.assertIn("pf|window|7", b)
        self.assertEqual([x for x in u.buckets("eidolum_portfolio_check", "local", "cursor",
                                               pf_window="NVDA") if x.startswith("pf")], [])
        self.assertEqual(u.buckets("prompt", "hosted", "claude", prompt="my_weekly_check"),
                         ["pr|hosted|my_weekly_check"])
        self.assertEqual(u.buckets("prompt", "hosted", "claude", prompt="buy NVDA now"), [])
        self.assertEqual(u.buckets("prompt", "nowhere", "claude", prompt="check_a_tip"), [])
        self.assertEqual(u.buckets("prompt", "hosted", "claude", prompt="check_a_tip", test=True),
                         ["test|prompt|check_a_tip"])
        # A prompt is not a tool call: it never adds to the tool counts.
        self.assertFalse(any(x.startswith("hosted|") for x in
                             u.buckets("prompt", "hosted", "claude", prompt="check_a_tip")))


if __name__ == "__main__":
    unittest.main()
