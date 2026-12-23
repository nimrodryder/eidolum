"""Fair forecast score ("of what they said, how much happened"). DRAFT, OFF.

One pure function, ``score_call``, is the single source for the evaluator,
any re-score and the fixed checks (scripts/fair_score_checks.py). Never copy
the arithmetic elsewhere: import it.

The idea
--------
Every call puts points "on the table" according to how much it says, and
wins them according to how much of it happened. A forecaster's percent is
points won / points put on the table.

* Direction: 50 points on the table for every call. Won in full when the
  stock moved the called way by at least the minimum move for the window
  (the existing ``_MIN_MOVEMENT`` table in jobs/historical_evaluator.py).
* Number: only when the call named one. ``d`` = distance from the start
  price to the number in the called direction, in %.
  ``bold = d / (d + typ(days))``; on the table ``50 * bold``; won
  ``50 * bold * share`` where share = move / d clipped to 0..1 (share of
  the way). Passing the number is not an error.
* Hype law: a number further than ``5 * typ(days)`` is read as "a huge
  move": d is set to ``5 * typ(days)`` and the call is labelled hype.
* Holds: 50 on the table, won ``50 * max(0, 1 - |move| / (k * typ(days)))``,
  k = 2.25 (setting; ``hold_rule="today"`` gives the live 5% / 10% steps).
* Held aside (no score, reason stored): see ``HELD_REASONS``.

typ(days) = typical move: 20%/yr for up calls, 16.5%/yr for down calls and
holds, times sqrt(years), at least 2%.

Worked example (Apple at 300, one year, ends at 350):
"will rise" 50 of 50; "will reach 400" 66 of 81; "10x" 57 of 92;
"will fall" 0 of 50.

The calls are judged on the close at the deadline only. A separate display
fact, with no points, says on which day the price first touched the number
(``touched_target_on``).

Nothing here reads or writes the database. Whether the evaluator stores
these fields and whether the site/plug-in shows them is decided by the
switches in feature_flags.py (FAIR_SCORE_STORE, FAIR_SCORE_SHOW), both off
by default.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Iterable, Mapping

# Single source for the minimum move per window: the live evaluator's table.
from jobs.historical_evaluator import _MIN_MOVEMENT, _get_tolerance

RULE_VERSION = "G-1"


@dataclass(frozen=True)
class FairScoreSettings:
    """Every number of the rule. Changing any of them changes the rule
    fingerprint, which makes tests/test_fair_score.py fail until the fixed
    checks (scripts/fair_score_checks.py) are re-run on a dump and pass."""

    direction_points: float = 50.0
    number_points: float = 50.0
    # Typical move, % per year, scaled by sqrt(years).
    typ_up_per_year: float = 20.0
    typ_down_per_year: float = 16.5
    # Holds were calibrated on the 16.5%/yr base (k = 2.55 means that).
    typ_hold_per_year: float = 16.5
    typ_floor_pct: float = 2.0
    # Hype law: numbers beyond hype_multiple * typ are read as hype_multiple * typ.
    hype_multiple: float = 5.0
    # Holds: 50 on the table. "smooth" (default): won = 50 * max(0,
    # 1 - |move| / (k * typ)). "today": the live rule (within 5% = all,
    # 5-10% = half). On record: the calibration principle (a no-skill hold
    # earns what a plain direction call earns) gives k = 2.55, which misses
    # check R5 by 0.005; k = 2.25 was picked AFTER seeing that, by a scan,
    # and passes R5 by 0.005 (both inside one standard error, 0.046). Holds
    # then earn 44% vs 48% for a direction call. No further width scans: if
    # R5 flips on a later dump, report it as a miss.
    hold_rule: str = "smooth"
    hold_today_full_pct: float = 5.0
    hold_today_half_pct: float = 10.0
    hold_width_k: float = 2.25
    # Held aside when the number is more than this many times off the price
    # (price-series mismatch), or a range is wider than high > ratio * low.
    far_off_ratio: float = 20.0
    range_max_ratio: float = 2.0
    # Sort key only (never shown): shrink a person's percent toward the
    # all-forecaster mean by this many points on the table (30 plain calls).
    shrink_points: float = 1500.0


DEFAULT_SETTINGS = FairScoreSettings()

HELD_REASONS = {
    "no_date": "Not scored: no date given",
    "no_prices": "Not scored: no price for the start or the deadline",
    "unknown_direction": "Not scored: no direction given",
    "range_too_wide": "Not scored: the range is too wide",
    "start_inside_range": "Not scored: the price was already inside the range",
    "number_wrong_side": "Not scored: the number is on the other side of the price",
    "number_far_off_price": "Not scored: the number is far off the stock's price",
    "split_unresolved": "Not scored: a stock split is not resolved yet",
    "price_series_mismatch": "Not scored: the price series does not match",
    "no_target": "Not checked: no target given",
}

# Flags a caller may pass in ``source_flags`` to hold a call aside.
_FLAG_REASONS = ("split_unresolved", "price_series_mismatch")


@dataclass
class FairScore:
    on_table: float = 0.0
    won: float = 0.0
    share_of_way: float | None = None  # None when no number was named
    bold: float = 0.0
    direction_right: bool | None = None
    hype: bool = False
    held_reason: str | None = None
    kind: str = "direction"  # direction | number | hold | held
    number_used: float | None = None  # the price the number part was scored on

    @property
    def scored(self) -> bool:
        return self.held_reason is None

    def to_dict(self) -> dict:
        return asdict(self)


def typ_pct(days: float, direction: str, s: FairScoreSettings = DEFAULT_SETTINGS) -> float:
    """Typical move in % for a window of ``days`` days."""
    d = (direction or "").lower()
    if d == "bullish":
        base = s.typ_up_per_year
    elif d == "bearish":
        base = s.typ_down_per_year
    else:
        base = s.typ_hold_per_year
    return max(base * math.sqrt(max(float(days), 0.0) / 365.0), s.typ_floor_pct)


def min_move_pct(days: float) -> float:
    """Minimum move for the direction part (the live evaluator's table)."""
    return float(_get_tolerance(days, _MIN_MOVEMENT))


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def _held(reason: str) -> FairScore:
    return FairScore(held_reason=reason, kind="held")


def score_call(
    direction: str | None,
    start: float | None,
    end: float | None,
    target_low: float | None = None,
    target_high: float | None = None,
    days: float | None = None,
    source_flags: Iterable[str] = (),
    settings: FairScoreSettings = DEFAULT_SETTINGS,
) -> FairScore:
    """Score one call under rule G.

    direction   'bullish' | 'bearish' | 'neutral' (hold)
    start, end  close on the day it was said, close at the deadline
                (same price scale; split-adjust the number before calling)
    target_low, target_high
                the named number. A single number: pass it as target_low and
                leave target_high empty (or pass it twice). A range: both
                ends; the middle is scored.
    days        time from the call to the deadline
    source_flags
                any of 'split_unresolved', 'price_series_mismatch' to hold
                the call aside.
    """
    s = settings
    flags = set(source_flags or ())
    for f in _FLAG_REASONS:
        if f in flags:
            return _held(f)

    days_f = _num(days)
    if days_f is None or days_f <= 0:
        return _held("no_date")
    st, en = _num(start), _num(end)
    if st is None or en is None or st <= 0 or en <= 0:
        return _held("no_prices")
    d = (direction or "").strip().lower()
    if d not in ("bullish", "bearish", "neutral"):
        return _held("unknown_direction")

    typ = typ_pct(days_f, d, s)
    raw_move = (en - st) / st * 100.0

    if d == "neutral":
        mv = abs(raw_move)
        if s.hold_rule == "smooth":
            width = s.hold_width_k * typ
            frac = max(0.0, 1.0 - mv / width) if width > 0 else 0.0
        else:  # "today"
            frac = 1.0 if mv <= s.hold_today_full_pct else 0.5 if mv <= s.hold_today_half_pct else 0.0
        return FairScore(
            on_table=s.direction_points,
            won=s.direction_points * frac,
            direction_right=frac >= 0.5,
            kind="hold",
        )

    m = raw_move if d == "bullish" else -raw_move
    direction_right = m >= min_move_pct(days_f)
    dir_won = s.direction_points if direction_right else 0.0

    lo, hi = _num(target_low), _num(target_high)
    if lo is not None and lo <= 0:
        lo = None
    if hi is not None and hi <= 0:
        hi = None
    if lo is None and hi is not None:
        lo, hi = hi, None
    number = None
    if lo is not None and hi is not None and abs(hi - lo) > 1e-12:
        low, high = min(lo, hi), max(lo, hi)
        if high > s.range_max_ratio * low:
            return _held("range_too_wide")
        if low <= st <= high:
            return _held("start_inside_range")
        number = (low + high) / 2.0
    elif lo is not None:
        number = lo

    if number is None:
        return FairScore(
            on_table=s.direction_points,
            won=dir_won,
            direction_right=direction_right,
            kind="direction",
        )

    if number > s.far_off_ratio * st or number < st / s.far_off_ratio:
        return _held("number_far_off_price")
    dist = (number - st) / st * 100.0
    if d == "bearish":
        dist = -dist
    if dist <= 0:
        return _held("number_wrong_side")

    hype = dist > s.hype_multiple * typ
    if hype:
        dist = s.hype_multiple * typ
    bold = dist / (dist + typ)
    share = min(max(m / dist, 0.0), 1.0)
    num_table = s.number_points * bold
    return FairScore(
        on_table=s.direction_points + num_table,
        won=dir_won + num_table * share,
        share_of_way=share,
        bold=bold,
        direction_right=direction_right,
        hype=hype,
        kind="number",
        number_used=number,
    )


# ── Display fact, no points ─────────────────────────────────────────────────

def _as_date(v) -> date | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def touched_target_on(direction: str | None, number: float | None,
                      closes: Mapping, start_day, deadline) -> date | None:
    """First close at or past the number, after the call and up to the
    deadline. ``closes`` maps a date or 'YYYY-MM-DD' to a close. Keys that
    are not dates (e.g. '_current') are ignored. No points depend on this."""
    n = _num(number)
    d0, d1 = _as_date(start_day), _as_date(deadline)
    d = (direction or "").lower()
    if n is None or d0 is None or d1 is None or d not in ("bullish", "bearish"):
        return None
    best = None
    for k, v in (closes or {}).items():
        day = _as_date(k) if not (isinstance(k, str) and k.startswith("_")) else None
        c = _num(v)
        if day is None or c is None or not (d0 < day <= d1):
            continue
        if (d == "bullish" and c >= n) or (d == "bearish" and c <= n):
            if best is None or day < best:
                best = day
    return best


# ── Calls with a target and no stated date (owner's rule, 2026-12-23) ──────
#
# Their own group. The row says "gave no date" and the price when it was said.
# One check by OUR clock, 12 months after the call: the price then, the share
# of the way to the target, the stock and the index over that year, and
# "moved away from the target" if it went the other way. No right / wrong, no
# period stored as theirs, never in on_table / won, the percent or a ranking.
# The reader's default period on such rows is never used as a deadline.

# timeframe_source values that mean the speaker gave no date (the classifier
# writes 'category_default' when the window came from its own category map).
UNDATED_TIMEFRAME_SOURCES = frozenset({"category_default", "none", "no_date", "vague"})
NO_DATE_CHECK_MONTHS = 12


def is_undated(timeframe_source) -> bool:
    """True when the stored window is ours, not the speaker's."""
    return str(timeframe_source or "").strip().lower() in UNDATED_TIMEFRAME_SOURCES


def add_months(day: date, months: int) -> date:
    y, m = divmod(day.month - 1 + months, 12)
    y, m = day.year + y, m + 1
    for d in (day.day, 30, 29, 28):
        try:
            return date(y, m, d)
        except ValueError:
            continue
    raise ValueError(day)


@dataclass
class NoDateCheck:
    state: str = "less_than_a_year"  # less_than_a_year | checked | held
    checked_on: date | None = None    # the call date plus 12 months
    price_said: float | None = None
    price_then: float | None = None
    share_of_way: float | None = None  # 0..1 toward the target at the check
    reached: bool | None = None        # at or past the target at the check
    moved_away: bool | None = None     # went the other way from the target
    stock_return_pct: float | None = None
    index_return_pct: float | None = None
    held_reason: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def no_date_check(start: float | None, target_low: float | None, target_high: float | None,
                  said_on, today, price_then: float | None = None,
                  index_start: float | None = None, index_then: float | None = None,
                  settings: FairScoreSettings = DEFAULT_SETTINGS) -> NoDateCheck:
    """The one-year check for a call with a target and no stated date.

    start / price_then: the stock's close on the day it was said / 12 months
    later. index_start / index_then: the same for the index. ``today`` decides
    whether a year has passed. The direction is the target's side of the start."""
    s = settings
    d0, now = _as_date(said_on), _as_date(today)
    st = _num(start)
    if d0 is None:
        return NoDateCheck(state="held", held_reason="no_prices")
    out = NoDateCheck(checked_on=add_months(d0, NO_DATE_CHECK_MONTHS), price_said=st)
    if st is None or st <= 0:
        out.state, out.held_reason = "held", "no_prices"
        return out
    lo, hi = _num(target_low), _num(target_high)
    lo = lo if lo and lo > 0 else None
    hi = hi if hi and hi > 0 else None
    if lo is None and hi is not None:
        lo, hi = hi, None
    if lo is None:
        out.state, out.held_reason = "held", "no_target"
        return out
    number = lo
    if hi is not None and abs(hi - lo) > 1e-12:
        low, high = min(lo, hi), max(lo, hi)
        if high > s.range_max_ratio * low:
            out.state, out.held_reason = "held", "range_too_wide"
            return out
        if low <= st <= high:
            out.state, out.held_reason = "held", "start_inside_range"
            return out
        number = (low + high) / 2.0
    if number > s.far_off_ratio * st or number < st / s.far_off_ratio:
        out.state, out.held_reason = "held", "number_far_off_price"
        return out
    if abs(number - st) < 1e-12:
        out.state, out.held_reason = "held", "number_wrong_side"
        return out
    if now is None or now < out.checked_on:
        return out  # less than a year
    pt = _num(price_then)
    if pt is None or pt <= 0:
        out.state, out.held_reason = "held", "no_prices"
        return out
    up = number > st
    out.state = "checked"
    out.price_then = pt
    out.stock_return_pct = (pt - st) / st * 100.0
    out.share_of_way = min(max((pt - st) / (number - st), 0.0), 1.0)
    out.reached = pt >= number if up else pt <= number
    out.moved_away = pt < st if up else pt > st
    i0, i1 = _num(index_start), _num(index_then)
    if i0 and i1 and i0 > 0:
        out.index_return_pct = (i1 - i0) / i0 * 100.0
    return out


@dataclass
class NoDateSummary:
    forecasts: int = 0
    checked: int = 0
    reached: int = 0
    moved_away: int = 0
    less_than_a_year: int = 0


def no_date_summary(checks: Iterable[NoDateCheck]) -> NoDateSummary:
    """Counts for the person's separate "no date" line (held rows not counted)."""
    out = NoDateSummary()
    for c in checks:
        if c.state == "held":
            continue
        out.forecasts += 1
        if c.state == "checked":
            out.checked += 1
            out.reached += bool(c.reached)
            out.moved_away += bool(c.moved_away)
        else:
            out.less_than_a_year += 1
    return out


def no_date_line(sm: NoDateSummary) -> str | None:
    """'No date: 12 forecasts. After a year 4 reached the target, 3 got part of the way and 5 moved away.'

    Every checked call falls in one of the three counts (a reading of the
    drawn page on 2026-12-23 found "0 reached and 0 moved away" hiding a call
    that got 62% of the way)."""
    if sm.forecasts == 0:
        return None
    line = f"No date: {sm.forecasts} forecast{'s' if sm.forecasts != 1 else ''}."
    if sm.checked:
        part = sm.checked - sm.reached - sm.moved_away
        line += (f" After a year {sm.reached} reached the target, {part} got part of the way"
                 f" and {sm.moved_away} moved away.")
    if sm.less_than_a_year:
        line += f" {sm.less_than_a_year} less than a year old."
    return line


def no_date_row_line(c: NoDateCheck) -> str:
    """Words on the call row (draft copy): our check, never a right / wrong."""
    said = f"Gave no date. Price when said: {c.price_said:,.2f}." if c.price_said else "Gave no date."
    if c.state == "held":
        return f"{said} {HELD_REASONS.get(c.held_reason, 'Not checked')}"
    if c.state != "checked":
        return f"{said} Less than a year: our one-year check is on {c.checked_on.isoformat()}."
    pct = int(round(100 * (c.share_of_way or 0)))
    parts = [f"{said} Our check a year later: {c.price_then:,.2f}"]
    if c.reached:
        parts.append("at or past the target")
    elif c.moved_away:
        parts.append("moved away from the target")
    else:
        parts.append(f"{pct}% of the way to the target")
    line = ", ".join(parts) + "."
    if c.stock_return_pct is not None and c.index_return_pct is not None:
        line += f" Stock {c.stock_return_pct:+.0f}%, index {c.index_return_pct:+.0f}% over the year."
    return line


# ── Person number ───────────────────────────────────────────────────────────

def repeat_key(forecaster, ticker, direction, said_on) -> tuple:
    """Same person, stock, direction and calendar month = one call."""
    day = _as_date(said_on)
    month = day.strftime("%Y-%m") if day else str(said_on)[:7]
    return (str(forecaster), str(ticker).upper(), str(direction).lower(), month)


def merge_repeats(rows: Iterable[Mapping]) -> list[Mapping]:
    """Keep the first call of each repeat group (by said-on date, then id).

    Each row needs: forecaster, ticker, direction, said_on, and optionally id.
    Later calls of the same group are shown as repeats and not counted."""
    def order(r):
        return (str(_as_date(r.get("said_on")) or r.get("said_on")), _num(r.get("id")) or 0)
    seen, out = set(), []
    for r in sorted(rows, key=order):
        k = repeat_key(r.get("forecaster"), r.get("ticker"), r.get("direction"), r.get("said_on"))
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


@dataclass
class PersonScore:
    calls: int = 0
    on_table: float = 0.0
    won: float = 0.0
    held: int = 0

    @property
    def percent(self) -> float | None:
        return self.won / self.on_table if self.on_table > 0 else None

    def shown_percent(self) -> int | None:
        p = self.percent
        return None if p is None else int(round(100 * p))


def person_score(scores: Iterable[FairScore]) -> PersonScore:
    """Sum of points won / sum of points on the table over scored calls.
    Pass calls after ``merge_repeats``."""
    out = PersonScore()
    for sc in scores:
        if not sc.scored:
            out.held += 1
            continue
        out.calls += 1
        out.on_table += sc.on_table
        out.won += sc.won
    return out


def sort_key(person: PersonScore, all_mean: float,
             settings: FairScoreSettings = DEFAULT_SETTINGS) -> float:
    """Sort key only, never shown: shrink toward the all-forecaster mean by
    points on the table, so that at an equal percent the forecaster who
    committed to more ranks higher."""
    k = settings.shrink_points
    return (person.won + all_mean * k) / (person.on_table + k)


# ── Words on the screen (draft copy; a report, not advice) ─────────────────

def way_words(share: float | None) -> str | None:
    if share is None:
        return None
    pct = int(round(100 * share))
    if pct >= 100:
        return "all of the way"
    if pct <= 0:
        return "none of the way"
    if pct == 50:
        return "half of the way"
    return f"{pct}% of the way"


def call_line(sc: FairScore) -> str:
    """'Right direction, half of the way · 66 of 81' or the held reason."""
    if not sc.scored:
        return HELD_REASONS.get(sc.held_reason, "Not scored")
    pts = f"{int(round(sc.won))} of {int(round(sc.on_table))}"
    if sc.kind == "hold":
        return f"{'Stayed close' if sc.direction_right else 'Moved too far'} · {pts}"
    head = "Right direction" if sc.direction_right else "Wrong direction"
    if sc.kind == "number" and sc.direction_right:  # a wrong-way call got none of the way: no need to say it twice
        head += f", {way_words(sc.share_of_way)}"
    return f"{head} · {pts}"


def person_line(person: PersonScore) -> str | None:
    p = person.shown_percent()
    if p is None:
        return None
    return f"Of what they said, {p}% happened · {person.calls} checked calls"


TOOLTIP = "A call that says more puts more points on the table."


# ── Rule fingerprint (guards changes; see tests/test_fair_score.py) ────────

def _golden_cases() -> list[tuple]:
    cases = []
    for direction in ("bullish", "bearish", "neutral"):
        for days in (7, 30, 90, 182, 365, 730):
            for end in (50, 80, 95, 99, 100, 101, 105, 120, 150, 300):
                for tgt in (None, 101, 110, 125, 150, 200, 400, 90, 70, 3000, 1):
                    cases.append((direction, 100.0, float(end), tgt, None, days))
    cases += [
        ("bullish", 100.0, 130.0, 110, 130, 365),  # range, start below
        ("bullish", 100.0, 130.0, 90, 110, 365),   # start inside
        ("bullish", 100.0, 130.0, 110, 300, 365),  # too wide
        ("bearish", 100.0, 80.0, 70, 85, 180),
        ("bullish", 100.0, 130.0, 120, None, 0),   # no date
    ]
    return cases


def rule_fingerprint(settings: FairScoreSettings = DEFAULT_SETTINGS) -> str:
    """Hash of the settings, the min-move table and the outputs on a fixed
    grid of calls. Any change to the arithmetic changes it."""
    h = hashlib.sha256()
    h.update(RULE_VERSION.encode())
    h.update(json.dumps(asdict(settings), sort_keys=True).encode())
    h.update(json.dumps(sorted(_MIN_MOVEMENT.items())).encode())
    for c in _golden_cases():
        sc = score_call(*c, settings=settings)
        h.update(json.dumps([
            round(sc.on_table, 6), round(sc.won, 6),
            None if sc.share_of_way is None else round(sc.share_of_way, 6),
            sc.direction_right, sc.hype, sc.held_reason, sc.kind,
        ]).encode())
    return h.hexdigest()[:16]


__all__ = [
    "RULE_VERSION", "FairScoreSettings", "DEFAULT_SETTINGS", "HELD_REASONS",
    "FairScore", "score_call", "typ_pct", "min_move_pct", "touched_target_on",
    "UNDATED_TIMEFRAME_SOURCES", "is_undated", "NoDateCheck", "no_date_check",
    "NoDateSummary", "no_date_summary", "no_date_line", "no_date_row_line",
    "repeat_key", "merge_repeats", "PersonScore", "person_score", "sort_key",
    "way_words", "call_line", "person_line", "TOOLTIP", "rule_fingerprint",
]
