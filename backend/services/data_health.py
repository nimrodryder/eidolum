"""Is our market data flowing right now? Used as an outage brake.

Background (2026-12-09): from June to December 2026 every paid data source
lapsed (FMP 429 "Limit Reach", Tiingo backoff, Benzinga, YouTube, X). Jobs
that treat "I could not fetch a price" as "this stock is gone" then marked
~37k live calls as permanently delisted. A failed fetch during an outage is
evidence about the provider, not about the stock.

Rule for every job that makes a PERMANENT decision from missing data:
  1. Only decide while our own market data is fresh (SPY has a recent bar in
     price_bars, which the nightly Massive grouped-daily job fills for every
     US ticker). If SPY is stale, the problem is on our side: decide nothing.
  2. Only call a stock gone with positive evidence: it has no bar for
     LIVE_TICKER_LOOKBACK_DAYS while SPY bars keep arriving.
  3. Cap how many permanent marks one run may make. A sudden flood of
     "delisted" stocks is itself the sign of an outage.
"""
from __future__ import annotations

import logging
import os
from datetime import date, timedelta

from sqlalchemy import text as sql_text

log = logging.getLogger(__name__)

MARKET_PROXY_TICKER = "SPY"
# Longest normal gap between the newest SPY bar and today: a Friday bar
# checked on Tuesday after a Monday holiday is 4 days old. 5 leaves a day
# of slack for the nightly job running late.
MARKET_BAR_MAX_AGE_DAYS = int(os.getenv("MARKET_BAR_MAX_AGE_DAYS", "5"))
# Most rows one job run may mark delisted. Above this the run marks none
# and logs a BRAKE line (the daily health email reports the backlog).
MAX_DELISTED_PER_RUN = int(os.getenv("MAX_DELISTED_PER_RUN", "300"))


def latest_bar_date(db, ticker: str = MARKET_PROXY_TICKER) -> date | None:
    try:
        row = db.execute(sql_text(
            "SELECT MAX(bar_date) FROM price_bars WHERE ticker = :t"
        ), {"t": ticker}).fetchone()
    except Exception as e:  # table missing / DB hiccup: treat as unknown
        log.warning(f"[DataHealth] latest_bar_date({ticker}) failed: {e}")
        try:
            db.rollback()
        except Exception:
            pass
        return None
    d = row[0] if row else None
    if isinstance(d, str):
        d = date.fromisoformat(d[:10])
    elif d is not None and type(d).__name__ == "datetime":
        d = d.date()
    return d


def market_data_fresh(db, today: date | None = None) -> tuple[bool, date | None, int | None]:
    """(fresh, newest SPY bar date, its age in days). Unknown counts as stale."""
    today = today or date.today()
    last = latest_bar_date(db)
    if last is None:
        return False, None, None
    age = (today - last).days
    return age <= MARKET_BAR_MAX_AGE_DAYS, last, age
