"""Per-call alpha vs the S&P 500 (SPY), direction-aware.

A call's alpha is how much the call beat the market *in the direction it
pointed*:

  bullish: alpha = stock_move - spy_move           = signed_return - spy
  bearish: alpha = -(stock_move - spy_move)        = signed_return + spy

``signed_return`` is the P&L-frame return the evaluators already store in
``predictions.actual_return`` (a winning bear call is positive).

Before 2026-12 every writer used ``signed_return - spy`` for both directions,
which penalised a correct bearish call twice in a rising market. Example: SPY
+10%, stock flat, bearish call -> stock lagged SPY by 10pts, so alpha is +10,
not -10.
"""
from typing import Optional


def call_alpha(direction, signed_return, spy_return) -> Optional[float]:
    """Direction-aware alpha in percentage points, rounded to 2 dp.

    Returns None when either input is missing. Neutral / unknown directions
    keep the old ``signed_return - spy`` convention.
    """
    if signed_return is None or spy_return is None:
        return None
    r, s = float(signed_return), float(spy_return)
    if (direction or "").strip().lower() in ("bearish", "bear", "short", "sell"):
        return round(r + s, 2)
    return round(r - s, 2)
