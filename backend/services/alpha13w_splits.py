"""Splits inside a 13-week window (prediction_alpha_13w).

price_bars holds some tickers unadjusted around a split, so the 13-week stock
return (exit close / entry close) shows the split as the move: a 2:1 split
reads as -50%. The rule is the one the site uses for shown returns
(services/return_display, 2026-12-26):

  * every lasting, split-sized jump in price_bars between the entry bar and the
    exit bar is found (return_display.split_ratio);
  * when the split table (fmp_splits) lists each of them, the exit close is put
    back at the entry's scale (divided by the jumps' product);
  * when any of them is not listed, the window cannot be trusted and the call
    gets no 13-week row (it counts on no board), like "—" on the site.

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


def adjust_exit(entry_date, exit_date, exit_close, jumps, listed):
    """(exit close at the entry's scale, status). status: 'none' (no jump),
    'listed' (every jump listed, close adjusted) or 'unlisted' (close None)."""
    inside = window_jumps(jumps, entry_date, exit_date)
    if not inside:
        return exit_close, "none"
    f = 1.0
    for d, r in inside:
        if not rd._is_listed(d, r, listed or []):
            return None, "unlisted"
        f *= r
    return float(exit_close) / f, "listed"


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
