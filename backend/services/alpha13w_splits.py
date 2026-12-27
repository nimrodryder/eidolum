"""Splits inside a 13-week window (prediction_alpha_13w).

price_bars holds some tickers unadjusted around a split, so the 13-week stock
return (exit close / entry close) shows the split as the move: a 2:1 split
reads as -50%. The rule is the one the site uses for shown returns
(services/return_display, 2026-12-26):

  * every lasting, split-sized jump in price_bars between the entry bar and the
    exit bar is found (return_display.split_ratio);
  * a jump the split table (fmp_splits) lists, or an unlisted rise of 5x or
    more (a reverse split missing from the table), is taken out: the exit
    close is put back at the entry's scale (rule v3: not when the window also
    holds a stretch at another scale that comes back, see return_display);
  * any other unlisted jump (a drop of a third, a half, ...) is kept as a
    real move: biotech crashes have exactly those sizes (Yahoo check
    2026-12-26). The 13-week table has no verdict to settle it.

The bounds of the job (|stock return| <= ALPHA_MAX_ABS_STOCK_RETURN) apply to
the adjusted return.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from services.alpha_rank import ALPHA_MAX_ABS_STOCK_RETURN
from services import return_display as rd


def window_jumps(jumps, entry_date, exit_date):
    """Jumps (bar_date, ratio) with entry_date < bar_date <= exit_date."""
    return [(d, r) for d, r in (jumps or []) if d and entry_date < d <= exit_date]


def adjust_exit(entry_date, exit_date, exit_close, jumps, listed, others=()):
    """(exit close at the entry's scale, status). status: 'none' (no jump, or
    only jumps kept as real moves, or a window left as it is) or 'split'
    (close adjusted). others: dates of other lasting big moves (rule v3)."""
    inside = window_jumps(jumps, entry_date, exit_date)
    if not inside:
        return exit_close, "none"
    oth = [d for d in (others or ()) if d and entry_date < d <= exit_date]
    take, _maybe = rd.split_factors(inside, listed or [], oth)
    if take == 1.0:
        return exit_close, "none"
    return float(exit_close) / take, "split"


def values(sgn, e_close, x_close, se_close, sx_close) -> Optional[tuple]:
    """(alpha_13w, stock_return, spy_return) in percent, rounded like the job,
    or None when a close is missing or the stock return is out of bounds.
    Exact decimal math, like the job's numeric columns."""
    try:
        e, x, se, sx = (Decimal(str(v)) for v in (e_close, x_close, se_close, sx_close))
    except (TypeError, ValueError, ArithmeticError):
        return None
    if e <= 0 or se <= 0 or x <= 0 or sx <= 0:
        return None
    stock = x / e - 1
    if abs(stock) > Decimal(str(ALPHA_MAX_ABS_STOCK_RETURN)):
        return None
    spy = sx / se - 1
    return (_r2(sgn * (stock - spy) * 100), _r2(stock * 100), _r2(spy * 100))


def _r2(v: Decimal) -> float:
    """Round half away from zero, like Postgres ROUND(numeric, 2)."""
    return float(v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
