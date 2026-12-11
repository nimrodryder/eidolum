"""Database side of the free-source collectors.

Only used with a database URL (dry-run reads, --live writes). Rows are
written the same way the X collector writes them (one pending price call
per ticker, entry price filled later by the evaluator), with their own
source_type / verified_by so they can be told apart, filtered or removed.

No new tables or columns: which feeds and accounts are followed lives in
local state files, like the X scout.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone

BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

SOURCES = {
    # source -> (source_type, verified_by, forecaster platform, default horizon)
    # A newsletter thesis with no stated timeframe is given a year; a short
    # post gets the same 90 days as an X post.
    "newsletter": ("newsletter", "newsletter_scout", "newsletter", 365),
    "bluesky": ("bluesky", "bluesky_scout", "bluesky", 90),
}
MAX_DB_BYTES = 40 * 1024 ** 3            # scraper rule: stop ingesting at 40 GB
MAX_HORIZON_DAYS = 1825


def _models():
    if BACKEND not in sys.path:
        sys.path.insert(0, BACKEND)
    import models
    return models


def db_session(url: str | None = None):
    """Session that survives long idle gaps while the model is thinking."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    url = url or os.environ.get("DATABASE_PUBLIC_URL") or ""
    if not url:
        raise SystemExit("set DATABASE_PUBLIC_URL")
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    args = {}
    if url.startswith("postgresql"):
        args = {"connect_timeout": 30, "keepalives": 1, "keepalives_idle": 30,
                "keepalives_interval": 10, "keepalives_count": 5}
    eng = create_engine(url, pool_pre_ping=True, pool_recycle=300, connect_args=args)
    return sessionmaker(bind=eng)()


def naive_utc(d: datetime) -> datetime:
    return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d


def db_size_ok(db) -> bool:
    from sqlalchemy import text
    try:
        size = db.execute(text("SELECT pg_database_size(current_database())")).scalar()
        return int(size or 0) < MAX_DB_BYTES
    except Exception:
        db.rollback()
        return True          # not Postgres (tests); nothing to guard


def ticker_known(db, ticker: str, crypto: set[str]) -> bool:
    """A ticker the site already knows: in the sector table, or already
    carrying predictions, or a listed major coin. Unknown symbols are
    dropped, so a misread company name can never create a new ticker."""
    from sqlalchemy import text
    if ticker in crypto:
        return True
    for sql in ("SELECT 1 FROM ticker_sectors WHERE ticker = :t LIMIT 1",
                "SELECT 1 FROM predictions WHERE ticker = :t LIMIT 1"):
        try:
            if db.execute(text(sql), {"t": ticker}).first():
                return True
        except Exception:
            db.rollback()
    return False


# Profiles a named person may already have from the other creator collectors.
CREATOR_PLATFORMS = ("youtube", "x", "newsletter", "bluesky")


def find_forecaster(db, *, channel_id: str, handle: str, link_id: int | None = None,
                    person_name: str | None = None):
    """The profile to file a prediction under, or None when one must be
    created. Order: explicit link from the seed file, this source's own
    profile, then (only when `person_name` is given, i.e. the seed is marked
    as a named person) the one creator profile with exactly that name, so a
    person who is already followed on YouTube or X does not get a second
    profile. Two or more profiles with that name are never guessed between."""
    Forecaster = _models().Forecaster
    if link_id:
        return db.get(Forecaster, int(link_id))
    f = db.query(Forecaster).filter(Forecaster.channel_id == channel_id).first()
    f = f or db.query(Forecaster).filter(Forecaster.handle == handle).first()
    if f is None and person_name:
        from sqlalchemy import func
        same = (db.query(Forecaster)
                .filter(func.lower(Forecaster.name) == person_name.strip().lower(),
                        Forecaster.platform.in_(CREATOR_PLATFORMS)).limit(2).all())
        if len(same) == 1:
            f = same[0]
    return f


