"""Rebuild a call's verdict from prices, at the price scale of the call (2026-12-23).

Used by the one-off fix (scripts/wallst_fix_2026_12_25.py) and the nightly
replay check (jobs/replay_check.py). Nothing here writes to the database.

Why: price_bars mixes scales. Bars from the May 2026 FMP harvest are adjusted
for every split up to the harvest; bars added later are as traded, and old
bars are never re-adjusted (ON CONFLICT DO NOTHING). Targets are always as
said on the day (nominal). The "Phase 5" re-score of 2026-05-27
(scripts/fix_entry_price_from_price_bars.py) compared adjusted prices with
nominal targets, so calls made before a split were scored on the wrong scale
(project notes: split_price_scale, outcome_check).

The fix here never trusts one scale: for every split of a ticker it LOOKS at
the stored bars around the split day.

  * a price jump of about the split ratio  -> the bars there are as traded ("raw")
  * no jump                                 -> the bars are already adjusted
  * anything else                           -> unclear: the row is left for a person

From that it turns every bar into the as-traded price of its own day, then
measures the call at the call's scale:

    entry  = as-traded close on the call date
    exit   = as-traded close on the evaluation date x every split in between
    target = as said

and applies the same rule as jobs/historical_evaluator.py (imported tables,
target_sanity, neutral bands).
"""
from __future__ import annotations

import bisect
from datetime import date

from services.target_sanity import sanity_check_target

# The rule tables live in the evaluator; import, never copy.
from jobs.historical_evaluator import _MIN_MOVEMENT, _TOLERANCE, _get_tolerance

SCORED = ("hit", "near", "miss")
JUMP_TOLERANCE = 0.25      # a jump within 25% of the split ratio counts as the split
NO_JUMP_TOLERANCE = 0.15   # a day-over-day move under 15% counts as "no jump"
MAX_GAP_DAYS = 10          # bars on both sides of the split day must be this close


def verdict(direction: str, ref: float, eval_price: float, target: float | None,
            window_days: int | None) -> tuple[str, float, float | None]:
    """The live rule of jobs/historical_evaluator.py for one ticker call.

    Returns (outcome, raw_move_pct, target_used). ``target_used`` is None when
    target_sanity drops the target (the call is then scored on direction only).
    """
    target = sanity_check_target(ref, target, window_days, direction=direction)
    raw = round((eval_price - ref) / ref * 100, 2)
    w = window_days or 90
    tol, mm = _get_tolerance(w, _TOLERANCE), _get_tolerance(w, _MIN_MOVEMENT)
    if direction == "neutral":
        a = abs(raw)
        return ("hit" if a <= 5.0 else "near" if a <= 10.0 else "miss"), raw, target
    if target and target > 0:
        dist = abs(eval_price - target) / target * 100
        if direction == "bullish":
            if eval_price >= target or (dist <= tol and raw >= 0):
                return "hit", raw, target
            return ("near" if raw >= mm else "miss"), raw, target
        if eval_price <= target or (dist <= tol and raw <= 0):
            return "hit", raw, target
        return ("near" if raw <= -mm else "miss"), raw, target
    if direction == "bullish":
        return ("hit" if eval_price > ref else "miss"), raw, target
    return ("hit" if eval_price < ref else "miss"), raw, target


def replay_from_stored(direction: str, entry: float, stored_return: float, target: float | None,
                       window_days: int | None) -> str:
    """Verdict from the row's OWN stored entry and return (no prices needed).

    The evaluator stores return = -raw move for bearish calls, raw move
    otherwise. Used as a cheap nightly detector; a mismatch is then rebuilt
    from prices with ``rescore_from_bars`` before anything is changed.
    """
    raw = -stored_return if direction == "bearish" else stored_return
    out, _, _ = verdict(direction, entry, entry * (1 + raw / 100), target, window_days)
    return out


class Series:
    """Daily closes of one ticker as stored in price_bars, sorted by date."""

    def __init__(self, bars: dict):
        items = sorted((date.fromisoformat(str(d)[:10]), float(c)) for d, c in bars.items() if c and float(c) > 0)
        self.d = [a for a, _ in items]
        self.c = [b for _, b in items]

    def before(self, day: date):
        """Last bar strictly before ``day``: (date, close) or None."""
        i = bisect.bisect_left(self.d, day) - 1
        return (self.d[i], self.c[i]) if i >= 0 else None

    def on_or_after(self, day: date):
        i = bisect.bisect_left(self.d, day)
        return (self.d[i], self.c[i]) if i < len(self.d) else None

    def closest(self, day: date, max_days: int = 5):
        """Nearest bar to ``day`` within ``max_days`` (earlier wins a tie), the
        same window as the evaluator's _closest_price."""
        i = bisect.bisect_left(self.d, day)
        best = None
        for j in (i - 1, i):
            if 0 <= j < len(self.d):
                gap = abs((self.d[j] - day).days)
                if gap <= max_days and (best is None or gap < best[0]):
                    best = (gap, j)
        return (self.d[best[1]], self.c[best[1]]) if best else None


