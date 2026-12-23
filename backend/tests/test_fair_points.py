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


# ── No date, no points (owner, 2026-12-23 11:59 UTC) ──────────────────────

def test_youtube_or_x_call_with_no_time_gets_no_points_even_with_a_filled_in_window():
    for src in ("youtube", "x"):
        for tgt in (None, 130.0):   # bare and priced
            p = fp.forecast_points("bullish", 100, 140, tgt, None, 90,
                                   timeframe_source="category_default", source_type=src)
            assert p.held_reason == "no_date" and not p.scored and p.exactness is None


def test_dated_youtube_call_and_undated_wallst_call_keep_todays_scoring():
    base = fp.forecast_points("bullish", 175, 182, 180, None, 365)
    dated_yt = fp.forecast_points("bullish", 175, 182, 180, None, 365,
                                  timeframe_source="explicit", source_type="youtube")
    wallst = fp.forecast_points("bullish", 175, 182, 180, None, 365,
                                timeframe_source="category_default", source_type="article")
    assert dated_yt == base and wallst == base and base.exactness == pytest.approx(33.2, abs=0.1)


def test_undated_calls_change_neither_list_nor_the_price_count():
    dated = [fp.forecast_points("bullish", 100, 110, None, None, 90, timeframe_source="explicit",
                                source_type="youtube") for _ in range(3)]
    undated = [fp.forecast_points("bearish", 100, 120, 90, None, 90, timeframe_source="vague",
                                  source_type="x") for _ in range(5)]
    a, b = fp.person_points(dated), fp.person_points(dated + undated)
    assert a == b and b.forecasts == 3 and b.priced == 0 and b.direction == 50.0


def test_no_date_line_shows_a_fact_only_for_calls_without_a_price():
    up = fp.no_date_fact(100, "2025-01-02", "2026-12-23", price_then=117, index_start=50, index_then=54.5)
    assert up.state == "checked" and up.stock_return_pct == pytest.approx(17.0)
    assert up.reached is None and up.moved_away is None and up.share_of_way is None
    assert fp.no_date_fact_row_line("AAPL", up) == "Gave no date. A year later AAPL was up 17.0% (S&P 500 up 9.0%)."
    young = fp.no_date_fact(100, "2026-06-01", "2026-12-23")
    assert young.state == "less_than_a_year"
    assert fp.no_date_fact_row_line("AAPL", young) == "Gave no date. Our one-year look is on 2027-06-01."
    priced = [fp.no_date_check(100, 130, None, "2025-01-02", "2026-12-23", price_then=135),
              fp.no_date_check(100, 130, None, "2026-06-01", "2026-12-23")]
    assert fp.no_date_line_all(priced, [up, young]) == (
        "No date: 4 forecasts, not scored (2 with a price). After a year 1 reached the target, "
        "0 got part of the way and 0 moved away. 1 with a price less than a year old.")
    assert fp.no_date_line_all([], []) is None


def test_a_window_without_a_recorded_said_time_is_not_a_date():
    # X rows and older YouTube rows carry a window but no timeframe_source
    for src in ("youtube", "x"):
        for tf in (None, "", "something_new"):
            p = fp.forecast_points("bullish", 100, 140, 130, None, 30, timeframe_source=tf, source_type=src)
            assert p.held_reason == "date_not_recorded" and not p.scored
    # Wall St rows with no timeframe_source keep today's scoring
    assert fp.forecast_points("bullish", 100, 140, 130, None, 365, timeframe_source=None,
                              source_type="article").scored


def test_direction_is_read_on_the_last_day_of_the_stated_time():
    # His ruling 2026-12-23 12:14 UTC: "sometime this year Apple will be lower", Apple 100 on
    # 1 January, a day at 95 in June, 150 at year end = wrong. Only the end price counts; the
    # points never see the path, so a dip on the way cannot make it right.
    assert fp.forecast_points("bearish", 100, 150, None, None, 365, timeframe_source="explicit",
                              source_type="youtube").direction == 0.0
    assert fp.forecast_points("bearish", 100, 90, None, None, 365, timeframe_source="explicit",
                              source_type="youtube").direction == 1.0


