"""Weekly quality sample: window, seeded draw, per-forecaster cap, excerpt."""
from datetime import date, datetime

import pytest

from services.quality_sample import excerpt, parse_end, pick_with_cap, seed_for, window_for


def test_window_is_the_seven_days_before_end():
    a, b = window_for(date(2026, 12, 27))
    assert a == datetime(2026, 12, 20) and b == datetime(2026, 12, 27)


def test_default_end_is_most_recent_sunday():
    assert parse_end(None, today=date(2026, 12, 27)) == date(2026, 12, 27)   # Sunday itself
    assert parse_end(None, today=date(2026, 12, 29)) == date(2026, 12, 27)   # Tuesday
    assert parse_end(None, today=date(2026, 12, 26)) == date(2026, 12, 20)   # Saturday


def test_end_rejects_bad_input():
    with pytest.raises(ValueError):
        parse_end("2026-12-27; drop table")


def _rows():
    # forecaster 1 has 50 calls, 20 others have 2 each
    rows = [{"id": i, "forecaster_id": 1} for i in range(1, 51)]
    rows += [{"id": 100 + i, "forecaster_id": 10 + i // 2} for i in range(40)]
    return rows


def test_draw_is_fixed_by_seed():
    s = seed_for(date(2026, 12, 27))
    first = [r["id"] for r in pick_with_cap(_rows(), 30, 3, s)]
    again = [r["id"] for r in pick_with_cap(list(reversed(_rows())), 30, 3, s)]
    other = [r["id"] for r in pick_with_cap(_rows(), 30, 3, seed_for(date(2027, 1, 3)))]
    assert first == again
    assert first != other


def test_cap_per_forecaster():
    picked = pick_with_cap(_rows(), 30, 3, "x")
    assert len(picked) == 30
    assert sum(1 for r in picked if r["forecaster_id"] == 1) <= 3


def test_small_frame_returns_what_there_is():
    assert len(pick_with_cap(_rows()[:5], 30, 3, "x")) == 3   # one forecaster, capped


def test_excerpt_found_and_not_found():
    t = "a" * 1000 + " NVDA goes to 200 by June " + "b" * 1000
    ctx, found = excerpt(t, "NVDA goes to 200 by June", chars=50)
    assert found and "NVDA goes to 200" in ctx and ctx.startswith("…") and ctx.endswith("…")
    ctx, found = excerpt(t, "something never said")
    assert ctx is None and found is False      # never falls back to the start
    assert excerpt(None, "q") == (None, False)
