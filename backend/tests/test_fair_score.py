"""Fair forecast score (rule G) — unit tests and the change guard.

The worked examples are the ones in docs/fair_score.md: Apple at 300, one
year, ends at 350 (also 400 and 270).
"""
import json
import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.fair_score import (  # noqa: E402
    DEFAULT_SETTINGS, FairScoreSettings, HELD_REASONS, PersonScore, call_line,
    merge_repeats, min_move_pct, person_line, person_score, rule_fingerprint,
    score_call, sort_key, touched_target_on, typ_pct, way_words,
)

HERE = os.path.dirname(__file__)
LAST_RUN = os.path.join(HERE, "..", "evals", "fair_score", "last_run.json")


def pts(sc):
    return round(sc.won), round(sc.on_table)


# ── Worked examples: Apple at 300, one year ────────────────────────────────

@pytest.mark.parametrize("end,target,expected", [
    (350, None, (50, 50)),   # "will rise"
    (350, 400, (66, 81)),    # "will reach 400"
    (350, 310, (57, 57)),    # "will reach 310": tiny number, barely more weight
    (350, 3000, (57, 92)),   # "10x": hype law, read as 600
    (400, None, (50, 50)),
    (400, 400, (81, 81)),
    (400, 3000, (64, 92)),
    (270, None, (0, 50)),
    (270, 400, (0, 81)),
    (270, 3000, (0, 92)),
])
def test_apple_up_calls(end, target, expected):
    assert pts(score_call("bullish", 300, end, target, None, 365)) == expected


def test_apple_will_fall():
    assert pts(score_call("bearish", 300, 350, None, None, 365)) == (0, 50)
    assert pts(score_call("bearish", 300, 270, None, None, 365)) == (50, 50)


def test_apple_percentages_and_words():
    sc = score_call("bullish", 300, 350, 400, None, 365)
    assert round(100 * sc.won / sc.on_table) == 81
    assert sc.share_of_way == pytest.approx(0.5)
    assert call_line(sc) == "Right direction, half of the way · 66 of 81"
    hype = score_call("bullish", 300, 350, 3000, None, 365)
    assert hype.hype is True and round(100 * hype.won / hype.on_table) == 62
    assert score_call("bullish", 300, 350, 400, None, 365).hype is False


def test_range_scores_the_middle():
    rng = score_call("bullish", 300, 350, 350, 450, 365)
    single = score_call("bullish", 300, 350, 400, None, 365)
    assert pts(rng) == pts(single) == (66, 81)
    assert rng.number_used == 400


def test_if_apple_falls_the_bolder_call_loses_more():
    rise = score_call("bullish", 300, 270, None, None, 365)
    to400 = score_call("bullish", 300, 270, 400, None, 365)
    assert rise.on_table - rise.won == 50
    assert round(to400.on_table - to400.won) == 81


# ── Rule pieces ────────────────────────────────────────────────────────────

def test_typical_move():
    assert typ_pct(365, "bullish") == pytest.approx(20.0)
    assert typ_pct(365, "bearish") == pytest.approx(16.5)
    assert typ_pct(365, "neutral") == pytest.approx(16.5)
    assert typ_pct(4 * 365, "bullish") == pytest.approx(40.0)
    assert typ_pct(1, "bullish") == 2.0  # floor


def test_min_move_is_the_live_table():
    from jobs.historical_evaluator import _MIN_MOVEMENT
    assert min_move_pct(365) == _MIN_MOVEMENT[365] == 4
    assert min_move_pct(60) == _MIN_MOVEMENT[90]


def test_direction_needs_the_minimum_move():
    # +3% in a year is under the 4% minimum: direction not won.
    sc = score_call("bullish", 100, 103, None, None, 365)
    assert sc.direction_right is False and sc.won == 0
    assert score_call("bullish", 100, 104, None, None, 365).won == 50


def test_passing_the_number_is_not_an_error():
    sc = score_call("bullish", 100, 200, 120, None, 365)
    assert sc.share_of_way == 1.0 and sc.won == pytest.approx(sc.on_table)