def test_sometime_call_without_a_price_is_kept_with_us_off_both_lists():
    # His C12, 2026-12-23 12:16 UTC: "sometime this year Apple will be lower", no price, goes to
    # its own category until he releases it. Still checked once at the end of the year, kept
    # inside the category; not on the direction list, not in the price count.
    wrong = fp.forecast_points("bearish", 100, 150, None, None, 365, timeframe_source="explicit",
                               source_type="youtube", said_sometime=True)
    right = fp.forecast_points("bearish", 100, 90, None, None, 365, timeframe_source="explicit",
                               source_type="youtube", said_sometime=True)
    assert (wrong.held_reason, wrong.sometime_right, wrong.scored) == ("sometime", False, False)
    assert (right.held_reason, right.sometime_right, right.scored) == ("sometime", True, False)
    dated = fp.forecast_points("bearish", 100, 90, None, None, 365, timeframe_source="explicit",
                               source_type="youtube")
    pp_with = fp.person_points([dated, right, wrong])
    pp_without = fp.person_points([dated])
    assert pp_with == pp_without
    # A "sometime" call WITH a price is not in the category: scored as usual.
    priced = fp.forecast_points("bearish", 100, 90, 90, 90, 365, timeframe_source="explicit",
                                source_type="youtube", said_sometime=True)
    assert priced.scored and priced.exactness is not None


def test_comparison_scenarios_and_probably_calls_are_kept_with_us_off_both_lists():
    # His C14/C15 and the "probably" words (definition page v1.11, 2026-12-23 12:28-12:31 UTC).
    dated = fp.forecast_points("bullish", 100, 120, 120, 120, 365, timeframe_source="explicit",
                               source_type="youtube")
    for kind in ("comparison", "scenarios", "probably", "floor", "ceiling"):
        held = fp.forecast_points("bullish", 100, 120, 120, 120, 365, timeframe_source="explicit",
                                  source_type="youtube", kept_with_us=kind)
        assert (held.held_reason, held.scored) == (kind, False)
        assert fp.person_points([dated, held]) == fp.person_points([dated])
    try:
        fp.forecast_points("bullish", 100, 120, kept_with_us="maybe")
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown kind must not be scored silently")


def test_going_to_zero_is_a_call_down_never_a_target_of_zero():
    # His words rule: "going to zero" = direction down only. A stored target of 0 is dropped.
    z = fp.forecast_points("bearish", 100, 60, 0, 0, 365, timeframe_source="explicit",
                           source_type="youtube")
    bare = fp.forecast_points("bearish", 100, 60, None, None, 365, timeframe_source="explicit",
                              source_type="youtube")
    assert z == bare and z.exactness is None and z.direction == 1.0


def test_bearish_on_the_stock_with_a_time_is_on_the_direction_list_without_one_it_is_not():
    # His C16: "I'm bearish on the stock" + a time = direction points; no time = none.
    timed = fp.forecast_points("bearish", 100, 90, None, None, 180, timeframe_source="explicit",
                               source_type="youtube")
    untimed = fp.forecast_points("bearish", 100, 90, None, None, 180, timeframe_source="none",
                                 source_type="youtube")
    assert timed.scored and timed.direction == 1.0 and timed.exactness is None
    assert not untimed.scored and untimed.held_reason == "no_date"


def test_a_very_wide_range_counts_on_the_direction_only():
    # His C21, 2026-12-23 12:57 UTC: "100 to 500 within a year" = direction points only, not in
    # the priced share. Exactly 2x is an ordinary range, still scored by its middle.
    wide = fp.forecast_points("bullish", 80, 150, 100, 500, 365, timeframe_source="explicit",
                              source_type="youtube")
    bare = fp.forecast_points("bullish", 80, 150, None, None, 365, timeframe_source="explicit",
                              source_type="youtube")
    assert wide == bare and wide.scored and wide.exactness is None and wide.direction == 1.0
    edge = fp.forecast_points("bullish", 80, 150, 100, 200, 365, timeframe_source="explicit",
                              source_type="youtube")
    assert edge.scored and edge.exactness is not None
