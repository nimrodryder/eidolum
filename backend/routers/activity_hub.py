"""
Activity hub endpoints — powers the unified Activity page.
Four feeds: recent predictions, recently scored, expiring, and friend activity.
"""
import datetime
from fastapi import APIRouter, Depends, Query, Request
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


@router.get("/activity/recently-scored")
@limiter.limit("60/minute")
def recently_scored(request: Request, db: Session = Depends(get_db)):
    """Recently evaluated predictions — scored within the last 30 days, with real return data."""
    rows = db.execute(sql_text(f"""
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
          AND COALESCE(p.evaluated_at, p.evaluation_date) > NOW() - INTERVAL '30 days'
          AND {_YT_VIS_P}{_HEDGED_P}
        ORDER BY COALESCE(p.evaluated_at, p.evaluation_date) DESC NULLS LAST, p.id DESC
        LIMIT 30
    """)).fetchall()

    # Fallback: if nothing scored recently with real returns, show top scored predictions
    if not rows:
        rows = db.execute(sql_text(f"""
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
              AND {_YT_VIS_P}{_HEDGED_P}
            ORDER BY COALESCE(p.evaluated_at, p.evaluation_date) DESC NULLS LAST, p.id DESC
            LIMIT 30
        """)).fetchall()

    return [
        {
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
        for r in rows
    ]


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
# These aggregate over most of the predictions table, so they run on the
# background pool (30 s statement limit instead of the 5 s user limit), one
# build at a time, and are cached.
#
# Every request has to answer inside the API's 8 s cut (RequestTimeoutMiddleware),
# but a build can take longer when the database is busy. So a build never runs
# on the request itself: it runs on its own thread, at most one per key, and
#  - a fresh cached value is returned at once;
#  - an older value (up to HEAVY_STALE_S) is returned at once while a new one
#    is built behind it;
#  - with nothing cached, the request waits up to HEAVY_WAIT_S for the build and
#    otherwise answers 503 "being built" (the build keeps going and fills the
#    cache for the next request).
# Before this, requests that arrived during a slow build queued on the lock and
# each rebuilt the same value after it, so all of them ran into the 8 s cut.

import logging as _logging
import threading as _threading
import time as _time

from fastapi import HTTPException

_log = _logging.getLogger(__name__)

_heavy_lock = _threading.Lock()
_building_lock = _threading.Lock()
_building: dict = {}
HEAVY_WAIT_S = 6.0
HEAVY_STALE_S = 24 * 3600


def _heavy(fn, lock=None):
    from database import BgSessionLocal
    with lock or _heavy_lock:
        bdb = BgSessionLocal()
        try:
            return fn(bdb)
        finally:
            bdb.close()


# One build at a time per summary: a slow showdown build no longer holds up
# the decided-soon lists (they used to share one lock).
_cache_locks: dict = {}


def _build_into(cache, key, build, max_size, done):
    with _building_lock:
        lock = _cache_locks.setdefault(id(cache), _threading.Lock())
    try:
        value = _heavy(build, lock)
        if len(cache) >= max_size and key not in cache:
            cache.clear()
        cache[key] = (value, _time.time())
    except Exception:  # the next request starts a new build
        _log.exception("heavy summary build failed for %s", key)
    finally:
        with _building_lock:
            _building.pop((id(cache), key), None)
        done.set()


def _cached_heavy(cache, key, ttl, build, max_size=256,
                  wait_s=None, stale_s=None):
    """Value for ``key`` from ``cache`` ({key: (value, built_at)}), building it
    with ``build(db)`` off the request when it is missing or older than ``ttl``."""
    wait_s = HEAVY_WAIT_S if wait_s is None else wait_s
    stale_s = HEAVY_STALE_S if stale_s is None else stale_s
    hit = cache.get(key)
    age = _time.time() - hit[1] if hit else None
    if hit and age < ttl:
        return hit[0]
    with _building_lock:
        done = _building.get((id(cache), key))
        if done is None:
            done = _threading.Event()
            _building[(id(cache), key)] = done
            _threading.Thread(target=_build_into, args=(cache, key, build, max_size, done),
                              daemon=True, name="heavy-summary").start()
    if hit and age < stale_s:
        return hit[0]
    done.wait(wait_s)
    hit = cache.get(key)
    if hit:
        return hit[0]
    raise HTTPException(
        status_code=503,
        detail="This summary is still being built. Try again in a minute.",
        headers={"Retry-After": "30"},
    )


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
