"""A news headline is filed under a stock only when it is about that stock.

2026-12-14: the Alpha Vantage job filed every article the feed returned for
NVDA under NVDA, including articles about Hormel, Ecolab, Intel, Equinix.
"""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.article_ticker import article_is_about, feed_says_about, title_is_about


class TestTitleIsAbout(unittest.TestCase):
    def test_headlines_about_other_companies_are_not_nvda(self):
        for t in [
            "Hormel Foods upgraded to Buy at Goldman Sachs",
            "Ecolab price target raised by Morgan Stanley",
            "Flex shares jump after analyst upgrade",
            "Egypt's central bank seen cutting rates, analysts say",
            "Intel downgraded at Bernstein on foundry worries",
            "Equinix target lifted at Barclays",
            "DexCom stock: Raymond James reiterates outperform",
        ]:
            self.assertFalse(title_is_about(t, "NVDA"), t)

    def test_headlines_about_the_stock_pass(self):
        self.assertTrue(title_is_about("Nvidia price target raised to $250 at Bernstein", "NVDA"))
        self.assertTrue(title_is_about("Nvidia's price target raised", "NVDA"))
        self.assertTrue(title_is_about("Analyst upgrades NVDA ahead of earnings", "NVDA"))
        self.assertTrue(title_is_about("Why $NVDA could rally 30%", "NVDA"))
        self.assertTrue(title_is_about("Intel upgraded at Citi", "INTC"))
        self.assertTrue(title_is_about("Exxon Mobil downgraded by JPMorgan", "XOM"))
        self.assertTrue(title_is_about("Eli Lilly target raised at Leerink", "LLY"))

    def test_word_boundaries(self):
        self.assertFalse(title_is_about("Intelligence stocks to buy now", "INTC"))
        self.assertFalse(title_is_about("Metaverse names rally", "META"))
        self.assertFalse(title_is_about("BABA shares rise", "BA"))

    def test_a_bank_making_the_call_is_not_a_call_on_the_bank(self):
        self.assertFalse(title_is_about("Goldman Sachs raises Nvidia price target", "GS"))
        self.assertFalse(title_is_about("JPMorgan analysts upgrade Apple", "JPM"))
        self.assertFalse(title_is_about("Apple upgraded at Bank of America", "BAC"))
        self.assertFalse(title_is_about("Tesla downgraded by JPMorgan", "JPM"))
        self.assertTrue(title_is_about("Goldman Sachs stock upgraded at Wells Fargo", "GS"))
        self.assertTrue(title_is_about("Bank of America shares cut to neutral by Citi", "BAC"))
        self.assertTrue(title_is_about("Wells Fargo upgrades JPMorgan Chase to overweight", "JPM"))

    def test_empty(self):
        self.assertFalse(title_is_about("", "NVDA"))
        self.assertFalse(title_is_about("Nvidia rallies", ""))


class TestFeedSaysAbout(unittest.TestCase):
    def test_main_ticker_with_enough_relevance(self):
        art = {"ticker_sentiment": [{"ticker": "NVDA", "relevance_score": "0.82"},
                                    {"ticker": "AMD", "relevance_score": "0.3"}]}
        self.assertTrue(feed_says_about(art, "NVDA"))
        self.assertFalse(feed_says_about(art, "AMD"))

    def test_low_relevance_or_missing(self):
        self.assertFalse(feed_says_about({"ticker_sentiment": [{"ticker": "NVDA", "relevance_score": "0.12"}]}, "NVDA"))
        self.assertFalse(feed_says_about({"ticker_sentiment": [{"ticker": "HRL", "relevance_score": "0.9"}]}, "NVDA"))
        self.assertFalse(feed_says_about({}, "NVDA"))

    def test_article_is_about_needs_both(self):
        good = {"title": "Nvidia target raised at UBS",
                "ticker_sentiment": [{"ticker": "NVDA", "relevance_score": "0.9"}]}
        self.assertTrue(article_is_about(good, "NVDA"))
        bad_title = dict(good, title="Hormel upgraded at UBS")
        self.assertFalse(article_is_about(bad_title, "NVDA"))


class TestAlphaVantageJob(unittest.TestCase):
    def test_job_skips_articles_about_other_companies(self):
        from jobs import rss_scrapers as rs
        feed = {"feed": [
            {"title": "Hormel Foods upgraded to Buy at Goldman Sachs", "url": "https://x/1",
             "time_published": "20260801T100000", "source": "Benzinga",
             "ticker_sentiment": [{"ticker": "HRL", "relevance_score": "0.9"},
                                  {"ticker": "NVDA", "relevance_score": "0.1"}]},
        ]}
        resp = MagicMock(status_code=200); resp.json.return_value = feed
        db = MagicMock()
        with patch.object(rs, "ALPHA_VANTAGE_KEY", "k"), \
             patch.object(rs, "AV_TICKERS", ["NVDA"]), \
             patch.object(rs.httpx, "get", return_value=resp), \
             patch.object(rs, "is_real_prediction") as real, \
             patch.object(rs.time, "sleep"):
            rs._av_inner(db)
        real.assert_not_called()
        db.add.assert_not_called()


if __name__ == "__main__":
    unittest.main()
