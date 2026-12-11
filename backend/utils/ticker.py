"""Ticker existence helpers.

A "known" ticker is one any of these three sources has heard of:
  1. ``TICKER_INFO`` — the in-memory hardcoded lookup
  2. ``ticker_sectors`` — the DB catalog populated by the sector job
  3. ``predictions`` — at least one prediction has been filed against it

If all three say no, the ticker is unknown and user-facing endpoints
should return 404 instead of rendering an empty "0 calls" page for a
path that was never real.
"""
from __future__ import annotations

import re

from sqlalchemy import text as sql_text

# A US share class written with a dash, slash, underscore or space instead of
# the dot (BRK-B, BRK/B, BF_B, "BRK B"). Base is 1-4 letters, class is one
# letter. Exchange suffixes (SHOP.TO), warrants (-WS) and crypto pairs
# (BTC-USD) have longer tails, so they never match.
_CLASS_SEP = re.compile(r"^([A-Z]{1,4})[\-/_ ]([A-Z])$")

# Share classes some filings write with no separator at all. Only symbols
# that are not real tickers on their own (checked 2026-12-10), so mapping
# them can never hide a different company.
TICKER_ALIASES = {
    "BRKB": "BRK.B",
    "BRKA": "BRK.A",
    "RDSA": "RDS.A",
    "RDSB": "RDS.B",
}


def canonical_ticker(ticker: str | None) -> str:
    """The one spelling a ticker is stored and looked up under.

    Upper case, no leading ``$``, no surrounding spaces or trailing dot
    (``MNMD.``), and a share class
    joined with a dot: ``brk-b`` / ``$BRK/B`` / ``BRK B`` -> ``BRK.B``.
    The dot is the house format: the evaluator's ticker filter, the
    share-class allowlists in jobs/retry_no_data.py and Benzinga all use
    it. FMP/Yahoo write ``BRK-B``, which is how the same stock ended up
    stored twice. Anything else passes through unchanged (upper-cased).
    """
    if not ticker:
        return ""
    t = ticker.strip().upper().lstrip("$").strip().rstrip(".")
    m = _CLASS_SEP.match(t)
    if m:
        return f"{m.group(1)}.{m.group(2)}"
    return TICKER_ALIASES.get(t, t)


def canonical_ticker_sql(expr: str) -> str:
    """Postgres twin of :func:`canonical_ticker` for raw INSERT ... SELECT
    statements that never pass through the Prediction model."""
    base = (
        "regexp_replace(rtrim(ltrim(upper(trim(" + expr + ")), '$'), '.'), "
        "'^([A-Z]{1,4})[-/_ ]([A-Z])$', '\\1.\\2')"
    )
    cases = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in TICKER_ALIASES.items())
    return f"(CASE {base} {cases} ELSE {base} END)"


def ticker_is_known(db, ticker: str) -> bool:
    """Return True when the ticker is known to any of the three sources."""
    if not ticker:
        return False
    t = ticker.upper().strip()
    if not t:
        return False

    try:
        from ticker_lookup import TICKER_INFO
        if t in TICKER_INFO:
            return True
    except Exception:
        pass

    try:
        row = db.execute(
            sql_text("SELECT 1 FROM ticker_sectors WHERE ticker = :t LIMIT 1"),
            {"t": t},
        ).first()
        if row:
            return True
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass

    try:
        row = db.execute(
            sql_text("SELECT 1 FROM predictions WHERE ticker = :t LIMIT 1"),
            {"t": t},
        ).first()
        if row:
            return True
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass

    return False
