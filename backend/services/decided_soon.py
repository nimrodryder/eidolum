"""Calls about to be decided: open calls whose time window ends soon.

Powers GET /api/activity/decided-soon (used by the AI-assistant plug-in's
"decided soon" tool). Every open call has a date on which Eidolum checks it;
this lists the ones whose date falls in the next N days, with each caller's
own checked record next to it, so a reader can see who is about to be proven
right or wrong. It says nothing about which way a stock will go.

Read-only, built only from Eidolum's own outcomes and dates: no prices,
targets, quotes or links leave this module. Community/user predictions are
left out (only Wall St, YouTube and X sources).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import text as sql_text

from services.scored_summary import (
    SOURCE_CASE, SOURCES, _RIGHT, _SCORED, _WRONG, _counts, _iso, _visible,
)

# A caller's record counts as solid from this many checked calls; solid
# records are listed first, best accuracy first.
SOLID_RECORD = 30
# One prolific caller must not fill the list.
MAX_CALLS_PER_FORECASTER = 3
MAX_CALLS = 60


def _rank_key(row):
    """Solid records first (best accuracy first), then the rest by record
    size; within a tie, the call decided soonest."""
    rec = row["record"]
    solid = rec["scored"] >= SOLID_RECORD
    return (0 if solid else 1,
            -(rec["accuracy"] or 0) if solid else -rec["scored"],
            row["evaluation_date"] or "", row["id"])


def build_decided_soon(db, days=7, source=None, ticker=None, now=None):
    now = now or datetime.utcnow()
    end = now + timedelta(days=days)
    params = {"now": now, "end": end}
    extra = ""
    if ticker:
        extra += " AND p.ticker = :ticker"
        params["ticker"] = ticker.upper()
    src_filter = ""
    if source in SOURCES:
        src_filter = " AND src = :src"
        params["src"] = source

    rows = db.execute(sql_text(f"""
        WITH pend AS (
            SELECT p.id, p.ticker, p.direction, p.prediction_date, p.evaluation_date,
                   p.window_days, p.forecaster_id, {SOURCE_CASE} AS src
            FROM predictions p
            WHERE p.outcome = 'pending'
              AND p.direction IN ('bullish', 'bearish')
              AND p.evaluation_date > :now AND p.evaluation_date <= :end
              AND {_visible()}{extra}
        ),
        rec AS (
            SELECT p.forecaster_id,
                   COUNT(*) FILTER (WHERE p.outcome IN {_RIGHT}) AS right_n,
                   COUNT(*) FILTER (WHERE p.outcome = 'near') AS close_n,
                   COUNT(*) FILTER (WHERE p.outcome IN {_WRONG}) AS wrong_n
            FROM predictions p
            WHERE p.forecaster_id IN (SELECT DISTINCT forecaster_id FROM pend)
              AND p.outcome IN {_SCORED}
              AND {_visible()}
            GROUP BY p.forecaster_id
        )
        SELECT pend.id, pend.ticker, pend.direction, pend.prediction_date,
               pend.evaluation_date, pend.window_days, pend.src,
               f.id, f.name, f.firm, ts.company_name,
               rec.right_n, rec.close_n, rec.wrong_n
        FROM pend
        JOIN forecasters f ON f.id = pend.forecaster_id
        LEFT JOIN rec ON rec.forecaster_id = pend.forecaster_id
        LEFT JOIN ticker_sectors ts ON ts.ticker = pend.ticker
        WHERE src <> 'other'{src_filter}
    """), params).fetchall()

    by_source = {s: 0 for s in SOURCES}
    calls = []
    for r in rows:
        if r[6] in by_source:
            by_source[r[6]] += 1
        calls.append({
            "id": r[0], "ticker": r[1], "direction": r[2],
            "prediction_date": _iso(r[3]), "evaluation_date": _iso(r[4]),
            "window_days": r[5], "source": r[6],
            "days_left": max(0, (r[4].date() - now.date()).days) if r[4] else None,
            "forecaster_id": r[7], "forecaster_name": r[8], "firm": r[9],
            "company_name": r[10],
            "record": _counts(r[11], r[12], r[13]),
        })

    calls.sort(key=_rank_key)
    per, listed = {}, []
    for c in calls:
        n = per.get(c["forecaster_id"], 0)
        if n >= MAX_CALLS_PER_FORECASTER:
            continue
        per[c["forecaster_id"]] = n + 1
        listed.append(c)
        if len(listed) >= MAX_CALLS:
            break

    return {
        "as_of": now.replace(microsecond=0).isoformat() + "Z",
        "window_days": days,
        "from": now.date().isoformat(),
        "to": end.date().isoformat(),
        "ticker": ticker.upper() if ticker else None,
        "source": source if source in SOURCES else None,
        "open_calls_decided": len(rows),
        "by_source": by_source,
        "forecasters": len({c["forecaster_id"] for c in calls}),
        "solid_record_min_calls": SOLID_RECORD,
        "calls": listed,
    }
