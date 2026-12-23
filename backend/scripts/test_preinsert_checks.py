"""Offline tests for preinsert_checks (no DB).

    python3 -m pytest backend/scripts/test_preinsert_checks.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.preinsert_checks import check_call, blocking  # noqa: E402

COINS = {"BTC", "XRP", "XLM", "SOL"}.__contains__


def codes(**kw):
    call = kw.pop("call")
    return {f["code"] for f in check_call(call, is_crypto=COINS, **kw)}


def call(**kw):
    base = {"ticker": "XRP", "direction": "bullish", "price_target": None,
            "timeframe_days": 30, "explicit_timeframe": True,
            "verbatim_quote": "I think we go to 195 next month"}
    base.update(kw)
    return base


T = "blah blah so I think we go to 195 next month and then more blah"


def test_lost_decimal_point_blocks_with_suggestion():
    fl = check_call(call(price_target=195), transcript=T, price=1.95, is_crypto=COINS)
    f = [x for x in fl if x["code"] == "target_scale"][0]
    assert f["severity"] == "block" and abs(f["suggested"] - 1.95) < 1e-6
    assert blocking(fl)


def test_lost_thousands_blocks():
    q = "bitcoin back to 933 soon"
    c = call(ticker="BTC", price_target=933, verbatim_quote=q)
    fl = check_call(c, transcript="x " + q + " y", price=93300.0, is_crypto=COINS)
    f = [x for x in fl if x["code"] == "target_scale"][0]
    assert abs(f["suggested"] - 93300) < 1


def test_real_million_call_only_warns():
    q = "bitcoin will be a million dollars"
    c = call(ticker="BTC", price_target=1_000_000, verbatim_quote=q,
             timeframe_days=2000)
    fl = check_call(c, transcript=q, price=69000.0, is_crypto=COINS)
    got = {f["code"] for f in fl}
    assert "target_far" in got and "window_capped" in got and not blocking(fl)


def test_index_level_as_spy_target():
    q = "the S&P goes to 6500 this year"
    c = call(ticker="SPY", price_target=6500, verbatim_quote=q)
    assert "index_level_as_etf" in codes(call=c, transcript=q, price=650.0)


def test_coin_priced_as_stock():
    q = "SUI is my favourite coin, going to 4"
    c = call(ticker="SUI", price_target=4, verbatim_quote=q)
    fl = check_call(c, transcript=q, price=125.0, is_crypto=COINS)
    assert "coin_priced_as_stock" in {f["code"] for f in fl} and blocking(fl)


def test_sui_stock_talk_is_not_flagged():
    q = "Sun Communities, SUI, the REIT goes to 140"
    c = call(ticker="SUI", price_target=140, verbatim_quote=q)
    assert "coin_priced_as_stock" not in codes(call=c, transcript=q, price=125.0)


def test_quote_not_verbatim_blocks():
    c = call(price_target=2, verbatim_quote="something never said")
    assert "quote_not_verbatim" in codes(call=c, transcript=T, price=1.9)


def test_html_entities_still_match():
    q = "S&amp;P goes higher to 700"
    c = call(ticker="SPY", price_target=700, verbatim_quote="S&P goes higher to 700")
    assert "quote_not_verbatim" not in codes(call=c, transcript=q, price=650.0)


def test_wrong_side_and_default_window():
    q = "it goes to 22,000 or higher"
    c = call(ticker="BTC", price_target=22000, verbatim_quote=q, explicit_timeframe=False)
    got = codes(call=c, transcript=q, price=23010.0)
    assert {"target_wrong_side", "window_not_stated"} <= got


def test_target_in_words_with_k():
    q = "we hit 100k by summer"
    c = call(ticker="BTC", price_target=100000, verbatim_quote=q)
    assert "target_not_in_text" not in codes(call=c, transcript=q, price=90000.0)


def test_clean_call_has_no_block():
    fl = check_call(call(price_target=2.2, verbatim_quote="to 2.2 next month"),
                    transcript="we go to 2.2 next month", price=1.95, is_crypto=COINS)
    assert not blocking(fl)


def test_comma_numbers_found_nearby():
    q = "we rally back to 100,000 by summer"
    c = call(ticker="BTC", price_target=100000, verbatim_quote=q)
    assert "target_not_in_text" not in codes(call=c, transcript=q, price=90000.0)


def test_big_number_said_with_comma_is_not_held():
    q = "SOL to over $10,000 per SOL by 2030"
    c = call(ticker="SOL", price_target=10000, verbatim_quote=q)
    fl = check_call(c, transcript=q, price=150.0, is_crypto=COINS)
    assert not blocking(fl) and "target_far" in {f["code"] for f in fl}


def test_suggestion_follows_direction():
    q = "75 touch, then into the dollar"
    c = call(ticker="XRP", price_target=75, verbatim_quote=q)
    fl = check_call(c, transcript=q, price=0.227, is_crypto=COINS)
    f = [x for x in fl if x["code"] == "target_scale"][0]
    assert abs(f["suggested"] - 0.75) < 1e-9


def test_extreme_stock_target_blocks():
    q = "Tesla is a 3000 dollar stock in five years"
    c = call(ticker="TSLA", price_target=3000, verbatim_quote=q)
    fl = check_call(c, transcript=q, price=336.0, is_crypto=COINS)
    assert "target_extreme_stock" in {f["code"] for f in fl} and blocking(fl)