def test_tiny_target_adds_almost_nothing():
    vague = score_call("bullish", 100, 130, None, None, 365)
    tiny = score_call("bullish", 100, 130, 101, None, 365)
    assert tiny.on_table - vague.on_table < 2.5
    assert tiny.won / tiny.on_table == pytest.approx(1.0)


def test_number_never_has_fewer_points_than_the_vague_twin():
    for end in (60, 90, 99, 100, 103, 110, 140, 250):
        for tgt in (101, 105, 120, 150, 200, 900):
            for direction, t in (("bullish", tgt), ("bearish", 10000 / tgt)):
                vague = score_call(direction, 100, end, None, None, 180)
                named = score_call(direction, 100, end, t, None, 180)
                if named.scored:
                    assert named.won >= vague.won - 1e-9


def test_bearish_number():
    sc = score_call("bearish", 100, 90, 80, None, 365)  # half way down
    assert sc.share_of_way == pytest.approx(0.5)
    assert sc.direction_right is True


TODAY_HOLDS = FairScoreSettings(hold_rule="today")


def test_holds_default_is_smooth_k_225():
    assert DEFAULT_SETTINGS.hold_rule == "smooth" and DEFAULT_SETTINGS.hold_width_k == 2.25
    k, typ = 2.25, typ_pct(365, "neutral")
    assert typ == pytest.approx(16.5)
    assert score_call("neutral", 100, 100, None, None, 365).won == 50
    half = score_call("neutral", 100, 100 + k * typ / 2, None, None, 365)
    assert half.won == pytest.approx(25)
    assert score_call("neutral", 100, 100 - k * typ, None, None, 365).won == 0
    assert score_call("neutral", 100, 300, None, None, 365).on_table == 50
    # 90 days: typ 8.2%, width about 18.4%
    assert typ_pct(90, "neutral") * k == pytest.approx(18.43, abs=0.05)


def test_holds_todays_rule_option():
    assert score_call("neutral", 100, 105, None, None, 365, settings=TODAY_HOLDS).won == 50
    assert score_call("neutral", 100, 92, None, None, 90, settings=TODAY_HOLDS).won == 25
    assert score_call("neutral", 100, 111, None, None, 365, settings=TODAY_HOLDS).won == 0


def test_hold_width_is_a_setting():
    wide = FairScoreSettings(hold_width_k=5.0)
    a = score_call("neutral", 100, 120, None, None, 365)
    b = score_call("neutral", 100, 120, None, None, 365, settings=wide)
    assert b.won > a.won


@pytest.mark.parametrize("args,reason", [
    (("bullish", 100, 120, 130, None, None), "no_date"),
    (("bullish", 100, 120, 130, None, 0), "no_date"),
    (("bullish", None, 120, 130, None, 90), "no_prices"),
    (("sideways", 100, 120, None, None, 90), "unknown_direction"),
    (("bullish", 100, 120, 110, 300, 365), "range_too_wide"),
    (("bullish", 100, 120, 90, 110, 365), "start_inside_range"),
    (("bullish", 100, 120, 90, None, 365), "number_wrong_side"),
    (("bearish", 100, 80, 110, None, 365), "number_wrong_side"),
    (("bullish", 100, 120, 2500, None, 365), "number_far_off_price"),
    (("bullish", 100, 120, 4, None, 365), "number_far_off_price"),
])
def test_held_aside(args, reason):
    sc = score_call(*args)
    assert sc.held_reason == reason and not sc.scored
    assert sc.on_table == 0 and sc.won == 0
    assert call_line(sc) == HELD_REASONS[reason]


def test_flags_hold_aside():
    assert score_call("bullish", 100, 120, 130, None, 90,
                      source_flags={"split_unresolved"}).held_reason == "split_unresolved"
    assert score_call("bullish", 100, 120, None, None, 90,
                      source_flags=["price_series_mismatch"]).held_reason == "price_series_mismatch"


def test_touched_target_on():
    closes = {"2026-01-02": 300, "2026-03-10": 401, "2026-04-01": 405, "_current": 999}
    assert touched_target_on("bullish", 400, closes, "2026-01-02", "2026-12-31") == date(2026, 3, 10)
    assert touched_target_on("bullish", 500, closes, "2026-01-02", "2026-12-31") is None
    assert touched_target_on("bearish", 301, closes, "2026-01-01", "2026-12-31") == date(2026, 1, 2)
    assert touched_target_on("bullish", 400, closes, "2026-01-02", "2026-03-01") is None


