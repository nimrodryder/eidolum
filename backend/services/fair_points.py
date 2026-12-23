"""Two-list points form of the fair score (Nimrod 2026-12-23). DRAFT, OFF.

Every forecast is worth up to 100: 50 for the direction and up to 50 for how
exact the price was. A person gets two numbers:

* Direction (0-50) = 50 x the share of all his forecasts whose direction came
  true (the direction he said; the market comparison is a separate line).
  Everyone is on the direction list.
* Full score (0-100) = direction + the mean exactness over his forecasts WITH
  a price, for people with at least ``MIN_PRICED`` priced forecasts. A correct
  bare direction never lowers it; it only counts in the direction part.

Exactness of one priced forecast, 0-50 (0 when the direction is wrong):
    50 x share_of_way x w(r) / w(2)
r = target distance in typical moves (hype law: capped at 5 typical moves),
w(r) = 1 / E0(r), E0 = what a forecaster with no skill expects of
[direction right] x share at that size, fitted on half of the Wall St
analysts (2026-12-23, test-50-50/PREREG_RECAL.md) and frozen below. So target
size alone does not move the score (no free ticket), an easy target that came
true earns less than a bold one that came true (175->180: 33 of 50;
175->260: 50), and targets bolder than 2 typical moves earn nothing extra.

No date, no points (Nimrod 2026-12-23 11:59 UTC, "כן"): on YouTube and X a
forecast whose speaker gave no time ("Apple will rise") is on neither list,
with or without a price. It sits on the person's separate "no date" line,
which shows our one-year check as a fact only ("a year later Apple was up
17%"), never right or wrong. Wall St is a separate open question and keeps
today's handling (scored on its stored window).

Only a stored field that records what the speaker said counts as a date:
timeframe_source = 'explicit'. The window itself may have been filled in by
the reader, and timeframe_source is NULL on every X row and on YouTube rows
read before the classifier wrote it, so a NULL is "not known", not "dated".
On YouTube and X such a call is held 'date_not_recorded' (on neither list)
until a re-read records whether a time was said.

"Sometime" calls (Nimrod 2026-12-23 12:16 UTC, C12 on the definition page
v1.8): a direction said for "sometime" inside a period with no price
("sometime this year Apple will be lower") goes to its own category, kept
with us only, on neither list and not published, until he releases it. It is
still checked once, on the last day of the period, and that result is kept
inside the category (``sometime_right``). Whether a row is such a call is
decided where the call is stored; the caller passes ``said_sometime``.
A call with a price ("sometime this year Apple will reach 90") is not in the
category and is scored as usual.

Pure functions. Uses services.fair_score.score_call for the share of the way,
the minimum move, the hold rule and every reason to hold a call aside.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass
from typing import Iterable

from services.fair_score import (
    DEFAULT_SETTINGS, NO_DATE_CHECK_MONTHS, NoDateCheck, _as_date, _num, add_months,
    is_undated, no_date_check, no_date_summary, score_call, typ_pct,
)

POINTS_VERSION = "P-1"
MIN_PRICED = 20
DIRECTION_POINTS = 50.0
EXACT_POINTS = 50.0
FLAT_ABOVE = 2.0   # typical moves; bolder targets earn no more per share

# Frozen calibration (fit half, 2,830 analysts, 102,238 forecast slots). Changing
# these numbers changes the rule: tests/test_fair_points.py pins their hash.
R_GRID = (0.02000, 0.02162, 0.02338, 0.02528, 0.02733, 0.02955, 0.03195, 0.03454, 0.03734, 0.04038, 0.04365, 0.04720, 0.05103, 0.05517, 0.05965, 0.06449, 0.06973, 0.07539, 0.08151, 0.08812, 0.09528, 0.10301, 0.11138, 0.12042, 0.13019, 0.14076, 0.15219, 0.16454, 0.17790, 0.19234, 0.20796, 0.22484, 0.24309, 0.26283, 0.28417, 0.30723, 0.33218, 0.35914, 0.38830, 0.41982, 0.45390, 0.49075, 0.53059, 0.57366, 0.62023, 0.67058, 0.72502, 0.78388, 0.84752, 0.91632, 0.99071, 1.07113, 1.15809, 1.25210, 1.35375, 1.46365, 1.58247, 1.71093, 1.84983, 2.00000)
E0_GRID = (0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44839, 0.44837, 0.44822, 0.44790, 0.44735, 0.44649, 0.44532, 0.44381, 0.44197, 0.43979, 0.43726, 0.43438, 0.43114, 0.42752, 0.42352, 0.41911, 0.41430, 0.40905, 0.40332, 0.39715, 0.39051, 0.38339, 0.37579, 0.36766, 0.35902, 0.34991, 0.34031, 0.33026, 0.31978, 0.30892, 0.29770)


def _w(r: float) -> float:
    r = min(max(r, R_GRID[0]), FLAT_ABOVE)
    lr = math.log(r)
    lg = [math.log(x) for x in R_GRID]
    for i in range(1, len(lg)):
        if lr <= lg[i]:
            t = (lr - lg[i - 1]) / (lg[i] - lg[i - 1])
            e0 = E0_GRID[i - 1] + t * (E0_GRID[i] - E0_GRID[i - 1])
            return 1.0 / e0
    return 1.0 / E0_GRID[-1]


_W_TOP = _w(FLAT_ABOVE)


@dataclass
class ForecastPoints:
    direction: float = 0.0          # 0..1 credit (holds: the hold rule's fraction)
    exactness: float | None = None  # 0..50 when the forecast named a price, else None
    held_reason: str | None = None
    # Only for held_reason 'sometime': the end-of-period check, kept with us.
    sometime_right: bool | None = None

    @property
    def scored(self) -> bool:
        return self.held_reason is None

    def to_dict(self) -> dict:
        return asdict(self)


# source_type of Wall St rows (analyst feeds). Undated rows from these keep
# today's handling until the owner decides the Wall St question.
WALLST_SOURCE_TYPES = frozenset({"article"})


SAID_A_TIME = "explicit"
# held_reason of a no-price "sometime within the period" call (C12).
SOMETIME = "sometime"
# Kinds of call the owner keeps with us only, on neither list and unpublished
# (definition page v1.11): C15 "will beat the market", C14 several scenarios
# with different numbers, and the "probably" group (a stated chance above 50%,
# "my guess", "should" on the price), a floor ("won't fall below 57,000",
# 11:53 UTC) and a ceiling ("won't go back to its high this year", C22 13:04
# UTC). Decided where the call is stored.
KEPT_WITH_US = frozenset({"comparison", "scenarios", "probably", "floor", "ceiling"})


def date_hold_reason(timeframe_source, source_type) -> str | None:
    """Why a non-Wall-St call is on neither list, or None when it may be scored.
    'no_date': the speaker gave no time (it goes on the "no date" line).
    'date_not_recorded': nothing stored says whether a time was given."""
    st = str(source_type or "").strip().lower()
    if st in WALLST_SOURCE_TYPES:
        return None
    tf = str(timeframe_source or "").strip().lower()
    if tf == SAID_A_TIME:
        return None
    if is_undated(tf):
        return "no_date"
    return "date_not_recorded"


def off_lists_no_date(timeframe_source, source_type) -> bool:
    return date_hold_reason(timeframe_source, source_type) is not None


def forecast_points(direction, start, end, target_low=None, target_high=None, days=None,
                    source_flags: Iterable[str] = (), timeframe_source=None,
                    source_type=None, said_sometime: bool = False,
                    kept_with_us: str | None = None) -> ForecastPoints:
    """timeframe_source / source_type: the stored row's fields. A YouTube or X
    call is scored only when timeframe_source says the speaker gave a time;
    otherwise it is held ('no_date' or 'date_not_recorded'), even when the row
    carries a window the reader filled in. Anything that scores stored rows
    must pass source_type; leaving it out is only for the bare math (tests,
    made-up forecasters).
    kept_with_us: one of KEPT_WITH_US -> held under that name, on neither list.
    A target of 0 or below is never a target ("going to zero" is a call down,
    direction only)."""
    kind = str(kept_with_us or "").strip().lower()
    if kind:
        if kind not in KEPT_WITH_US:
            raise ValueError(f"unknown kept_with_us kind: {kept_with_us!r}")
        return ForecastPoints(held_reason=kind)
    target_low = None if _num(target_low) is not None and _num(target_low) <= 0 else target_low
    target_high = None if _num(target_high) is not None and _num(target_high) <= 0 else target_high
    # Very wide range (C21, Nimrod 2026-12-23 12:57 UTC): points on the direction
    # only, left out of the priced share. "Wide" = high above range_max_ratio x
    # low (2x, the recommended line; exactly 2x is still scored by its middle).
    lo, hi = _num(target_low), _num(target_high)
    if lo is not None and hi is not None and min(lo, hi) > 0 and \
            max(lo, hi) > DEFAULT_SETTINGS.range_max_ratio * min(lo, hi):
        target_low = target_high = None
    why = date_hold_reason(timeframe_source, source_type) if source_type is not None else None
    if why:
        return ForecastPoints(held_reason=why)
    sc = score_call(direction, start, end, target_low, target_high, days, source_flags)
    if not sc.scored:
        return ForecastPoints(held_reason=sc.held_reason)
    if said_sometime and target_low is None and target_high is None:
        return ForecastPoints(held_reason=SOMETIME,
                              sometime_right=bool(sc.direction_right))
    if sc.kind == "hold":
        return ForecastPoints(direction=sc.won / DEFAULT_SETTINGS.direction_points)
    right = 1.0 if sc.direction_right else 0.0
    if sc.kind != "number":
        return ForecastPoints(direction=right)
    if not sc.direction_right:
        return ForecastPoints(direction=0.0, exactness=0.0)
    d = (direction or "").strip().lower()
    typ = typ_pct(float(days), d)
    dist = (sc.number_used - float(start)) / float(start) * 100.0
    dist = dist if d == "bullish" else -dist
    dcap = min(dist, DEFAULT_SETTINGS.hype_multiple * typ)
    share = sc.share_of_way or 0.0
    ex = EXACT_POINTS * share * _w(dcap / typ) / _W_TOP
    return ForecastPoints(direction=right, exactness=min(ex, EXACT_POINTS))


@dataclass
class PersonPoints:
    forecasts: int = 0
    priced: int = 0
    direction: float | None = None   # 0..50
    exactness: float | None = None   # 0..50, mean over priced forecasts
    full: float | None = None        # 0..100, only with MIN_PRICED+ priced forecasts

    @property
    def on_full_list(self) -> bool:
        return self.full is not None


def person_points(points: Iterable[ForecastPoints], min_priced: int = MIN_PRICED) -> PersonPoints:
    ps = [p for p in points if p.scored]
    if not ps:
        return PersonPoints()
    priced = [p.exactness for p in ps if p.exactness is not None]
    dirp = DIRECTION_POINTS * sum(p.direction for p in ps) / len(ps)
    ex = sum(priced) / len(priced) if priced else None
    full = dirp + ex if (ex is not None and len(priced) >= min_priced) else None
    return PersonPoints(forecasts=len(ps), priced=len(priced), direction=dirp, exactness=ex, full=full)


def always_up_direction(calls: Iterable[tuple]) -> float | None:
    """The guesser line: 'always up, no price' on the person's own forecasts.
    calls: (start, end, days) per direction forecast."""
    pts = [forecast_points("bullish", s, e, None, None, d) for s, e, d in calls]
    pts = [p for p in pts if p.scored]
    if not pts:
        return None
    return DIRECTION_POINTS * sum(p.direction for p in pts) / len(pts)


def person_line(pp: PersonPoints, guesser: float | None = None) -> str | None:
    if pp.direction is None:
        return None
    parts = [f"Direction {round(pp.direction)} of 50"]
    if pp.on_full_list:
        parts.append(f"exactness {round(pp.exactness)} of 50 = {round(pp.full)} of 100")
    elif pp.priced:
        parts.append(f"too few forecasts with a price to judge exactness ({pp.priced} of {MIN_PRICED})")
    parts.append(f"a price in {pp.priced} of {pp.forecasts}")
    if guesser is not None:
        parts.append(f"always saying up would have scored {round(guesser)} of 50")
    return " · ".join(parts)


# ── The "no date" line ────────────────────────────────────────────────────
# Calls with a price use fair_score.no_date_check (share of the way after a
# year). Calls without a price get the move only: a fact, no right / wrong.

def no_date_fact(start, said_on, today, price_then=None, index_start=None,
                 index_then=None) -> NoDateCheck:
    """One-year check for a call with no time and no price."""
    d0, now = _as_date(said_on), _as_date(today)
    st = _num(start)
    if d0 is None or st is None or st <= 0:
        return NoDateCheck(state="held", held_reason="no_prices")
    out = NoDateCheck(checked_on=add_months(d0, NO_DATE_CHECK_MONTHS), price_said=st)
    if now is None or now < out.checked_on:
        return out
    pt = _num(price_then)
    if pt is None or pt <= 0:
        out.state, out.held_reason = "held", "no_prices"
        return out
    out.state, out.price_then = "checked", pt
    out.stock_return_pct = (pt - st) / st * 100.0
    i0, i1 = _num(index_start), _num(index_then)
    if i0 and i1 and i0 > 0:
        out.index_return_pct = (i1 - i0) / i0 * 100.0
    return out


def no_date_fact_row_line(ticker: str, c: NoDateCheck) -> str:
    """'Gave no date. A year later AAPL was up 17.0% (S&P 500 up 9.0%).'"""
    if c.state == "held":
        return "Gave no date. Not checked: no prices."
    if c.state != "checked":
        return f"Gave no date. Our one-year look is on {c.checked_on.isoformat()}."
    def _mv(x):
        return f"{'up' if x >= 0 else 'down'} {abs(x):.1f}%"
    line = f"Gave no date. A year later {ticker} was {_mv(c.stock_return_pct)}"
    if c.index_return_pct is not None:
        line += f" (S&P 500 {_mv(c.index_return_pct)})"
    return line + "."


def no_date_line_all(priced: Iterable[NoDateCheck], bare: Iterable[NoDateCheck]) -> str | None:
    """The person's "no date" line: every undated forecast, apart from both lists.
    'No date: 12 forecasts, not scored (5 with a price). After a year 2 reached
    the target, 1 got part of the way and 1 moved away. 1 less than a year old.'"""
    sm = no_date_summary(priced)
    bare_n = sum(1 for c in bare if c.state != "held")
    total = sm.forecasts + bare_n
    if total == 0:
        return None
    line = f"No date: {total} forecast{'s' if total != 1 else ''}, not scored ({sm.forecasts} with a price)."
    if sm.checked:
        part = sm.checked - sm.reached - sm.moved_away
        line += (f" After a year {sm.reached} reached the target, {part} got part of the way"
                 f" and {sm.moved_away} moved away.")
    if sm.less_than_a_year:
        line += f" {sm.less_than_a_year} with a price less than a year old."
    return line


def points_fingerprint() -> str:
    blob = json.dumps({"v": POINTS_VERSION, "min": MIN_PRICED, "flat": FLAT_ABOVE,
                       "r": R_GRID, "e0": E0_GRID}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]
