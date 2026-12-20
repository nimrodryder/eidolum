"""
Activity hub endpoints — powers the unified Activity page.
Four feeds: recent predictions, recently scored, expiring, and friend activity.
"""
import datetime
import re
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from sqlalchemy import text as sql_text
from typing import Optional

from database import get_db
from rate_limit import limiter
from auth import get_current_user as _decode_token
from services.ticker_display import resolve_ticker_display_name
from services.prediction_visibility import yt_visible_filter
from routers._prediction_filters import hedged_filter_sql

_YT_VIS_P = yt_visible_filter("p")
_HEDGED_P = hedged_filter_sql("p")

router = APIRouter()
_optional_bearer = HTTPBearer(auto_error=False)


# ── GET /api/activity/recent-predictions ────────────────────────────────────


@router.get("/activity/recent-predictions")
@limiter.limit("60/minute")
def recent_predictions(request: Request, db: Session = Depends(get_db)):
    """Most recent analyst predictions submitted. Ordering uses
    publish-time (prediction_date), not ingest-time (created_at),
    so a Jan 2024 prediction backfilled today doesn't dominate the
    top of the feed with a "3h ago" label."""
    rows = db.execute(sql_text(f"""
        SELECT p.id, p.ticker, p.direction, p.target_price, p.entry_price,
               p.prediction_date, p.window_days, p.context, p.exact_quote,
               p.created_at,
               f.id AS fid, f.name AS fname, f.accuracy_score,
               ts.company_name,
               p.source_type, p.verified_by,
               p.source_verbatim_quote,
               p.evaluation_deferred, p.evaluation_deferred_reason
        FROM predictions p
        JOIN forecasters f ON f.id = p.forecaster_id
        LEFT JOIN ticker_sectors ts ON ts.ticker = p.ticker
        WHERE {_YT_VIS_P}{_HEDGED_P}
        ORDER BY COALESCE(p.prediction_date, p.created_at) DESC, p.id DESC
        LIMIT 20
    """)).fetchall()

    return [
        {
            "id": r[0], "ticker": r[1], "direction": r[2],
            "target_price": float(r[3]) if r[3] else None,
            "entry_price": float(r[4]) if r[4] else None,
            "prediction_date": r[5].isoformat() if r[5] else None,
            "window_days": r[6],
            "context": (r[16] or r[8] or r[7] or "")[:300],
            "created_at": r[9].isoformat() if r[9] else None,
            "forecaster_id": r[10], "forecaster_name": r[11],
            "accuracy": round(float(r[12]), 1) if r[12] else None,
            "company_name": resolve_ticker_display_name(r[1], r[13]),
            "source_type": r[14], "verified_by": r[15],
            "source_verbatim_quote": r[16],
            "evaluation_deferred": r[17],
            "evaluation_deferred_reason": r[18],
            "type": "prediction",
        }
        for r in rows
    ]


# ── GET /api/activity/recently-scored ───────────────────────────────────────


_RECENT_COLUMNS = """
        SELECT p.id, p.ticker, p.direction, p.target_price, p.entry_price,
               p.outcome, p.actual_return, p.evaluation_date, p.prediction_date,
               p.context, p.exact_quote,
               f.id AS fid, f.name AS fname, f.accuracy_score,
               ts.company_name, p.evaluated_at,
               p.source_type, p.verified_by,
               p.source_verbatim_quote,
               p.evaluation_deferred, p.evaluation_deferred_reason
        FROM predictions p
        JOIN forecasters f ON f.id = p.forecaster_id
        LEFT JOIN ticker_sectors ts ON ts.ticker = p.ticker
        WHERE p.outcome IN ('hit', 'near', 'miss', 'correct', 'incorrect')
          AND p.actual_return IS NOT NULL
          AND p.actual_return != 0
"""
_SCORED_ORDER = "ORDER BY COALESCE(p.evaluated_at, p.evaluation_date) DESC NULLS LAST, p.id DESC"

# Filtered asks ("what was decided on my stocks this week"): at most this many
# rows per stock, and this many in all.
RECENT_PER_TICKER = 10
RECENT_FILTERED_LIMIT = 250
RECENT_MAX_TICKERS = 25
_TICKER_RE = re.compile(r"^[A-Z0-9.\-]{1,15}$")