# ── Person number ──────────────────────────────────────────────────────────

def test_person_percent_is_points_won_over_points_on_table():
    calls = [score_call("bullish", 300, 350, t, None, 365) for t in (None, 400, 3000)]
    calls.append(score_call("bearish", 300, 350, None, None, 365))
    calls.append(score_call("bullish", 300, 350, 130, 900, 365))  # held aside
    p = person_score(calls)
    assert p.calls == 4 and p.held == 1
    assert p.on_table == pytest.approx(50 + 81.25 + 91.667 + 50, abs=0.01)
    assert p.shown_percent() == round(100 * (50 + 65.625 + 56.944) / 272.917)
    assert person_line(p) == f"Of what they said, {p.shown_percent()}% happened · 4 checked calls"


def test_merge_repeats_keeps_first_in_month():
    rows = [
        {"id": 2, "forecaster": 7, "ticker": "aapl", "direction": "bullish", "said_on": "2026-03-20"},
        {"id": 1, "forecaster": 7, "ticker": "AAPL", "direction": "bullish", "said_on": "2026-03-02"},
        {"id": 3, "forecaster": 7, "ticker": "AAPL", "direction": "bullish", "said_on": "2026-04-01"},
        {"id": 4, "forecaster": 7, "ticker": "AAPL", "direction": "bearish", "said_on": "2026-03-25"},
        {"id": 5, "forecaster": 8, "ticker": "AAPL", "direction": "bullish", "said_on": "2026-03-21"},
    ]
    assert sorted(r["id"] for r in merge_repeats(rows)) == [1, 3, 4, 5]


def test_sort_key_prefers_more_on_the_table_at_equal_percent():
    small = PersonScore(calls=30, on_table=1500, won=900)    # 60%
    big = PersonScore(calls=300, on_table=15000, won=9000)   # 60%
    assert sort_key(big, 0.48) > sort_key(small, 0.48)


def test_way_words():
    assert way_words(None) is None
    assert way_words(0) == "none of the way"
    assert way_words(0.5) == "half of the way"
    assert way_words(1) == "all of the way"
    assert way_words(0.33) == "33% of the way"


# ── Change guard ───────────────────────────────────────────────────────────

def test_rule_change_needs_a_passing_check_run():
    """Any change to the scoring rule changes the fingerprint. To make this
    pass again, run scripts/fair_score_checks.py on a dump; it rewrites
    evals/fair_score/last_run.json, and every check R1-R8 must pass."""
    with open(LAST_RUN) as f:
        last = json.load(f)
    assert last["rule_fingerprint"] == rule_fingerprint(), (
        "The fair-score rule changed. Re-run: python scripts/fair_score_checks.py "
        "--calls <dump.csv> and commit evals/fair_score/last_run.json")
    assert last["all_pass"] is True, f"Checks failing in the last run: {last.get('failed')}"
    assert all(c["pass"] for c in last["checks"].values())


def test_fingerprint_moves_with_any_rule_change():
    base = rule_fingerprint()
    assert rule_fingerprint(FairScoreSettings(hype_multiple=4.0)) != base
    assert rule_fingerprint(FairScoreSettings(hold_rule="today")) != base
    assert rule_fingerprint(FairScoreSettings(hold_width_k=2.55)) != base
    assert rule_fingerprint(FairScoreSettings()) == base


# ── Calls with a target and no stated date (owner's rule, 2026-12-23) ──────

from services.fair_score import (  # noqa: E402
    is_undated, no_date_check, no_date_line, no_date_row_line, no_date_summary,
)


def test_undated_marker():
    assert is_undated("category_default") and is_undated("CATEGORY_DEFAULT")
    assert not is_undated("explicit") and not is_undated(None)


def test_no_date_check_waits_a_year():
    c = no_date_check(300, 400, None, "2026-06-01", "2026-12-23", price_then=999)
    assert c.state == "less_than_a_year" and c.checked_on == date(2027, 6, 1)
    assert c.price_then is None and c.reached is None
    assert "Less than a year" in no_date_row_line(c)


