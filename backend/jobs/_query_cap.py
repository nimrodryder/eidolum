"""Time cap for the short cache-refresh jobs (2026-12-22).

The background pool sets `statement_timeout = 30s` in a connect event, but
that SET is undone by the rollback when a connection goes back to the pool,
and several batch jobs run `SET statement_timeout = 0` on pooled
connections. So a refresh job could run with no time limit at all: on
2026-12-19 refresh_global_stats and on 2026-12-22 refresh_homepage_data hung
for hours and held the single maintenance thread, so no other maintenance
job ran until the worker restarted.

`SET LOCAL` lasts only for the current transaction, so it cannot leak to the
next job that gets the connection.
"""
from sqlalchemy import text as sql_text

REFRESH_STATEMENT_TIMEOUT = "120s"


def cap_query_time(db, timeout: str = REFRESH_STATEMENT_TIMEOUT) -> None:
    """Limit each statement of this transaction to `timeout` (Postgres only)."""
    try:
        dialect = db.get_bind().dialect.name
    except Exception:
        return
    if dialect == "postgresql":
        db.execute(sql_text(f"SET LOCAL statement_timeout = '{timeout}'"))