def parse_tickers(raw: Optional[str]) -> Optional[list]:
    """'nvda, AAPL,,brk.b' -> ['NVDA', 'AAPL', 'BRK.B'] (order kept, no repeats).
    Raises ValueError on a bad symbol or more than RECENT_MAX_TICKERS."""
    if raw is None or not raw.strip():
        return None
    out: list = []
    for part in raw.split(","):
        sym = part.strip().upper()
        if not sym:
            continue
        if not _TICKER_RE.match(sym):
            raise ValueError(f"Not a ticker symbol: {part.strip()[:20]!r}")
        if sym not in out:
            out.append(sym)
    if len(out) > RECENT_MAX_TICKERS:
        raise ValueError(f"At most {RECENT_MAX_TICKERS} tickers")
    return out or None


def build_recently_scored(db, tickers: Optional[list] = None, days: Optional[int] = None) -> list:
    """Recently evaluated calls with real return data, newest decided first.

    With no filter: the last 30 days, 30 rows, and the old fallback when
    none (unchanged). With ``tickers`` and/or ``days``: only those stocks and
    that window (30 days when only tickers are given), up to
    RECENT_PER_TICKER rows per stock, and no fallback: an empty list means
    nothing on those stocks was decided in the window."""
    if not tickers and days is None:
        rows = db.execute(sql_text(f"""{_RECENT_COLUMNS}
              AND COALESCE(p.evaluated_at, p.evaluation_date) > NOW() - INTERVAL '30 days'
              AND {_YT_VIS_P}{_HEDGED_P}
            {_SCORED_ORDER}
            LIMIT 30
        """)).fetchall()
        # Fallback: if nothing scored recently with real returns, show top scored predictions
        if not rows:
            rows = db.execute(sql_text(f"""{_RECENT_COLUMNS}
                  AND {_YT_VIS_P}{_HEDGED_P}
                {_SCORED_ORDER}
                LIMIT 30
            """)).fetchall()
        return [_scored_row(r) for r in rows]

    window = days if days is not None else 30
    params: dict = {"days": window}
    ticker_sql = ""
    if tickers:
        ticker_sql = "AND p.ticker = ANY(:tickers)"
        params["tickers"] = list(tickers)
    rows = db.execute(sql_text(f"""
        SELECT * FROM (
            SELECT q.*, ROW_NUMBER() OVER (
                PARTITION BY q.ticker
                ORDER BY COALESCE(q.evaluated_at, q.evaluation_date) DESC NULLS LAST, q.id DESC
            ) AS rn
            FROM ({_RECENT_COLUMNS}
                  AND COALESCE(p.evaluated_at, p.evaluation_date) > NOW() - make_interval(days => :days)
                  {ticker_sql}
                  AND {_YT_VIS_P}{_HEDGED_P}
            ) q
        ) ranked
        WHERE rn <= {RECENT_PER_TICKER}
        ORDER BY COALESCE(evaluated_at, evaluation_date) DESC NULLS LAST, id DESC
        LIMIT {RECENT_FILTERED_LIMIT}
    """), params).fetchall()
    return [_scored_row(r) for r in rows]


def _scored_row(r) -> dict:
    return {
        "id": r[0], "ticker": r[1], "direction": r[2],
        "target_price": float(r[3]) if r[3] else None,
        "entry_price": float(r[4]) if r[4] else None,
        "outcome": r[5],
        "actual_return": round(float(r[6]), 1) if r[6] is not None else None,
        "evaluation_date": r[7].isoformat() if r[7] else None,
        "prediction_date": r[8].isoformat() if r[8] else None,
        "context": (r[18] or r[10] or r[9] or "")[:300],
        "forecaster_id": r[11], "forecaster_name": r[12],
        "accuracy": round(float(r[13]), 1) if r[13] else None,
        "company_name": resolve_ticker_display_name(r[1], r[14]),
        "scored_at": r[15].isoformat() if r[15] else (r[7].isoformat() if r[7] else None),
        "source_type": r[16], "verified_by": r[17],
        "source_verbatim_quote": r[18],
        "evaluation_deferred": r[19],
        "evaluation_deferred_reason": r[20],
        "type": "scored",
    }