def test_no_date_check_after_a_year():
    c = no_date_check(300, 400, None, "2024-03-10", "2026-01-01", price_then=350,
                      index_start=100, index_then=110)
    assert c.state == "checked" and c.checked_on == date(2025, 3, 10)
    assert c.share_of_way == pytest.approx(0.5) and c.reached is False and c.moved_away is False
    assert c.stock_return_pct == pytest.approx(16.667, abs=0.01) and c.index_return_pct == pytest.approx(10)
    assert no_date_row_line(c) == ("Gave no date. Price when said: 300.00. Our check a year later: 350.00, "
                                   "50% of the way to the target. Stock +17%, index +10% over the year.")


def test_no_date_moved_away_and_reached_both_sides():
    fell = no_date_check(300, 400, None, "2024-01-01", "2026-01-01", price_then=280)
    assert fell.moved_away is True and fell.share_of_way == 0 and fell.reached is False
    assert "moved away from the target" in no_date_row_line(fell)
    down_hit = no_date_check(100, 70, None, "2024-01-01", "2026-01-01", price_then=65)
    assert down_hit.reached is True and down_hit.moved_away is False and down_hit.share_of_way == 1
    down_away = no_date_check(100, 70, None, "2024-01-01", "2026-01-01", price_then=110)
    assert down_away.moved_away is True


def test_no_date_check_never_a_right_or_wrong():
    c = no_date_check(300, 400, None, "2024-01-01", "2026-01-01", price_then=410)
    line = no_date_row_line(c)
    assert "right" not in line.lower() and "wrong" not in line.lower()
    assert not hasattr(c, "on_table") and not hasattr(c, "won")


def test_no_date_leap_day_and_held():
    assert no_date_check(300, 400, None, "2024-02-29", "2025-03-01", price_then=350).checked_on == date(2025, 2, 28)
    assert no_date_check(300, None, None, "2024-01-01", "2026-01-01").held_reason == "no_target"
    assert no_date_check(300, 290, 310, "2024-01-01", "2026-01-01").held_reason == "start_inside_range"
    assert no_date_check(300, 9000, None, "2024-01-01", "2026-01-01").held_reason == "number_far_off_price"


def test_no_date_person_line():
    checks = [no_date_check(300, 400, None, "2024-01-01", "2026-01-01", price_then=p) for p in (410, 420, 280, 350)]
    checks.append(no_date_check(300, 400, None, "2026-06-01", "2026-12-23"))
    checks.append(no_date_check(300, None, None, "2024-01-01", "2026-01-01"))  # held: not counted
    sm = no_date_summary(checks)
    assert (sm.forecasts, sm.checked, sm.reached, sm.moved_away, sm.less_than_a_year) == (5, 4, 2, 1, 1)
    assert no_date_line(sm) == ("No date: 5 forecasts. After a year 2 reached the target, 1 got part of the way "
                                "and 1 moved away. 1 less than a year old.")
    # every checked call is in one of the three counts
    one = no_date_summary([no_date_check(41.2, 60, None, "2025-03-04", "2026-12-23", price_then=52.9)])
    assert no_date_line(one) == "No date: 1 forecast. After a year 0 reached the target, 1 got part of the way and 0 moved away."


def test_wrong_direction_number_call_line_says_it_once():
    sc = score_call("bullish", 100.0, 90.0, 120.0, None, 365)
    assert call_line(sc).startswith("Wrong direction · 0 of ")


def test_evaluator_holds_undated_calls_out_of_the_score():
    from jobs.historical_evaluator import _fair_for
    p = {"id": 1, "target_price": 400.0, "window_days": 21,
         "prediction_date": "2026-01-02", "evaluation_date": "2026-01-23"}
    undated, _ = _fair_for(p, "bullish", 300.0, 350.0, {}, {1: (None, None, "category_default")})
    dated, _ = _fair_for(p, "bullish", 300.0, 350.0, {}, {1: (None, None, "explicit")})
    assert undated.held_reason == "no_date" and undated.on_table == 0
    assert dated.scored and dated.on_table > 50
