from datetime import datetime
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session
from database import get_db
from models import Prediction, Forecaster
from utils import append_youtube_timestamp
from services.prediction_visibility import visible_clause
from rate_limit import limiter
from utils.list_depth import list_max_rows, page_within_depth

router = APIRouter()

# Both feeds use the one site-wide visibility rule (visible_clause): every
# hide flag (hedged, reported speech, ambiguous symbol, weak basket, holding
# disclosure, no claim, no gradeable claim, duplicate copy, YouTube without a
# second) plus insider/congress rows. Until 2026-12-25 these two feeds applied
# only four of them.


@router.get("/predictions/today")
@limiter.limit("60/minute")
def get_today_predictions(request: Request, db: Session = Depends(get_db)):
    """Get today's newest predictions for the Live Activity feed."""
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)

    predictions = (
        db.query(Prediction)
        .filter(Prediction.prediction_date >= today_start)
        .filter(visible_clause())
        .order_by(Prediction.prediction_date.desc())
        .limit(5)
        .all()
    )

    # If no predictions today, show the 5 most recent overall
    if not predictions:
        predictions = (
            db.query(Prediction)
            .filter(visible_clause())
            .order_by(Prediction.prediction_date.desc())
            .limit(5)
            .all()
        )

    results = []
    for p in predictions:
        forecaster = db.query(Forecaster).filter(Forecaster.id == p.forecaster_id).first()
        results.append({
            "id": p.id,
            "ticker": p.ticker,
            "direction": p.direction,
            "context": p.context,
            "source_url": append_youtube_timestamp(p.source_url, p.source_type, p.source_timestamp_seconds, p.video_timestamp_sec),
            "archive_url": p.archive_url,
            "prediction_date": p.prediction_date.isoformat() if p.prediction_date else None,
            "forecaster_name": forecaster.name if forecaster else "Unknown",
            "forecaster_id": p.forecaster_id,
            "outcome": p.outcome,
            "source_type": p.source_type,
            "verified_by": p.verified_by,
        })

    return results


@router.get("/predictions/recent")
@limiter.limit("60/minute")
def get_recent_predictions(
    request: Request,
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=50),
    ticker: str = Query(None),
    direction: str = Query(None),
    db: Session = Depends(get_db),
):
    """Get all recent predictions, paginated, newest first.

    Only the newest PUBLIC_LIST_MAX_ROWS rows can be paged through (see
    utils/list_depth.py); older calls stay on each expert's and stock's page."""
    query = db.query(Prediction).filter(visible_clause())

    if ticker:
        query = query.filter(Prediction.ticker == ticker.upper())
    if direction and direction in ("bullish", "bearish"):
        query = query.filter(Prediction.direction == direction)

    total = query.count()
    max_rows = list_max_rows()
    reachable = min(total, max_rows) if max_rows else total
    total_pages = (reachable + per_page - 1) // per_page if reachable > 0 else 0
    if not page_within_depth(page, per_page, max_rows):
        return {"predictions": [], "total": total, "page": page,
                "per_page": per_page, "total_pages": total_pages}
    offset = (page - 1) * per_page

    predictions = (
        query
        .order_by(Prediction.prediction_date.desc())
        .offset(offset)
        .limit(per_page)
        .all()
    )

    results = []
    for p in predictions:
        forecaster = db.query(Forecaster).filter(Forecaster.id == p.forecaster_id).first()
        results.append({
            "id": p.id,
            "ticker": p.ticker,
            "direction": p.direction,
            "context": p.context,
            "source_url": append_youtube_timestamp(p.source_url, p.source_type, p.source_timestamp_seconds, p.video_timestamp_sec),
            "archive_url": p.archive_url,
            "prediction_date": p.prediction_date.isoformat() if p.prediction_date else None,
            "forecaster_name": forecaster.name if forecaster else "Unknown",
            "forecaster_id": p.forecaster_id,
            "outcome": p.outcome,
            "target_price": p.target_price,
            "window_days": p.window_days,
            "source_type": p.source_type,
            "verified_by": p.verified_by,
        })

    return {
        "predictions": results,
        "total": total,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    }
