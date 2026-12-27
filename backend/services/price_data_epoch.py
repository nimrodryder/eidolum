"""One config row that says "stored prices or splits changed".

Every script that rewrites rows of price_bars that are not today's, moves
bars aside, or adds rows to fmp_splits calls bump() in the same transaction
as its write. services/return_display reads the row at most once a minute
per process and drops its 6-hour jump cache when the value has changed.

Without it, API workers that had loaded a ticker before a repair kept the old
split jumps for up to 6 hours: after the 27 Dec bar repair the site showed
"RIGHT -61%" (SITM 151753) and "WRONG +812%" (LEXX 152723) while the stored
verdicts were right.
"""
from datetime import datetime, timezone

KEY = "price_data_epoch"

# psycopg2 form (scripts that use a raw cursor); value = UTC time | reason
BUMP_SQL_PSYCOPG = (
    "INSERT INTO config (key, value) VALUES (%(k)s, %(v)s) "
    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
)
_BUMP_SQL = (
    "INSERT INTO config (key, value) VALUES (:k, :v) "
    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
)


def value(reason: str) -> str:
    return f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')}|{reason[:80]}"


def bump(db, reason: str) -> str:
    """SQLAlchemy session or connection; joins the caller's transaction."""
    from sqlalchemy import text
    v = value(reason)
    db.execute(text(_BUMP_SQL), {"k": KEY, "v": v})
    return v


def bump_cursor(cur, reason: str) -> str:
    """psycopg2 cursor; joins the caller's transaction."""
    v = value(reason)
    cur.execute(BUMP_SQL_PSYCOPG, {"k": KEY, "v": v})
    return v