def classify_split(series: Series, ex_date: date, ratio: float) -> str:
    """'raw', 'adjusted' or 'unclear' for one split, from the stored bars.

    ``ratio`` = new shares per old share (2.0 for a 2-for-1, 0.1 for a
    1-for-10 reverse split). As traded, the price falls to about 1/ratio on
    the split day.
    """
    if not ratio or abs(ratio - 1) < 0.05:
        return "adjusted"     # no visible effect either way
    a, b = series.before(ex_date), series.on_or_after(ex_date)
    if not a or not b or (b[0] - a[0]).days > MAX_GAP_DAYS:
        return "unclear"
    move = b[1] / a[1]
    looks_raw = abs(move * ratio - 1) <= JUMP_TOLERANCE
    looks_adjusted = abs(move - 1) <= NO_JUMP_TOLERANCE
    if looks_raw and looks_adjusted:
        # A small ratio (about 0.8-1.25, e.g. 6:5 or a spin-off) sits inside
        # both tolerances, so one day's move cannot tell the two apart
        # (GGB 2024-04-18 6:5, move 0.997, was called raw). Any doubt goes to
        # a person, never to a verdict change.
        return "unclear"
    if looks_raw:
        return "raw"
    if looks_adjusted:
        return "adjusted"
    return "unclear"


def rescore_from_bars(*, direction: str, call_date: date, eval_date: date, target: float | None,
                      window_days: int | None, series: Series, splits: dict) -> dict:
    """Rebuild one call's verdict at the call's price scale.

    ``splits`` = {ex_date: ratio} from a split table (fmp_splits, checked
    against a second source by the caller). Returns a dict with status
    'ok' (outcome, entry, exit, raw move) or 'needs_review' with a reason.
    """
    kinds = {}
    for ex, r in splits.items():
        if ex > call_date:            # only splits after the call change its scale
            kinds[ex] = classify_split(series, ex, r)
    if any(k == "unclear" for k in kinds.values()):
        bad = sorted(str(ex) for ex, k in kinds.items() if k == "unclear")
        return {"status": "needs_review", "reason": "split_unclear_in_bars:" + ",".join(bad)}
    e0, e1 = series.closest(call_date), series.closest(eval_date)
    if not e0 or not e1:
        return {"status": "needs_review", "reason": "no_price"}

    def as_traded(day: date, close: float) -> float:
        # an adjusted bar is divided by every later adjusted-in split
        f = 1.0
        for ex, r in splits.items():
            if ex > day and kinds.get(ex) == "adjusted":
                f *= r
        return close * f

    # a jump between call and evaluation that no split explains (a split the
    # table misses, a ticker reused by another company) -> a person looks
    i0, i1 = bisect.bisect_left(series.d, e0[0]), bisect.bisect_right(series.d, e1[0])
    for i in range(max(i0, 1), i1):
        m = series.c[i] / series.c[i - 1]
        if m < 0.6 or m > 1.67:
            if not any(abs((series.d[i] - ex).days) <= MAX_GAP_DAYS for ex in kinds):
                return {"status": "needs_review", "reason": f"unexplained_jump:{series.d[i]}"}

    entry = as_traded(*e0)
    exit_nominal = as_traded(*e1)
    between = 1.0
    for ex, r in splits.items():
        if call_date < ex <= e1[0]:
            between *= r
    exit_callscale = exit_nominal * between
    out, raw, tgt_used = verdict(direction, entry, exit_callscale, target, window_days)
    return {"status": "ok", "outcome": out, "entry": round(entry, 4), "exit": round(exit_callscale, 4),
            "raw_move": raw, "target_used": tgt_used, "splits_after_call": len(kinds)}


def merge_split_tables(primary: dict, second: dict | None, start: date | None = None) -> tuple[dict, dict]:
    """Check one split table against another, per ticker.

    Returns (agreed, disputed). A split is agreed when the second table has
    the same ratio within 2% on a date within 5 days, or when there is no
    second table at all for that ticker AND period (then the bars check in
    ``classify_split`` is the only confirmation). Disputed splits are listed
    for a person and the rows that touch them are not changed.
    """
    if not second:
        return primary, {}
    agreed, disputed = {}, {}
    for t, sp in primary.items():
        other = second.get(t, {})
        for ex, r in sp.items():
            if start and ex < start:
                agreed.setdefault(t, {})[ex] = r
                continue
            ok = any(abs((ex - ex2).days) <= 5 and abs(r2 / r - 1) <= 0.02 for ex2, r2 in other.items())
            (agreed if ok else disputed).setdefault(t, {})[ex] = r
    for t, sp in second.items():
        for ex2, r2 in sp.items():
            if start and ex2 < start:
                continue
            if not any(abs((ex2 - ex).days) <= 5 for ex in primary.get(t, {})):
                disputed.setdefault(t, {})[ex2] = r2
    return agreed, disputed


