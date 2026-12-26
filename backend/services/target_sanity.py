"""
Sanity-check absurd price targets that the AI extractor occasionally
pulls from a throwaway line in a video.

The bug (#4): Haiku will sometimes turn "to the moon, $2000 by year end"
into a literal $2000 target on a $50 stock — a 40x move in 12 months.
That target then dominates the prediction's evaluation: the stock can do
its expected +20% and still score MISS because we're measuring against
an impossible bar.

The cap table below is what a real prediction can plausibly clear over a
given window. Anything above the cap gets rejected — the prediction is
still scored, but as direction-only (bullish/bearish vs entry at horizon)
with no target.

The function is intentionally pure and unit-test friendly — both the
extraction path and the historical evaluator import it so the same
threshold applies everywhere.
"""
from __future__ import annotations

# Maximum |target/entry - 1| permitted, by evaluation window. Linearly
# interpolated to avoid pretending we can tell a 31-day call from a 30-day
# call. Windows beyond a year are capped at 200% (2x) — anything bigger is
# almost certainly an extraction error rather than a real long-horizon view.
_TARGET_CAP_TABLE = {
    1: 0.10,
    7: 0.15,
    30: 0.50,
    90: 1.00,
    180: 1.50,
    365: 2.00,
}


def _max_move_for_window(timeframe_days: int | None) -> float:
    """Return the maximum permitted |target/entry - 1| for this window."""
    if not timeframe_days or timeframe_days <= 0:
        timeframe_days = 30
    keys = sorted(_TARGET_CAP_TABLE.keys())
    for k in keys:
        if timeframe_days <= k:
            return _TARGET_CAP_TABLE[k]
    return 2.0  # > 1 year


# Bug 4b (2026-06-15): the magnitude cap above catches UPSIDE blowups ("to the
# moon, $2000 on a $50 stock") but NOT a target on the WRONG SIDE of entry — a
# BULLISH call whose target sits far below entry, or a BEARISH call whose target
# sits far above it. That class is almost always an extraction slip (a dropped
# digit like AVGO $34 vs ~$385, or an EPS/PE/DCF figure misread as a price —
# ADBE $62 on a $511 stock). Like the magnitude cap, the fix DROPS the target so
# the prediction scores DIRECTION-ONLY — it never hides the row, so a real call
# is never lost (zero-false-hide by construction). The band is deliberately wide
# (must be >2x off on the wrong side) so a merely-conservative target near entry
# is untouched; only egregiously-wrong-side targets are dropped.
_WRONG_SIDE_BULL_MAX_BELOW = 0.5   # bullish: drop if target < 0.5 × entry
_WRONG_SIDE_BEAR_MIN_ABOVE = 2.0   # bearish: drop if target > 2.0 × entry

# 2026-12-26 (Nimrod's pick, thread "Check every forecast against its quote"):
# ANY target on the other side of the entry, by more than 3%, is dropped and
# the call is scored on direction only. With the target kept, a bullish call
# was a "hit" whenever the price ended at or above its target, so a Buy with
# a target of 4 on an $8 stock scored "hit" after falling to 5 (bearish is the
# mirror). Within 3% the target stays (a target set at about the price).
# WRONG_SIDE_TARGET_RULE=far restores the old >2x band.
_WRONG_SIDE_TOL = 0.03


def _wrong_side_rule() -> str:
    import os
    return "far" if os.getenv("WRONG_SIDE_TARGET_RULE", "any").strip().lower() == "far" else "any"


def sanity_check_target(
    entry_price: float | None,
    target_price: float | None,
    timeframe_days: int | None,
    direction: str | None = None,
    wrong_side_rule: str | None = None,
) -> float | None:
    """Return the target if it passes the sanity check, else None.

    Returning None signals "treat this prediction as direction-only".
    NEVER raises — bad inputs (None / non-positive / non-numeric) just
    fall through with a None return so the caller can degrade gracefully.

    When ``direction`` ('bullish'|'bearish') is supplied, an additional
    WRONG-SIDE check runs (Bug 4b): a bullish target far below entry, or a
    bearish target far above entry, is dropped to direction-only. Omitting
    ``direction`` preserves the original magnitude-only behaviour exactly.
    ``wrong_side_rule`` ("any" | "far") overrides WRONG_SIDE_TARGET_RULE; the
    YouTube insert path passes "far" so a stated target is still STORED (the
    scorer applies the current rule when it scores).

    Examples:
      sanity_check_target(50, 60, 90)              → 60.0  (20% in 90d, ok)
      sanity_check_target(50, 2000, 90)            → None  (40x in 90d, rejected)
      sanity_check_target(50, 75, 365)             → 75.0  (50% in a year, ok)
      sanity_check_target(None, 60, 90)            → None  (no entry, can't check)
      sanity_check_target(385, 34, 1095, 'bullish')→ None  (bullish target 0.09× entry)
      sanity_check_target(100, 40, 30, 'bearish')  → 40.0  (bearish target below entry, ok)
      sanity_check_target(8, 4, 365, 'bullish')    → None  (bullish target under entry: direction only)
    """
    if entry_price is None or target_price is None:
        return None
    try:
        e = float(entry_price)
        t = float(target_price)
    except (TypeError, ValueError):
        return None
    if e <= 0 or t <= 0:
        return None
    pct = abs(t / e - 1)
    cap = _max_move_for_window(timeframe_days)
    if pct > cap:
        return None
    d = (direction or "").strip().lower()
    if (wrong_side_rule or _wrong_side_rule()) == "any":
        bull_min, bear_max = 1 - _WRONG_SIDE_TOL, 1 + _WRONG_SIDE_TOL
    else:
        bull_min, bear_max = _WRONG_SIDE_BULL_MAX_BELOW, _WRONG_SIDE_BEAR_MIN_ABOVE
    if d == "bullish" and t < e * bull_min:
        return None
    if d == "bearish" and t > e * bear_max:
        return None
    return t


__all__ = ["sanity_check_target"]
