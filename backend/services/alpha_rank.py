"""Alpha ranking — the single source of truth for how the leaderboard ranks.

WHY (backtest, 2026-12): ranking forecasters by accuracy has no predictive
power for how their NEXT calls perform. Ranking by their recent track record
of beating the S&P 500 does. Measured point-in-time over 2013-2026 on new
bullish calls (top 20% of the board minus bottom 20%, 13-week excess return
vs SPY):

    accuracy rank (the old default)              -0.1% per call, not significant
    stored own-window alpha (predictions.alpha)  +0.2%, not significant
    THIS metric (13w alpha, bullish, 2y, k=20)   +0.95%, t = 3.4, 11 of 14 years

The stored per-call ``predictions.alpha`` does NOT carry the signal: it is
measured over each call's own window (90 or 365 days), so half the calls only
report a year late and the horizons are not comparable. The metric that works
measures EVERY call over the same fixed 13 weeks. That per-call value lives
in the ``prediction_alpha_13w`` side table (migration 0026), filled from
``price_bars`` by ``jobs/refresh_alpha_13w.py``.

The ranking:

    eligible calls = BULLISH calls whose 13-week window closed in the last
                     ALPHA_WINDOW_DAYS (2 years)
    floor          = at least ALPHA_MIN_CALLS such calls
    alpha (shown)  = plain average alpha_13w over those calls
    score (hidden) = alpha * n / (n + ALPHA_SHRINK_K)

The score shrinks small samples toward zero so a forecaster with 10 lucky
calls cannot outrank one with 80 solid calls. It is a SORT KEY ONLY — the UI
shows the raw average and the call count, never the synthetic score (same
no-fake-data rule as the theme/sector shrinkage ranking).

Bullish only: the skill signal only shows on bullish calls; bearish calls
underperform regardless of who makes them. A bearish direction filter ranks
on bearish calls instead (their alpha is sign-flipped, so positive = good).
"""
from __future__ import annotations

# Fixed measurement horizon for every call (13 weeks).
ALPHA_HORIZON_DAYS = 91
# Recency window: only calls whose 13w window closed in the last 2 years.
ALPHA_WINDOW_DAYS = 730
# Shrinkage pseudo-count: "blend in 20 calls of zero alpha".
ALPHA_SHRINK_K = 20
# Minimum eligible calls to be ranked at all.
ALPHA_MIN_CALLS = 10
# A 13-week move beyond +/-200% is treated as bad data (split / ticker reuse),
# exactly as the backtest did, and the call is skipped.
ALPHA_MAX_ABS_STOCK_RETURN = 2.0

ALPHA_TABLE = "prediction_alpha_13w"


def shrunk_alpha_score(mean_alpha: float, n: int, k: int = ALPHA_SHRINK_K) -> float:
    """Sort key: the average alpha pulled toward zero for small samples."""
    if not n or n <= 0:
        return 0.0
    return float(mean_alpha) * n / (n + k)


# SQL expression form of shrunk_alpha_score, for ORDER BY.
def shrunk_alpha_score_sql(mean_expr: str, n_expr: str, k: int = ALPHA_SHRINK_K) -> str:
    return f"(({mean_expr}) * ({n_expr}) / (({n_expr}) + {int(k)}.0))"


__all__ = [
    "ALPHA_HORIZON_DAYS", "ALPHA_WINDOW_DAYS", "ALPHA_SHRINK_K", "ALPHA_MIN_CALLS",
    "ALPHA_MAX_ABS_STOCK_RETURN", "ALPHA_TABLE",
    "shrunk_alpha_score", "shrunk_alpha_score_sql",
]