@router.get("/activity/recently-scored")
@limiter.limit("60/minute")
def recently_scored(request: Request,
                    tickers: Optional[str] = Query(None, max_length=400,
                                                   description="Comma list of up to 25 symbols"),
                    days: Optional[int] = Query(None, ge=1, le=60),
                    db: Session = Depends(get_db)):
    """Recently evaluated predictions — scored within the last 30 days, with real return data.

    Optional ``tickers`` (comma list, up to 25) and ``days`` (1-60) narrow it
    to those stocks and that window, newest decided first, up to 10 per stock.
    """
    try:
        wanted = parse_tickers(tickers)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return build_recently_scored(db, tickers=wanted, days=days)


# ── GET /api/activity/scored-summary ────────────────────────────────────────

_SUMMARY_TTL_S = 900
_summary_cache: dict = {}


@router.get("/activity/scored-summary")
@limiter.limit("60/minute")
def scored_summary(request: Request, days: int = Query(7, ge=1, le=31),
                   db: Session = Depends(get_db)):
    """Calls whose time window ended in the last `days` days, with results, plus
    how fresh each source is (newest call, calls per month). Outcomes and dates
    only: no prices, targets, quotes or links. Cached for 15 minutes."""
    import time as _time
    from services.scored_summary import build_summary

    hit = _summary_cache.get(days)
    if hit and (_time.time() - hit[1]) < _SUMMARY_TTL_S:
        return hit[0]
    value = build_summary(db, days=days)
    _summary_cache[days] = (value, _time.time())
    return value


# ── heavy read-only summaries ───────────────────────────────────────────────
# These aggregate over most of the predictions table. They are built off the
# request, once per key, and an older value is served while a new one is
# built (services/heavy_cache.py), so they answer inside the API's 8 s cut.

import time as _time

from services.heavy_cache import cached_heavy as _cached_heavy


# ── GET /api/activity/decided-soon ──────────────────────────────────────────

_decided_cache: dict = {}
_DECIDED_CACHE_MAX = 256
# Every forecaster's checked record, shared by all decided-soon lists. Records
# move by a few calls a day, so 30 minutes old is fine.
_RECORDS_TTL_S = 1800
_records: dict = {}


def _decided_records(bdb):
    from services.decided_soon import build_records
    hit = _records.get("all")
    if hit and (_time.time() - hit[1]) < _RECORDS_TTL_S:
        return hit[0]
    value = build_records(bdb)
    _records["all"] = (value, _time.time())
    return value


@router.get("/activity/decided-soon")
@limiter.limit("60/minute")
def decided_soon(request: Request,
                 days: int = Query(7, ge=1, le=60),
                 source: Optional[str] = Query(None, pattern="^(wallst|youtube|x)$"),
                 ticker: Optional[str] = Query(None, pattern=r"^[A-Za-z0-9.\-]{1,15}$"),
                 db: Session = Depends(get_db)):
    """Open calls whose time window ends in the next `days` days, each with its
    caller's checked record (solid records first). Outcomes and dates only: no
    prices, targets, quotes or links. Cached for 15 minutes."""
    from services.decided_soon import build_decided_soon

    key = (days, source, (ticker or "").upper())
    return _cached_heavy(
        _decided_cache, key, _SUMMARY_TTL_S,
        lambda bdb: build_decided_soon(bdb, days=days, source=source, ticker=ticker,
                                       records=_decided_records(bdb)),
        max_size=_DECIDED_CACHE_MAX,
    )


# ── GET /api/sources/showdown ───────────────────────────────────────────────

_showdown_cache: dict = {}
_SHOWDOWN_TTL_S = 6 * 3600  # two years of results move slowly


@router.get("/sources/showdown")
@limiter.limit("30/minute")
def source_showdown(request: Request,
                    period: str = Query("2y", pattern="^(12m|2y|all)$"),
                    sector: Optional[str] = Query(None, max_length=60),
                    db: Session = Depends(get_db)):
    """Wall St vs YouTube vs X on the same yardsticks: accuracy, up calls vs
    the S&P 500 (average and median), the always-up baseline, and how many
    forecasters beat the S&P 500. Outcomes and returns only. Cached 6 hours."""
    from services.source_showdown import build_showdown

    key = (period, sector or "")
    return _cached_heavy(
        _showdown_cache, key, _SHOWDOWN_TTL_S,
        lambda bdb: build_showdown(bdb, period=period, sector=sector or None),
        max_size=64,
    )


# ── GET /api/activity/expiring ──────────────────────────────────────────────


