"""X instrument gate: a call on a coin, token, futures contract or commodity
is not priced as the stock with the same symbol.

The texts below are real X posts from the 2026-12-23 export (shortened);
the stock prices are the entry prices the evaluator stored for them.
"""
import os
import sys
import types
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.x_instrument_gate import (  # noqa: E402
    REASON, check_x_instrument, price_levels)
from jobs import x_scraper as xs  # noqa: E402

NOW = datetime(2026, 6, 13, tzinfo=timezone.utc)

FET_631905 = ("$FET BULLISH REVERSAL LOADING\n\nBears thought $0.1824 PWL was the "
              "bottom... it WAS the bottom\n\nNow reclaiming PDH $0.2046 with intent\n\n"
              "Current: $0.2050\n\nTarget 1: $0.2200\nTarget 2: $0.2400-0.2500 zone\n"
              "Final Target: PWH $0.2889")
H_632595 = ("$H TRADE UPDATE\n\nCut at least 30% of your position when it reaches "
            "63-62. Take entries again when the price goes to the mentioned levels.")
ES_633584 = ("6/4 trade recap:\n\n2 alerts, 2 wins\n\n$SPY 6/5 753C +100%\n\n6/5 756C "
             "+60%\n\n+$10,500 OTD\n\nPlan:\n\n-Wait for $ES 7530's zone to alert longs "
             "\n\n-Target 7570\n\nFrom entry to PT -> $ES +63pt long")


class HeldTest(unittest.TestCase):
    """Posts about another instrument are held."""

    def assertHeld(self, ticker, body, target, price):
        g = check_x_instrument(ticker, body, target, price)
        self.assertTrue(g.hold, f"{ticker}: {g.as_dict()}")
        self.assertEqual(g.reason, REASON)
        return g

    def test_fet_token_priced_as_forum_energy(self):
        self.assertHeld("FET", FET_631905, None, 52.96)

    def test_h_token_priced_as_hyatt(self):
        self.assertHeld("H", H_632595, 0.62, 193.72)

    def test_es_futures_priced_as_eversource(self):
        g = self.assertHeld("ES", ES_633584, 7570.0, 69.88)
        self.assertIn("futures_words", g.signals)

    def test_trading_pair_holds_on_its_own(self):
        body = ("$C/USDT LEVERAGE: 75x ENTRY PRICE: 0.1130 2nd ENTRY: 0.1110 "
                "TAKE- PROFIT 0.1160- 0.1190 STOP LOSS: 0.1060")
        g = self.assertHeld("C", body, None, 133.38)
        self.assertEqual(g.signals, ["pair"])
        # no stock price needed for a pair
        self.assertHeld("C", body, None, None)

    def test_futures_contract_notation(self):
        for body in ("Long /ES from 6010", "ES_F holding the level",
                     "ESZ6 bid at the open", "ES1! breaking out"):
            with self.subTest(body=body):
                self.assertHeld("ES", body, None, 70.0)

    def test_gold_spot_priced_as_barrick(self):
        body = ("Gold charts nested Bear Flags, pointing to a downside target of "
                "$4,100. $GOLD is now in a bear flag")
        self.assertHeld("GOLD", body, 4100.0, 40.76)

    def test_crude_priced_as_wt_offshore(self):
        body = ("Crude Oil starts to look Bearish. $WTI is showing signs of a "
                "reversal as it fails to print new highs near $98")
        self.assertHeld("WTI", body, None, 3.15)

    def test_known_coin_with_coin_words_and_no_stock_level(self):
        body = ("SUI is the strongest altcoin, along with $XRP If $SUI breaks the "
                "blue resistance line, it will easily reach $18.")
        self.assertHeld("SUI", body, 18.0, 128.3)

    def test_coin_style_prices_far_below_the_stock(self):
        body = ("$ROBO is knocking on the door of a major breakout. CMP: $0.02115 "
                "Target 1: $0.02180 Target 2: $0.02285 Support: $0.02058")
        self.assertHeld("ROBO", body, None, 83.38)

    def test_known_coin_without_a_stock_price(self):
        body = "#SEI $SEI LONG TRADE  ENTRY: 0.068  TARGET: 0.0754  STOPLOSS: 0.06545"
        self.assertHeld("SEI", body, None, None)

    def test_bitcoin_level_on_a_bitcoin_fund(self):
        body = ("bitcoin $65,000 is tough resistance. If it can break through it, "
                "$73,000 area is next.")
        self.assertHeld("IBIT", body, 73000.0, 37.74)


