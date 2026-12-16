"""How much evidence stands behind a number, and per-period track records.

Everything here works on fields the server is already allowed to read
(call outcomes and dates, Eidolum's own 13-week return series). Nothing here
reads prices or targets.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

SMALL_SAMPLE = 30
VERY_SMALL_SAMPLE = 10
# One stock: few forecasters ever make 30 calls on a single stock, so the
# caution starts below 10 and a record below 5 is shown as counts, no % (2026-12-11).
STOCK_SMALL_SAMPLE = 10
STOCK_VERY_SMALL_SAMPLE = 5

_SCORE = {"hit": 1.0, "correct": 1.0, "near": 0.5, "miss": 0.0, "incorrect": 0.0}

PERIODS = (("last_12_months", 365), ("last_2_years", 730))
# The longest common call length (1 year) plus slack.
MAX_CALL_LENGTH_DAYS = 400


def is_scored(call: dict[str, Any]) -> bool:
    return (call.get("outcome") or "").lower() in _SCORE


def _plural(n: int, what: str) -> str:
    # "scored calls" -> "scored call", "forecasters" -> "forecaster" for n == 1
    if n != 1:
        return what
    return what.replace("calls", "call", 1) if "calls" in what else what.removesuffix("s")


def sample_warning(
    n: float | None, what: str = "calls", in_period: bool = True
) -> str | None:
    """Plain-language warning when a number rests on few observations."""
    if n is None:
        return None
    n = int(n)
    what = _plural(n, what)
    if n == 0:
        where = " in this period" if in_period else " yet"
        return f"No {what}{where}, so there is nothing to judge."
    if n < VERY_SMALL_SAMPLE:
        return f"Only {n} {what}: far too few to judge skill."
    if n < SMALL_SAMPLE:
        return f"Only {n} {what}: a small sample, so read this number with caution."
    return None


def stock_sample_warning(n: float | None, what: str = "calls on this stock") -> str | None:
    """Like sample_warning, for a record on one stock (thresholds 5 and 10)."""
    if n is None:
        return None
    n = int(n)
    what = _plural(n, what)
    if n == 0:
        return f"No {what} yet, so there is nothing to judge."
    if n < STOCK_VERY_SMALL_SAMPLE:
        return f"Only {n} {what}: far too few to judge skill."
    if n < STOCK_SMALL_SAMPLE:
        return f"Only {n} {what}: a small sample, so read this number with caution."
    return None


def _parse_day(raw: Any) -> date | None:
    if not isinstance(raw, str) or len(raw) < 10:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _round1(x: float) -> float:
    """Round half up, like the site does (Python's round() can go down on .x5)."""
    return float(Decimal(str(x)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def accuracy_block(right: int, close: int, wrong: int) -> dict[str, Any]:
    n = right + close + wrong
    out: dict[str, Any] = {
        "scored_calls": n,
        "right": right,
        "close": close,
        "wrong": wrong,
        "accuracy_pct": _round1((right + close / 2) / n * 100) if n else None,
    }
    warn = sample_warning(n, "scored calls")
    if warn:
        out["sample_warning"] = warn
    return {k: v for k, v in out.items() if v is not None}


def accuracy_by_period(
    calls: list[dict[str, Any]], today: date, complete: bool
) -> dict[str, Any]:
    """Right / close / wrong for calls whose result came in during each period.

    ``calls`` are scored calls (newest first) as the profile endpoint returns
    them. A call belongs to a period by its check date (when its window ended).
    """
    out: dict[str, Any] = {}
    made = [d for d in (_parse_day(c.get("prediction_date")) for c in calls) if d]
    oldest_made = min(made) if made else None
    for name, days in PERIODS:
        since = today - timedelta(days=days)
        right = close = wrong = 0
        for c in calls:
            checked = _parse_day(c.get("evaluation_date"))
            score = _SCORE.get((c.get("outcome") or "").lower())
            if checked is None or score is None or not (since < checked <= today):
                continue
            if score == 1.0:
                right += 1
            elif score == 0.5:
                close += 1
            else:
                wrong += 1
        block = accuracy_block(right, close, wrong)
        # Calls not fetched were all made before the oldest fetched one. They can
        # only belong to this period if that one is recent enough for a call
        # made before it (up to ~1 year long) to have been checked inside it.
        reaches_back = oldest_made is not None and oldest_made <= since - timedelta(
            days=MAX_CALL_LENGTH_DAYS
        )
        if not complete and not reaches_back:
            block["coverage_note"] = (
                f"Counted from the forecaster's {len(calls)} most recent scored calls only; "
                "this period has more calls than that, so the true count is higher."
            )
        out[name] = block
    return out


def exact_accuracy_by_period(body: Any) -> dict[str, Any]:
    """Period blocks from GET /api/forecaster/{id}/accuracy-periods.

    The API counts every scored call in each period, so these replace the
    estimate made from a capped page of the latest calls. Periods the answer
    does not carry (or carries in an unexpected shape) are left out.
    """
    periods = body.get("periods") if isinstance(body, dict) else None
    out: dict[str, Any] = {}
    for name, _ in PERIODS:
        raw = periods.get(name) if isinstance(periods, dict) else None
        if not isinstance(raw, dict):
            continue
        counts = [raw.get(k) for k in ("right", "close", "wrong")]
        if any(isinstance(c, bool) or not isinstance(c, int) or c < 0 for c in counts):
            continue
        out[name] = accuracy_block(*counts)
    return out


def return_block(
    avg: float | None,
    n: int | None,
    stock: float | None = None,
    sp500: float | None = None,
) -> dict[str, Any] | None:
    """13-week result of up calls. ``stock`` and ``sp500`` are the plain
    averages behind ``avg`` (how much their stocks moved, and the S&P 500 over
    the same days): the numbers to lead with. ``avg`` is the gap between them."""
    if n is None:
        return None
    out: dict[str, Any] = {"up_calls_measured": int(n)}
    if avg is not None and n:
        out["avg_13_week_return_above_sp500_pct"] = round(avg, 2)
        add_plain_returns(out, stock, sp500)
    warn = sample_warning(n, "up calls")
    if warn:
        out["sample_warning"] = warn
    return out


def add_plain_returns(out: dict[str, Any], stock: Any, sp500: Any) -> None:
    """Add the plain 13-week averages when the API sent both (older API
    versions did not): their stocks' move and the S&P 500's over the same days."""
    if isinstance(stock, (int, float)) and isinstance(sp500, (int, float)):
        out["avg_13_week_stock_return_pct"] = round(float(stock), 2)
        out["avg_13_week_sp500_return_pct"] = round(float(sp500), 2)


def _moved(x: float) -> str:
    return f"rose {x:.1f}%" if x >= 0 else f"fell {abs(x):.1f}%"


def plain_return_words(block: dict[str, Any]) -> str:
    """One clause for a summary: the plain moves when known, else the gap.
    E.g. "their stocks rose 31.0% on average within 13 weeks of each call; the
    S&P 500 rose 9.0% in the same weeks"."""
    st, sp = block.get("avg_13_week_stock_return_pct"), block.get("avg_13_week_sp500_return_pct")
    if isinstance(st, (int, float)) and isinstance(sp, (int, float)):
        return (
            f"the stocks they called up {_moved(st)} on average within 13 weeks of each "
            f"call; the S&P 500 {_moved(sp)} in the same weeks"
        )
    return (
        f"their up calls averaged {fmt_pct(block.get('avg_13_week_return_above_sp500_pct'))} "
        "vs the S&P 500 over 13 weeks"
    )


def returns_by_period(track: dict[str, Any], today: date) -> dict[str, Any] | None:
    """13-week return above the S&P 500 for up calls: last 12 months, last 2 years, career.

    The track-record endpoint gives the 2-year average directly and a
    cumulative series ("$100 on each pick" vs "$100 in the S&P 500") over all
    up calls. The career average is (expert total - market total) / picks.
    The 12-month average needs one series point per call, which the API only
    gives when the series was not thinned out (<= 120 picks).
    """
    if not track or not track.get("available"):
        return None
    out: dict[str, Any] = {}

    n_total = track.get("total_picks")
    pe, pm = track.get("profit_expert"), track.get("profit_market")
    if (
        isinstance(n_total, int)
        and n_total > 0
        and isinstance(pe, (int, float))
        and isinstance(pm, (int, float))
    ):
        out["career"] = return_block(
            (pe - pm) / n_total, n_total, pe / n_total, pm / n_total
        )

    recent_n = track.get("recent_calls")
    if isinstance(recent_n, int):
        avg2 = track.get("beat_market_pct")
        block = return_block(
            avg2 if isinstance(avg2, (int, float)) else None,
            recent_n,
            track.get("stock_return_pct"),
            track.get("sp500_return_pct"),
        )
        if block is not None and avg2 is None and recent_n:
            block["note"] = (
                f"Eidolum shows this average only from {track.get('min_calls', 10)} up calls."
            )
        out["last_2_years"] = block

    series = track.get("series") or []
    if isinstance(n_total, int) and 0 < len(series) == n_total:
        since = today - timedelta(days=365)
        prev_e = prev_m = 0.0
        diffs = []
        moves: list[tuple[float, float]] = []
        for p in series:
            e, m, d = p.get("expert"), p.get("market"), _parse_day(p.get("date"))
            if not isinstance(e, (int, float)) or not isinstance(m, (int, float)):
                diffs = None
                break
            if d is not None and since < d <= today:
                diffs.append((e - prev_e) - (m - prev_m))
                moves.append((e - prev_e, m - prev_m))
            prev_e, prev_m = e, m
        if diffs is not None:
            k = len(moves)
            out["last_12_months"] = return_block(
                sum(diffs) / len(diffs) if diffs else None,
                len(diffs),
                sum(x for x, _ in moves) / k if k else None,
                sum(y for _, y in moves) / k if k else None,
            )
    if "last_12_months" not in out and out:
        out["last_12_months_note"] = (
            "Not available for forecasters with more than 120 measured up calls: "
            "the site only publishes a thinned-out series for them."
        )

    return {k: v for k, v in out.items() if v is not None} or None


def always_up_check(track: dict[str, Any] | None) -> dict[str, Any] | None:
    """Compare the forecaster's up/down calls with someone saying "up" every time."""
    if not track:
        return None
    n = track.get("direction_calls")
    mine, base = track.get("direction_right_pct"), track.get("always_up_pct")
    if not isinstance(n, int):
        return None
    out: dict[str, Any] = {"period": "last_2_years", "calls": n}
    if isinstance(mine, (int, float)) and isinstance(base, (int, float)):
        out["direction_right_pct"] = mine
        out["always_up_pct"] = base
        out["edge_pts"] = round(mine - base, 1)
        out["verdict"] = (
            "beat the always-up baseline"
            if mine > base
            else "did no better than always saying up"
        )
    else:
        out["note"] = "Not enough up/down calls in the last 2 years to compare."
    warn = sample_warning(n, "up/down calls")
    if warn:
        out["sample_warning"] = warn
    return out


def pages_needed(oldest_call_date: str | None, today: date) -> bool:
    """Keep paging while the oldest call so far could still have been checked in the last 2 years."""
    d = _parse_day(oldest_call_date)
    # 2-year window + the longest common call length (1 year) + slack.
    return d is not None and d > today - timedelta(days=730 + MAX_CALL_LENGTH_DAYS)


def fmt_pct(x: float | None) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    return f"{x:+.1f}%"
