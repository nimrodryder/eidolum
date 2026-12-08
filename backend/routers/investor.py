"""Public side of the investor email: the live scorecard and the sign-up.

GET  /api/investor/scorecard    every published portfolio vs the S&P 500
                                (stock names only once a portfolio is closed)
POST /api/investor/subscribe    opt in to the weekly email
POST /api/investor/unsubscribe  opt out with the token from the email footer

Admin actions (build / publish / preview / send) live in routers/admin.py.
Until migration 0027 has run, the scorecard answers {"ready": false} and the
sign-up answers 503 — nothing here raises on a missing table.
"""
import re
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session

from database import get_db
from jobs import investor_picks_job as picks_job
from jobs.investor_email import BACKTEST
from rate_limit import limiter

router = APIRouter()

_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
_CACHE_TTL = 300
_cache = {"at": 0.0, "value": None}


def _public_scorecard(db: Session) -> dict:
    # email-first: the current portfolio's stock names go to subscribers only
    sc = picks_job.hide_open_picks(picks_job.scorecard(db))
    sc["backtest"] = BACKTEST
    sc["rebuild_every_days"] = picks_job.REBUILD_EVERY_DAYS
    return sc


@router.get("/investor/scorecard")
@limiter.limit("60/minute")
def investor_scorecard(request: Request, db: Session = Depends(get_db)):
    now = time.time()
    if _cache["value"] is not None and now - _cache["at"] < _CACHE_TTL:
        return _cache["value"]
    try:
        value = _public_scorecard(db)
    except Exception as e:
        print(f"[investor] scorecard failed: {e}")
        try: db.rollback()
        except Exception: pass
        return {"ready": False, "live": False, "periods": [], "backtest": BACKTEST}
    _cache.update(at=now, value=value)
    return value


def invalidate_scorecard_cache():
    _cache.update(at=0.0, value=None)


class SubscribeRequest(BaseModel):
    email: str


class UnsubscribeRequest(BaseModel):
    token: str


@router.post("/investor/subscribe")
@limiter.limit("5/minute")
def investor_subscribe(request: Request, req: SubscribeRequest, db: Session = Depends(get_db)):
    email = (req.email or "").strip().lower()
    if not _EMAIL_RE.match(email):
        raise HTTPException(status_code=422, detail="Please enter a valid email address.")
    if not picks_job.tables_ready(db):
        raise HTTPException(status_code=503, detail="Sign-up is not open yet.")
    row = db.execute(sql_text(
        "SELECT id, unsubscribed_at FROM investor_email_subscribers WHERE email = :e"),
        {"e": email}).first()
    if row:
        if row[1] is not None:
            db.execute(sql_text(
                "UPDATE investor_email_subscribers SET unsubscribed_at = NULL, subscribed_at = NOW() "
                "WHERE id = :id"), {"id": row[0]})
            db.commit()
    else:
        db.execute(sql_text(
            "INSERT INTO investor_email_subscribers (email, token) VALUES (:e, :t) "
            "ON CONFLICT (email) DO NOTHING"), {"e": email, "t": secrets.token_urlsafe(24)})
        db.commit()
    # Same answer whether or not the address was already on the list, so the
    # endpoint cannot be used to test who is subscribed.
    return {"status": "subscribed"}


@router.post("/investor/unsubscribe")
@limiter.limit("10/minute")
def investor_unsubscribe(request: Request, req: UnsubscribeRequest, db: Session = Depends(get_db)):
    token = (req.token or "").strip()
    if token and picks_job.tables_ready(db):
        db.execute(sql_text(
            "UPDATE investor_email_subscribers SET unsubscribed_at = NOW() "
            "WHERE token = :t AND unsubscribed_at IS NULL"), {"t": token})
        db.commit()
    return {"status": "unsubscribed"}