class PassedTest(unittest.TestCase):
    """Posts about the stock pass, as before."""

    def assertPassed(self, ticker, body, target, price):
        g = check_x_instrument(ticker, body, target, price)
        self.assertFalse(g.hold, f"{ticker}: {g.as_dict()}")

    def test_plain_stock_call(self):
        self.assertPassed("NVDA", "$NVDA to $200 by Q2 2027", 200.0, 150.0)

    def test_coin_on_the_coin_list_is_left_alone(self):
        # BTC is priced as the coin already.
        self.assertPassed("BTC", "BTC/USDT long, bitcoin to $120,000", 120000.0, None)

    def test_penny_stock_with_a_far_target(self):
        body = ("$DVLT Price Target $8 thats over +1000% upside potential ! Datavault "
                "AI Inc is now trading around $0.6066-$0.6078")
        self.assertPassed("DVLT", body, 8.0, 0.6183)

    def test_coin_word_stock_on_the_collision_list(self):
        # W is also a token, but this is Wayfair at $71.
        self.assertPassed("W", "Monster candle today $W  Let's see if we can push "
                               "to $85 this week.", 85.0, 71.34)

    def test_crypto_stock_quoting_bitcoin(self):
        body = ("The look of a tired man reading a boring script. $COIN down to $100 "
                "range  $BTC down to $38,000")
        self.assertPassed("COIN", body, 100.0, 201.8)

    def test_options_flow_post(self):
        body = ("HUGE $1.856 MILLION Whale Bet on CSCO 140 Calls (July 17, 2026). "
                "Whales bought 6,880 contracts of the July 17, 2026 $140 Call at an "
                "average price of $2.70, for a total premium of $1.856 Million. "
                "Smart money is active.")
        self.assertPassed("CSCO", body, None, 126.5)

    def test_stock_post_with_a_crude_oil_aside(self):
        body = ("$BATL Surges 78%+ on Trump Iran Comments. Battalion Oil ($BATL) is "
                "rocketing +78.63% to $2.34 on explosive volume. WTI Crude futures "
                "jumped to $91.")
        self.assertPassed("BATL", body, None, 2.06)

    def test_crypto_tailwind_on_a_stock(self):
        self.assertPassed("SOFI", "$SOFI LOAD UP. Crypto tailwinds fee revenue, "
                                  "target $30", 30.0, 19.3)

    def test_futures_root_that_is_just_the_stock(self):
        # CL is Colgate here: no futures words, price on the stock scale.
        self.assertPassed("CL", "$CL breaking out, $85 next", 85.0, 78.0)

    def test_no_ticker(self):
        self.assertPassed("", "anything", None, None)


class LevelsTest(unittest.TestCase):
    def test_skips_money_percent_and_strikes(self):
        body = ("+$10,500 OTD. $SPY 6/5 753C +100%. $2.08 Million bet. EPS $2.24. "
                "Entry: 1.54 target $1.69")
        lv = price_levels(body)
        self.assertIn(1.54, lv)
        self.assertIn(1.69, lv)
        for bad in (10500.0, 753.0, 100.0, 2.08):
            self.assertNotIn(bad, lv)

    def test_european_decimal(self):
        self.assertIn(6.77, price_levels("set a bottom at $6,77"))
        self.assertIn(73000.0, price_levels("$73,000 area is next"))


class _Result:
    def first(self):
        return None


class _FakeDB:
    def __init__(self):
        self.added = []

    def execute(self, *a, **k):
        return _Result()

    def add(self, row):
        self.added.append(row)


