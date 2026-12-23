"""Was the far target really said? DRAFT, not wired into scoring yet.

services/target_sanity.sanity_check_target drops a target that is far from the
day's price (10% for a day ... 200% beyond a year) and the call is then scored
on direction only. That was meant for numbers the reader misread ("to the moon,
$2000"), but it also drops numbers the person really said, and always in their
favour: TSLA to $1,400 from $175.79 (live row 625300) rose 103% and shows
"right" although it is far from $1,400.

This module tells the two apart by the one thing we can check: whether the
number is in the stored words (source_verbatim_quote).

* ``number_in_quote(target, quote)``: True / False, or None when there is no
  quote to read (Wall St feeds, old rows).
* ``target_decision(...)``: what scoring should do with the target:
    keep          the target passes today's check, or it is far but the number
                  is in the quote (score against what was said);
    direction     today's behaviour: far and NOT in the quote (a misread number:
                  the direction still stands), or on the wrong side of the price;
    unconfirmed   far, and there is no quote to check (Wall St, X rows without
                  words). What to do with these is an open decision: see
                  docs in the PR. A far Wall St target is most often the split
                  bug (nominal target vs split-adjusted price), so it must not
                  be scored against the raw number before the split fix.

Pure functions, no database.
"""
from __future__ import annotations

import re

from services.target_sanity import sanity_check_target

# "$1,400", "1400", "1.4k", "1.4K", "$2.5 thousand", "3 trillion" is not a
# price; only k/thousand are scaled. Numbers glued to letters ("Q3", "S&P500")
# are skipped by the boundary.
_NUM = re.compile(
    r"(?<![\w.])\$?\s?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?(k|K|thousand)?(?![\w])"
)
_REL_TOL = 0.005   # 1,400 vs 1,399.99 stored; 0.5% covers rounding of a stored float


def numbers_in(text: str | None) -> list[float]:
    out = []
    for m in _NUM.finditer(text or ""):
        try:
            v = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        if m.group(2):
            v *= 1000.0
        out.append(v)
    return out


def number_in_quote(target, quote: str | None) -> bool | None:
    """True when the target (within 0.5%) is written in the quote."""
    if not quote or not str(quote).strip():
        return None
    try:
        t = float(target)
    except (TypeError, ValueError):
        return False
    if t <= 0:
        return False
    return any(abs(v - t) <= _REL_TOL * t for v in numbers_in(quote))


def target_decision(entry, target, window_days, direction=None, quote: str | None = None):
    """(decision, target_to_score_or_None). See the module text."""
    if target is None:
        return "none", None
    kept = sanity_check_target(entry, target, window_days, direction=direction)
    if kept is not None:
        return "keep", kept
    try:
        e, t = float(entry), float(target)
    except (TypeError, ValueError):
        return "direction", None
    if e <= 0 or t <= 0:
        return "direction", None
    d = (direction or "").strip().lower()
    # wrong side of the price (bullish target far below, bearish far above):
    # almost always an EPS / PE / dropped-digit misread; direction stands.
    if (d == "bullish" and t < e) or (d == "bearish" and t > e):
        return "direction", None
    said = number_in_quote(t, quote)
    if said is True:
        return "keep", t
    if said is False:
        return "direction", None
    return "unconfirmed", None


__all__ = ["number_in_quote", "numbers_in", "target_decision"]
