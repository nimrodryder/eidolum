"""GET /api/quality/weekly-sample — last week's fixed random sample of new calls.

Read only. Used by the weekly quality check (a reader labels the sample and
reports how many are real forecasts). See services/quality_sample.py.

    ?end=YYYY-MM-DD   window = the 7 days before this date (UTC); default =
                      the most recent Sunday
    ?part=items       the calls only, no verdict: label these first (blind)
    ?part=key         which calls the judge kept or hid: read after labelling
    ?part=all         both (default)
"""
import time as _time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from database import get_db
from rate_limit import limiter
from services.quality_sample import build_sample, parse_end

router = APIRouter()

_cache: dict = {}
_CACHE_TTL = 600


@router.get("/quality/weekly-sample")
@limiter.limit("10/minute")
def get_weekly_sample(request: Request, end: str | None = Query(None),
                      part: str = Query("all", pattern="^(items|key|all)$"),
                      db: Session = Depends(get_db)):
    try:
        end_d = parse_end(end)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    hit = _cache.get(end_d)
    if hit and (_time.time() - hit[1]) < _CACHE_TTL:
        sample = hit[0]
    else:
        sample = build_sample(db, end_d)
        _cache[end_d] = (sample, _time.time())
    if part == "items":
        return {k: v for k, v in sample.items() if k != "key"}
    if part == "key":
        return {k: v for k, v in sample.items() if k != "items"}
    return sample