class InsertTest(unittest.TestCase):
    """_insert_prediction stores a held call hidden and unscored."""

    def setUp(self):
        import jobs.news_scraper as ns
        import jobs.prediction_validator as pv
        self._saved = (ns.find_forecaster, pv.prediction_exists_cross_scraper,
                       xs.X_INSTRUMENT_GATE, xs.X_CASHTAG_GUARD,
                       xs._instrument_hold)
        ns.find_forecaster = lambda name, db: types.SimpleNamespace(id=1)
        pv.prediction_exists_cross_scraper = lambda *a, **k: False
        xs.X_INSTRUMENT_GATE = True
        xs.X_CASHTAG_GUARD = False

    def tearDown(self):
        import jobs.news_scraper as ns
        import jobs.prediction_validator as pv
        (ns.find_forecaster, pv.prediction_exists_cross_scraper,
         xs.X_INSTRUMENT_GATE, xs.X_CASHTAG_GUARD,
         xs._instrument_hold) = self._saved

    def _insert(self, ticker, body, target, stock_price, tf="3 months"):
        import services.price_store as ps
        saved = ps.get_close
        ps.get_close = lambda t, d, db=None, **k: stock_price
        try:
            db = _FakeDB()
            ok = xs._insert_prediction(
                db, ticker, "bullish", target, 90, "someone", body,
                "1234567890", "https://x.com/s/1234567890", NOW,
                timeframe_text=tf)
        finally:
            ps.get_close = saved
        self.assertTrue(ok)
        return db.added[0]

    def test_coin_call_is_hidden_and_unscored(self):
        row = self._insert("FET", FET_631905, None, 52.96)
        self.assertTrue(row.is_ambiguous_symbol)
        self.assertTrue(row.evaluation_deferred)
        self.assertEqual(row.evaluation_deferred_reason, "other_instrument")

    def test_futures_call_is_hidden_and_unscored(self):
        row = self._insert("ES", ES_633584, 7570.0, 69.88)
        self.assertEqual(row.evaluation_deferred_reason, "other_instrument")

    def test_stock_call_is_scored_as_before(self):
        row = self._insert("NVDA", "$NVDA to $200 by Q2 2027", 200.0, 150.0)
        self.assertFalse(row.is_ambiguous_symbol)
        self.assertFalse(row.evaluation_deferred)
        self.assertIsNone(row.evaluation_deferred_reason)

    def test_no_date_still_wins_for_a_stock_call(self):
        row = self._insert("NVDA", "$NVDA to $200", 200.0, 150.0, tf=None)
        self.assertEqual(row.evaluation_deferred_reason, "no_date")

    def test_switch_off_inserts_as_before(self):
        xs.X_INSTRUMENT_GATE = False
        row = self._insert("FET", FET_631905, None, 52.96)
        self.assertFalse(row.is_ambiguous_symbol)
        self.assertFalse(row.evaluation_deferred)

    def test_gate_error_fails_open(self):
        import services.x_instrument_gate as g
        saved = g.check_x_instrument
        g.check_x_instrument = lambda *a, **k: 1 / 0
        try:
            row = self._insert("FET", FET_631905, None, 52.96)
        finally:
            g.check_x_instrument = saved
        self.assertFalse(row.is_ambiguous_symbol)
        self.assertFalse(row.evaluation_deferred)

    def test_other_instrument_is_not_a_shown_unscored_reason(self):
        # Held rows are hidden, not shown as "not scored".
        from services.prediction_visibility import UNSCORED_REASONS
        self.assertNotIn("other_instrument", UNSCORED_REASONS)


class ForeignCurrencyTest(unittest.TestCase):
    """2026-12-28 free-tool scan: NVO 786378 'pt 409 DKK', HAG 786384 '117€'."""

    def test_dkk_target_held(self):
        r = check_x_instrument("NVO", "$NVO Novo Nordisk breakout, my pt 409 DKK by summer", 409.0, 48.0)
        self.assertTrue(r.hold)
        self.assertIn("foreign_currency_target", r.signals)

    def test_euro_sign_after_and_before(self):
        self.assertTrue(check_x_instrument("HAG", "$HAG Hensoldt target 117€ next", 117.0, None).hold)
        self.assertTrue(check_x_instrument("HAG", "$HAG Hensoldt target €117.50", 117.5, None).hold)
        self.assertTrue(check_x_instrument("BP", "$BP to £5.20 this year", 5.2, 34.0).hold)

    def test_dollar_target_with_other_currency_mention_passes(self):
        body = "$NVO pt $72. In Copenhagen the stock is 470 DKK."
        self.assertFalse(check_x_instrument("NVO", body, 72.0, 48.0).hold)

    def test_plain_targets_pass(self):
        self.assertFalse(check_x_instrument("NVDA", "$NVDA to $200 by Q2 2027", 200.0, 150.0).hold)
        self.assertFalse(check_x_instrument("SOFI", "$SOFI 30 next", 30.0, 25.0).hold)
        # words that only look like a currency code
        self.assertFalse(check_x_instrument("AAPL", "$AAPL 300 eurozone demand", 300.0, 250.0).hold)

    def test_amounts_parser(self):
        from services.x_instrument_gate import foreign_currency_amounts as f
        self.assertEqual(f("pt 409 DKK"), [409.0])
        self.assertEqual(f("€1,250.5 and 3,40 kr"), [1250.5, 3.4])
        self.assertEqual(f("$409 and 12%"), [])


if __name__ == "__main__":
    unittest.main()


def test_empty_coin_list_passes_everything(monkeypatch):
    from services import x_instrument_gate as g
    monkeypatch.setattr(g, "_COIN_LIST", {})
    r = g.check_x_instrument("BTC", "BTC/USDT long, crypto bull to 150k", 150000.0, None)
    assert r.hold is False and "unavailable" in r.detail
