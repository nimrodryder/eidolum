"""An article that names two stocks is never filed under the wrong one.

2026-12-23: 398 Alpha Vantage calls were found filed under a stock their
headline was not about (an article on Apple stored as a call on Tesla,
because the feed listed Tesla among the article's tickers). The 12-14 fix
covered Alpha Vantage only. These tests hold every news job to the same
rule, plus the nightly read-only check that would have flagged the rows.
"""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.article_ticker import (explicit_symbols, headline_check, names_from_company,
                                     single_symbol_in_title, title_is_about)

TWO_STOCKS = "Morgan Stanley (MS) Raises Apple (AAPL) Price Target, Says Tesla Pullback Is Overdone"


class TestHeadlineHelpers(unittest.TestCase):
    def test_two_symbols_give_no_single_symbol(self):
        self.assertEqual(explicit_symbols(TWO_STOCKS), ["MS", "AAPL"])
        self.assertIsNone(single_symbol_in_title(TWO_STOCKS))

    def test_one_symbol_in_its_usual_spellings(self):
        self.assertEqual(single_symbol_in_title("Apple (AAPL) price target raised"), "AAPL")
        self.assertEqual(single_symbol_in_title("Apple Inc. (NASDAQ:AAPL) upgraded"), "AAPL")
        self.assertEqual(single_symbol_in_title("Coca-Cola (NYSE: KO) cut at UBS"), "KO")
        self.assertEqual(single_symbol_in_title("Why $NVDA could rally 30%"), "NVDA")
        self.assertEqual(single_symbol_in_title("Berkshire (BRK.B) target raised"), "BRK.B")

    def test_words_in_brackets_are_not_symbols(self):
        self.assertIsNone(single_symbol_in_title("Tesla upgraded (CEO change) at UBS"))
        self.assertIsNone(single_symbol_in_title("UBS Group Reiterates Buy Rating on Apple"))

    def test_company_name_spellings(self):
        self.assertEqual(names_from_company("NVIDIA Corporation"), ["nvidia"])
        self.assertEqual(names_from_company("Northrop Grumman Corp"), ["northrop grumman", "northrop"])
        self.assertEqual(names_from_company("Progressive Corp/OH"), ["progressive"])
        self.assertEqual(names_from_company("American Express Co"), ["american express"])
        self.assertEqual(names_from_company(""), [])

    def test_check_verdicts(self):
        # Filed under Tesla, but the article is about Apple and Morgan Stanley.
        self.assertEqual(headline_check("Morgan Stanley (MS) raises Apple (AAPL) target", "TSLA"), "other_stock")
        self.assertEqual(headline_check("Apple (AAPL) target raised", "AAPL"), "ok")
        # Names the stock by company name from ticker_sectors.
        self.assertEqual(headline_check("Northrop Grumman upgraded at Citi", "NOC",
                                        names_from_company("Northrop Grumman Corp")), "ok")
        # Names neither: the weaker list.
        self.assertEqual(headline_check("Progressive tops estimates, analysts say", "BAC"), "not_named")
        # Both stocks named, filed under one of them: the headline is about it too.
        self.assertEqual(headline_check("Apple (AAPL) and Tesla (TSLA) both upgraded at UBS", "TSLA"), "ok")

    def test_bank_with_and_co_and_company_names(self):
        # Row 605033: with the ticker_sectors name passed, "JPMorgan Chase &
        # Co." used to keep a dangling "&" and the bank read as the subject.
        jpm = names_from_company("JPMorgan Chase & Co.")
        self.assertEqual(jpm[0], "jpmorgan chase")
        for t in ["JPMorgan Chase & Co. Lowers Price Target on Netflix",
                  "JPMorgan Chase & Co Cuts Intel to Underweight",
                  "JPMorgan Chase & Co. Raises Apple Price Target"]:
            self.assertFalse(title_is_about(t, "JPM", jpm), t)
            self.assertNotEqual(headline_check(t, "JPM", jpm), "ok", t)
        self.assertTrue(title_is_about("JPMorgan Chase & Co. shares cut at Citi", "JPM", jpm))
        self.assertEqual(names_from_company("Johnson and"), ["johnson"])

    def test_bank_phrases_found_by_hand(self):
        # Two of the six rows the 12-14 rule let through (hand read, 2026-12-23).
        self.assertFalse(title_is_about("JPMorgan Chase & Co. Raises Apple Price Target", "JPM"))
        self.assertFalse(title_is_about("Goldman Sachs Adjusts Price Target on Tesla", "GS"))
        self.assertTrue(title_is_about("JPMorgan Chase & Co. stock cut at Citi", "JPM"))


def _rss(title, link="https://example.com/a1"):
    resp = MagicMock(status_code=200)
    resp.text = f"<rss><item><title>{title}</title><link>{link}</link></item></rss>"
    return resp


