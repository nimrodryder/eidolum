"""A target date exactly between two trading days must take the EARLIER
day's close, whatever order the bars arrive in (28 Dec 2026: 6 of 454
re-scored calls took the later day because price_store.get_history had no
ORDER BY and _closest_price kept the first tie it met)."""
from datetime import date, datetime

from jobs.historical_evaluator import _closest_price
from jobs.evaluate_predictions import _find_closest_price
from services.price_bars_check import scored_bar_day


def _both_orders(bars):
    items = list(bars.items())
    return dict(items), dict(reversed(items))


def test_saturday_after_good_friday_takes_thursday_either_order():
    # Good Friday 18 Apr 2025: Sat 19 Apr is 2 days from Thu 17 and Mon 21.
    bars = {"2025-04-16": 1.0, "2025-04-17": 2.0, "2025-04-21": 3.0, "2025-04-22": 4.0}
    for prices in _both_orders(bars):
        assert _closest_price(prices, date(2025, 4, 19)) == 2.0
        assert _closest_price(prices, datetime(2025, 4, 19, 16, 0)) == 2.0


def test_one_day_closure_takes_day_before_either_order():
    # Thanksgiving Thu 23 Nov 2017: Wed 22 and Fri 24 are 1 day away.
    bars = {"2017-11-22": 10.0, "2017-11-24": 11.0}
    for prices in _both_orders(bars):
        assert _closest_price(prices, date(2017, 11, 23)) == 10.0


def test_matches_scored_bar_day():
    for day, bars in (
        (date(2025, 4, 19), {"2025-04-17": 2.0, "2025-04-21": 3.0}),
        (date(2017, 11, 23), {"2017-11-22": 10.0, "2017-11-24": 11.0}),
        (date(2026, 12, 26), {"2026-12-24": 5.0, "2026-12-28": 6.0}),
    ):
        want = bars[scored_bar_day(day).isoformat()]
        for prices in _both_orders(bars):
            assert _closest_price(prices, day) == want


def test_no_tie_still_nearest_and_limit_kept():
    prices = {"2025-01-06": 1.0, "2025-01-10": 2.0}
    assert _closest_price(dict(reversed(list(prices.items()))), date(2025, 1, 9)) == 2.0
    assert _closest_price({"2025-01-01": 1.0}, date(2025, 1, 7)) is None
    assert _closest_price({"2025-01-07": 9.0, "2025-01-06": 1.0}, date(2025, 1, 7)) == 9.0


def test_old_evaluator_same_tie_rule():
    bars = {"2017-11-22": 10.0, "2017-11-24": 11.0}
    for prices in _both_orders(bars):
        assert _find_closest_price(prices, date(2017, 11, 23)) == 10.0