@router.get("/activity/expiring")
@limiter.limit("60/minute")
def expiring_predictions(request: Request, db: Session = Depends(get_db)):
    """Analyst predictions expiring soonest (within next 60 days)."""
    rows = db.execute(sql_text(f"""
        SELECT p.id, p.ticker, p.direction, p.target_price, p.entry_price,
               p.evaluation_date, p.prediction_date, p.window_days,
               p.context, p.exact_quote,
               f.id AS fid, f.name AS fname, f.accuracy_score,
               ts.company_name,
               p.source_type, p.verified_by,
               p.source_verbatim_quote,
               p.evaluation_deferred, p.evaluation_deferred_reason
        FROM predictions p
        JOIN forecasters f ON f.id = p.forecaster_id
        LEFT JOIN ticker_sectors ts ON ts.ticker = p.ticker
        WHERE p.outcome = 'pending'
          AND p.evaluation_date IS NOT NULL
          AND p.evaluation_date > NOW()
          AND p.evaluation_date < NOW() + INTERVAL '60 days'
          AND {_YT_VIS_P}{_HEDGED_P}
        ORDER BY p.evaluation_date ASC
        LIMIT 30
    """)).fetchall()

    now = datetime.datetime.utcnow()
    return [
        {
            "id": r[0], "ticker": r[1], "direction": r[2],
            "target_price": float(r[3]) if r[3] else None,
            "entry_price": float(r[4]) if r[4] else None,
            "evaluation_date": r[5].isoformat() if r[5] else None,
            "prediction_date": r[6].isoformat() if r[6] else None,
            "window_days": r[7],
            "context": (r[16] or r[9] or r[8] or "")[:300],
            "days_remaining": max(0, (r[5] - now).days) if r[5] else None,
            "forecaster_id": r[10], "forecaster_name": r[11],
            "accuracy": round(float(r[12]), 1) if r[12] else None,
            "company_name": resolve_ticker_display_name(r[1], r[13]),
            "source_type": r[14], "verified_by": r[15],
            "source_verbatim_quote": r[16],
            "evaluation_deferred": r[17],
            "evaluation_deferred_reason": r[18],
            "type": "expiring",
        }
        for r in rows
    ]


# ── GET /api/activity/friends ───────────────────────────────────────────────


@router.get("/activity/friends")
@limiter.limit("60/minute")
def friend_activity(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_optional_bearer),
    db: Session = Depends(get_db),
):
    """Recent predictions from users that the current user follows."""
    current_user_id = None
    if credentials and credentials.credentials:
        try:
            data = _decode_token(credentials.credentials)
            current_user_id = data.get("user_id")
        except Exception:
            pass

    if not current_user_id:
        return []

    # Get followed user IDs
    from models import Follow
    following_ids = [
        f.following_id
        for f in db.query(Follow.following_id).filter(Follow.follower_id == current_user_id).all()
    ]

    if not following_ids:
        return []

    rows = db.execute(sql_text("""
        SELECT up.id, up.ticker, up.direction, up.price_target, up.price_at_call,
               up.outcome, up.created_at, up.expires_at, up.evaluated_at,
               up.evaluation_window_days,
               u.id AS uid, u.username, u.user_type,
               ts.company_name
        FROM user_predictions up
        JOIN users u ON u.id = up.user_id
        LEFT JOIN ticker_sectors ts ON ts.ticker = up.ticker
        WHERE up.user_id = ANY(:friend_ids)
          AND up.deleted_at IS NULL
        ORDER BY up.created_at DESC
        LIMIT 20
    """), {"friend_ids": following_ids}).fetchall()

    now = datetime.datetime.utcnow()
    return [
        {
            "id": r[0], "ticker": r[1], "direction": r[2],
            "target_price": float(r[3]) if r[3] else None,
            "entry_price": float(r[4]) if r[4] else None,
            "outcome": r[5],
            "created_at": r[6].isoformat() if r[6] else None,
            "expires_at": r[7].isoformat() if r[7] else None,
            "evaluated_at": r[8].isoformat() if r[8] else None,
            "window_days": r[9],
            "user_id": r[10], "username": r[11],
            "user_type": r[12] or "player",
            "company_name": resolve_ticker_display_name(r[1], r[13]),
            "type": "friend",
        }
        for r in rows
    ]