class TestRssJobs(unittest.TestCase):
    def _run(self, inner, title):
        from jobs import rss_scrapers as rs
        db = MagicMock()
        db.execute.return_value.first.return_value = None  # URL not seen before
        with patch.object(rs.httpx, "get", return_value=_rss(title)), \
             patch.object(rs, "is_real_prediction", return_value=True), \
             patch.object(rs, "get_direction", return_value="bullish"), \
             patch.object(rs, "extract_forecaster_name", return_value=None) as name:
            getattr(rs, inner)(db)
        return name, db

    def test_benzinga_skips_a_title_with_two_symbols(self):
        name, db = self._run("_benzinga_inner", TWO_STOCKS)
        name.assert_not_called()
        db.add.assert_not_called()

    def test_benzinga_keeps_a_title_with_one_symbol(self):
        name, _ = self._run("_benzinga_inner", "Apple (AAPL) Price Target Raised at Morgan Stanley")
        self.assertEqual(name.call_args[0][2], "AAPL")

    def test_marketbeat_no_longer_takes_any_capital_word(self):
        # The old fallback filed this under "UBS".
        name, db = self._run("_marketbeat_inner", "UBS Group Reiterates Buy Rating on Apple")
        name.assert_not_called()
        db.add.assert_not_called()

    def test_marketbeat_skips_two_symbols_and_keeps_one(self):
        name, _ = self._run("_marketbeat_inner", TWO_STOCKS)
        name.assert_not_called()
        name, _ = self._run("_marketbeat_inner", "Apple (NASDAQ:AAPL) Upgraded by UBS Group")
        self.assertEqual(name.call_args[0][2], "AAPL")


class TestAlphaVantageTwoStocks(unittest.TestCase):
    def _run(self, article, asked="TSLA"):
        from jobs import rss_scrapers as rs
        resp = MagicMock(status_code=200)
        resp.json.return_value = {"feed": [dict(article, url="https://x/1", time_published="20261201T100000",
                                                source="Benzinga")]}
        db = MagicMock()
        with patch.object(rs, "ALPHA_VANTAGE_KEY", "k"), \
             patch.object(rs, "AV_TICKERS", [asked]), \
             patch.object(rs.httpx, "get", return_value=resp), \
             patch.object(rs, "is_real_prediction") as real, \
             patch.object(rs.time, "sleep"):
            rs._av_inner(db)
        return real, db

    def test_article_about_apple_listed_under_tesla(self):
        real, db = self._run({"title": "Goldman Sachs raises Apple price target on iPhone demand",
                              "ticker_sentiment": [{"ticker": "AAPL", "relevance_score": "0.91"},
                                                   {"ticker": "TSLA", "relevance_score": "0.22"}]})
        real.assert_not_called()
        db.add.assert_not_called()

    def test_title_names_both_but_feed_says_apple(self):
        real, db = self._run({"title": "Apple and Tesla: Morgan Stanley raises Apple target",
                              "ticker_sentiment": [{"ticker": "AAPL", "relevance_score": "0.9"},
                                                   {"ticker": "TSLA", "relevance_score": "0.6"}]})
        real.assert_not_called()
        db.add.assert_not_called()


class TestFinnhubNews(unittest.TestCase):
    def test_company_news_about_another_stock_is_skipped(self):
        from jobs import news_scraper as ns
        resp = MagicMock(status_code=200)
        resp.json.return_value = [{"headline": "Goldman Sachs raises Apple price target", "summary": "",
                                   "source": "Benzinga", "url": "https://x/2", "datetime": 0}]
        db = MagicMock()
        db.execute.return_value = MagicMock(__iter__=lambda s: iter([]),
                                            first=MagicMock(return_value=None))
        with patch.object(ns, "FINNHUB_KEY", "k"), \
             patch.object(ns, "FAST_TICKERS", ["TSLA"]), \
             patch.object(ns.httpx, "get", return_value=resp), \
             patch.object(ns, "is_real_prediction", return_value=True), \
             patch.object(ns, "get_direction", return_value="bullish"), \
             patch.object(ns, "extract_forecaster_name", return_value="Goldman Sachs") as name, \
             patch.object(ns.time, "sleep"):
            ns._scrape_fast_inner(db)
        name.assert_not_called()
        db.add.assert_not_called()


class TestNightlyHeadlineCheck(unittest.TestCase):
    def test_both_lists_alert_above_baseline(self):
        from jobs import replay_check as rc
        db = MagicMock()
        db.execute.return_value.first.return_value = ('{"verdict_mismatches": 0}',)
        with patch.object(rc, "check_verdicts", return_value={"mismatches": 0}), \
             patch.object(rc, "check_copies", return_value={"copies_found": 0}), \
             patch.object(rc, "check_x_instrument", return_value={}), \
             patch.object(rc, "check_headlines", return_value={"other_stock": 0, "not_named": 2}):
            res = rc.run(db)
        self.assertEqual(len(res["alerts"]), 1)
        self.assertIn("never names", res["alerts"][0])

    def test_counts_and_alert(self):
        from jobs import replay_check as rc
        rows = [
            (1, "TSLA", "Morgan Stanley (MS) raises Apple (AAPL) target", "alphavantage", "hit", "Tesla Inc"),
            (2, "AAPL", "Apple (AAPL) target raised at UBS", "benzinga_rss", "pending", "Apple Inc"),
            (3, "BAC", "Progressive tops estimates, analysts say", "alphavantage", "miss",
             "Bank of America Corp"),
            (4, "NOC", "Northrop Grumman upgraded at Citi", "finnhub_news", "hit", "Northrop Grumman Corp"),
        ]
        db = MagicMock()
        db.execute.return_value.fetchall.return_value = rows
        res = rc.check_headlines(db)
        self.assertEqual(res["headline_rows_checked"], 4)
        self.assertEqual(res["other_stock"], 1)
        self.assertEqual(res["other_stock_scored"], 1)
        self.assertEqual(res["other_stock_by_source"], {"alphavantage": 1})
        self.assertEqual(res["sample_ids"], [1])
        self.assertEqual(res["not_named"], 1)
        sql = str(db.execute.call_args[0][0])
        self.assertIn("finnhub_news", sql)
        self.assertIn("is_ambiguous_symbol", sql)   # only rows still shown


if __name__ == "__main__":
    unittest.main()
