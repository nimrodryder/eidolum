"""A far target that was really said is not scored as if there were no target.

Live row 625300 (TSLA to $1,400 from $175.79): today's sanity check drops the
target, the call is scored on direction only and shows "right" after a 103%
rise. The draft rule keeps a far target when the number is in the stored words.
"""
import pytest

from services.target_said import number_in_quote, numbers_in, target_decision
from services.target_sanity import sanity_check_target

TSLA_QUOTE = "I think Tesla is going to $1,400 a share by 2027, mark my words."


def test_todays_rule_drops_a_far_target_that_was_really_said():
    # the gap itself: 696% above the price, over a ~3-year window -> dropped
    assert sanity_check_target(175.79, 1400, 1072, direction="bullish") is None


def test_far_target_in_the_quote_is_kept():
    assert target_decision(175.79, 1400, 1072, "bullish", TSLA_QUOTE) == ("keep", 1400.0)


def test_far_target_not_in_the_quote_falls_back_to_direction():
    # "to the moon" with a number the reader made up -> direction only, as today
    q = "Tesla to the moon, this thing is going way higher."
    assert target_decision(175.79, 1400, 1072, "bullish", q) == ("direction", None)


def test_far_target_without_words_is_unconfirmed_not_scored_either_way():
    # Wall St feed rows have no quote: today's direction-only scoring is not
    # assumed; the caller decides (split fix first)
    assert target_decision(175.79, 1400, 1072, "bullish", None) == ("unconfirmed", None)


def test_wrong_side_target_stays_direction_only_even_if_written():
    # "EPS of $6.20" read as a price on a $511 stock: the direction stands
    assert target_decision(511, 6.2, 365, "bullish", "EPS of $6.20 next year, the stock goes up") == ("direction", None)


def test_near_target_unchanged():
    assert target_decision(100, 120, 365, "bullish", None) == ("keep", 120.0)
    assert target_decision(100, None, 365, "bullish", "no number") == ("none", None)


@pytest.mark.parametrize("quote,target,want", [
    ("going to $1,400", 1400, True),
    ("1400 dollars", 1400, True),
    ("a 1.4k stock soon", 1400, True),
    ("$1.4K", 1400, True),
    ("price target 1399.5", 1400, True),        # within 0.5%
    ("Q3 revenue of 14 billion", 1400, False),
    ("S&P500 and NVDA", 500, False),
    ("", 1400, None),
    (None, 1400, None),
])
def test_number_in_quote(quote, target, want):
    assert number_in_quote(target, quote) is want


def test_numbers_in_reads_formats():
    assert numbers_in("from $175.79 to $1,400 or 2k") == [175.79, 1400.0, 2000.0]