def create_forecaster(db, *, name: str, handle: str, channel_id: str,
                      platform: str, channel_url: str):
    Forecaster = _models().Forecaster
    base, n = handle[:40], 0
    while db.query(Forecaster).filter(Forecaster.handle == handle).first() is not None:
        n += 1
        handle = f"{base}{n}"
    f = Forecaster(name=name[:50], handle=handle, channel_id=channel_id,
                   platform=platform, channel_url=channel_url)
    db.add(f)
    db.flush()
    return f


def platform_id(source: str, key: str, ticker: str) -> str:
    prefix = {"newsletter": "nl", "bluesky": "bsky"}[source]
    return f"{prefix}_{key}_{ticker}"


def exists(db, source: str, key: str, ticker: str, forecaster_id: int | None,
           direction: str, when: datetime) -> str:
    """'' when the call is new, else why it is a duplicate."""
    from sqlalchemy import text
    if db.execute(text("SELECT 1 FROM predictions WHERE source_platform_id = :s LIMIT 1"),
                  {"s": platform_id(source, key, ticker)}).first():
        return "same_post"
    if forecaster_id is not None:
        when = naive_utc(when)
        if db.execute(text(
                "SELECT 1 FROM predictions WHERE ticker = :t AND forecaster_id = :f "
                "AND direction = :d AND prediction_date BETWEEN :a AND :b LIMIT 1"),
                {"t": ticker, "f": forecaster_id, "d": direction,
                 "a": when - timedelta(hours=24), "b": when + timedelta(hours=24)}).first():
            return "same_call_within_a_day"
    return ""


def insert_prediction(db, *, source: str, forecaster_id: int, pred: dict, doc: dict) -> None:
    """Add one accepted prediction (not committed here)."""
    Prediction = _models().Prediction
    source_type, verified_by, _, default_horizon = SOURCES[source]
    when = naive_utc(doc["published"])
    window = min(int(pred.get("horizon_days") or default_horizon), MAX_HORIZON_DAYS)
    label = (doc.get("author") or "").strip()
    title = (doc.get("title") or "").strip()
    db.add(Prediction(
        forecaster_id=forecaster_id, ticker=pred["ticker"], direction=pred["direction"],
        prediction_date=when, evaluation_date=when + timedelta(days=window),
        window_days=window, target_price=pred.get("target_price"),
        source_url=doc["url"], archive_url=None,
        source_type=source_type, source_platform_id=platform_id(source, doc["key"], pred["ticker"]),
        source_title=title[:300] or None,
        # Only the short quote is kept, never the article.
        context=(f"{label}: {title}" if title else label)[:500],
        exact_quote=pred["quote"], source_verbatim_quote=pred["quote"],
        outcome="pending", verified_by=verified_by,
        prediction_type="price_target", confidence_tier=1.0,
    ))


def forget(db, *, forecaster_id: int, commit: bool) -> int:
    """An author asked to be left out: blank the stored quotes and hide the
    rows that came from these collectors. Rows are hidden, not deleted, as
    everywhere else in the pipeline. Returns the number of rows affected
    (counted only, unless commit)."""
    from sqlalchemy import text
    types = [v[0] for v in SOURCES.values()]
    where = ("forecaster_id = :f AND source_type IN ("
             + ", ".join(f"'{t}'" for t in types) + ")")
    n = db.execute(text(f"SELECT COUNT(*) FROM predictions WHERE {where}"),
                   {"f": forecaster_id}).scalar() or 0
    if commit and n:
        db.execute(text(
            f"UPDATE predictions SET exact_quote = NULL, source_verbatim_quote = NULL, "
            f"context = NULL, quote_context = NULL, source_title = NULL, "
            f"is_no_gradeable_claim = TRUE, "
            f"outcome = CASE WHEN outcome IN ('hit','correct','near','miss','incorrect','pending') "
            f"THEN 'unresolved' ELSE outcome END "
            f"WHERE {where}"), {"f": forecaster_id})
        db.commit()
    return int(n)
