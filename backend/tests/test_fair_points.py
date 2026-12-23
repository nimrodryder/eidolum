"""Two-list points form (services/fair_points.py), DRAFT.

Numbers checked here come from /mnt/project-files/scoring/fair-score/test-50-50/
(RESULT.md, recalibration round, tool-run 2026-12-23).
"""
import pytest

from services import fair_points as fp

# Changing the rule must be deliberate: update this only with a new test run.
FINGERPRINT = "091ab33677f9308d"


def test_rule_is_frozen():
    assert fp.points_fingerprint() == FINGERPRINT
    assert len(fp.R_GRID) == len(fp.E0_GRID) == 60 and fp.MIN_PRICED == 20


def test_easy_target_earns_less_than_a_bold_one_both_reached():
    easy = fp.forecast_points("bullish", 175, 182, 180, None, 365)
    bold = fp.forecast_points("bullish", 175, 262, 260, None, 365)
    assert easy.direction == bold.direction == 1.0
    assert easy.exactness == pytest.approx(33.2, abs=0.1)
    assert bold.exactness == pytest.approx(50.0)
    assert easy.exactness < bold.exactness


def test_wrong_direction_gives_no_exactness_and_bare_has_none():
    assert fp.forecast_points("bullish", 100, 90, 130, None, 365).exactness == 0.0
    bare = fp.forecast_points("bullish", 100, 110, None, None, 365)
    assert bare.exactness is None and bare.direction == 1.0


def test_hype_earns_no_more_than_two_typical_moves():
    # 2 typical moves reached vs 10x reached in a year: both capped at 50
    two = fp.forecast_points("bullish", 100, 141, 140, None, 365)
    ten = fp.forecast_points("bullish", 100, 1001, 1000, None, 365)
    assert two.exactness == pytest.approx(50.0) and ten.exactness <= 50.0
    # 10x NOT reached: a 40% rise earns less than when the target was 2 typical moves
    ten_half = fp.forecast_points("bullish", 100, 140, 1000, None, 365)
    assert ten_half.exactness < two.exactness


def test_correct_bare_direction_never_lowers_the_full_score():
    priced = [fp.forecast_points("bullish", 100, 120, 115, None, 365) for _ in range(20)]
    base = fp.person_points(priced)
    more = fp.person_points(priced + [fp.forecast_points("bullish", 100, 110, None, None, 365)])
    assert more.full >= base.full - 1e-9 and more.exactness == base.exactness


def test_full_list_needs_twenty_priced_forecasts():
    pts = [fp.forecast_points("bullish", 100, 120, 115, None, 365) for _ in range(19)]
    pts += [fp.forecast_points("bullish", 100, 110, None, None, 365) for _ in range(30)]
    pp = fp.person_points(pts)
    assert not pp.on_full_list and pp.direction == pytest.approx(50.0) and pp.priced == 19
    assert "too few forecasts with a price" in fp.person_line(pp)
    pp20 = fp.person_points(pts + [fp.forecast_points("bullish", 100, 120, 115, None, 365)])
    assert pp20.on_full_list


def test_held_calls_are_left_out():
    held = fp.forecast_points("bullish", 100, 110, 5000, None, 365)   # 50x off the price
    assert not held.scored
    assert fp.person_points([held]).direction is None


def test_hold_calls_count_in_direction_only():
    h = fp.forecast_points("neutral", 100, 101, None, None, 365)
    assert 0.9 < h.direction <= 1.0 and h.exactness is None


def test_person_line_and_guesser():
    pts = [fp.forecast_points("bullish", 100, 120, 115, None, 365) for _ in range(20)]
    pts += [fp.forecast_points("bearish", 100, 120, None, None, 365) for _ in range(5)]
    pp = fp.person_points(pts)
    g = fp.always_up_direction([(100, 120, 365)] * 25)
    line = fp.person_line(pp, g)
    assert line.startswith("Direction 40 of 50") and "a price in 20 of 25" in line
    assert "always saying up would have scored 50 of 50" in line


def test_no_skill_expectation_is_flat_across_sizes_by_construction():
    # w(r) * E0(r) is constant up to 2 typical moves
    for i in (0, 20, 40, 59):
        assert fp._w(fp.R_GRID[i]) * fp.E0_GRID[i] == pytest.approx(1.0)
