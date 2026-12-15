"""Follow an expert with just an email address (2026-12).

POST /api/follow-email/start        {email, forecaster_id}
     Sends ONE confirmation email. Nothing is stored until the link in it
     is opened, so typing someone else's address never signs them up.
     Same answer whether or not the address already follows, so the endpoint
     cannot be used to find out who follows whom.
POST /api/follow-email/confirm      {token}
     Writes the follow (analyst_subscriptions, email only).
POST /api/follow-email/unsubscribe  {token} or ?token=
     Stops every follow email for that address: removes its email-only
     follows and the follows of an account with that email. Also the target
     of the List-Unsubscribe-Post one-click header.

Signed-in users keep using POST /api/analysts/{name}/subscribe (account email).
"""
import os

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import get_db
from jobs.follow_digest import FROM_EMAIL, FROM_NAME, NOT_ADVICE, SITE_URL, emails_enabled
from models import AnalystSubscription, Forecaster, User
from rate_limit import limiter
from services.follow_tokens import (
    clean_email, make_confirm_token, read_confirm_token, read_unsubscribe_token,
)

router = APIRouter()

MAX_EMAIL_FOLLOWS = 50


def _confirm_email(email: str, forecaster: Forecaster) -> dict:
    import html as _html
    link = f"{SITE_URL}/follow?confirm={make_confirm_token(email, forecaster.id)}"
    name = _html.escape(forecaster.name)
    html = (
        '<!doctype html><html><body style="margin:0;background:#fff">'
        '<div style="max-width:520px;margin:0 auto;padding:24px 20px;'
        'font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#111">'
        f'<p style="font-size:16px;margin:0 0 14px">Confirm that you want to follow <b>{name}</b> on Eidolum.</p>'
        f'<p style="margin:0 0 18px"><a href="{_html.escape(link)}" style="display:inline-block;'
        'background:#0f766e;color:#fff;text-decoration:none;padding:10px 18px;border-radius:8px;'
        'font-weight:600">Yes, follow</a></p>'
        '<p style="font-size:14px;margin:0 0 14px;color:#333">You will get one short email on days when '
        f'{name} makes a new call or one of their calls gets checked. Never more than one a day.</p>'
        '<p style="font-size:12px;color:#666;margin:0">Did not ask for this? Ignore this email and '
        f'nothing happens. {_html.escape(NOT_ADVICE)}</p>'
        '</div></body></html>')
    text = (f"Confirm that you want to follow {forecaster.name} on Eidolum:\n{link}\n\n"
            "One short email on days with news, never more than one a day.\n"
            "Did not ask for this? Ignore this email and nothing happens.\n")
    return {"subject": f"Confirm: follow {forecaster.name}", "html": html, "text": text}


def _send_confirm(email: str, forecaster: Forecaster) -> None:
    import resend
    resend.api_key = os.getenv("RESEND_API_KEY", "")
    if not resend.api_key:
        raise RuntimeError("RESEND_API_KEY is not set")
    msg = _confirm_email(email, forecaster)
    resend.Emails.send({"from": f"{FROM_NAME} <{FROM_EMAIL}>", "to": [email], **msg})


@router.post("/follow-email/start")
@limiter.limit("3/minute")
def follow_start(request: Request, email: str = Body(...), forecaster_id: int = Body(...),
                 db: Session = Depends(get_db)):
    if not emails_enabled():
        raise HTTPException(status_code=503, detail="Email follow is paused right now.")
    clean = clean_email(email)
    if not clean:
        raise HTTPException(status_code=422, detail="Please enter a valid email address.")
    f = db.query(Forecaster).filter(Forecaster.id == forecaster_id).first()
    if not f:
        raise HTTPException(status_code=404, detail="Expert not found")
    already = db.query(AnalystSubscription.id).filter(
        AnalystSubscription.email == clean,
        func.lower(AnalystSubscription.forecaster_name) == f.name.lower(),
    ).first()
    if not already:
        try:
            _send_confirm(clean, f)
        except Exception as e:
            print(f"[follow_email] confirm send failed: {type(e).__name__}: {e}")
            raise HTTPException(status_code=503, detail="Could not send the email. Please try again later.")
    return {"status": "check_inbox"}


@router.post("/follow-email/confirm")
@limiter.limit("20/minute")
def follow_confirm(request: Request, token: str = Body(..., embed=True), db: Session = Depends(get_db)):
    got = read_confirm_token(token)
    if not got:
        raise HTTPException(status_code=400, detail="This link is invalid or has expired. Click Follow again.")
    email, fid = got
    f = db.query(Forecaster).filter(Forecaster.id == fid).first()
    if not f:
        raise HTTPException(status_code=404, detail="Expert not found")
    exists = db.query(AnalystSubscription.id).filter(
        AnalystSubscription.email == email,
        func.lower(AnalystSubscription.forecaster_name) == f.name.lower(),
    ).first()
    if not exists:
        if db.query(AnalystSubscription).filter(AnalystSubscription.email == email,
                                                AnalystSubscription.user_id.is_(None)).count() >= MAX_EMAIL_FOLLOWS:
            raise HTTPException(status_code=409, detail=f"You can follow up to {MAX_EMAIL_FOLLOWS} experts.")
        db.add(AnalystSubscription(email=email, forecaster_name=f.name))
        db.commit()
    return {"status": "following", "forecaster_id": f.id, "forecaster_name": f.name}


def _unsubscribe(db: Session, email: str) -> int:
    removed = db.query(AnalystSubscription).filter(
        func.lower(AnalystSubscription.email) == email).delete(synchronize_session=False)
    uids = [u.id for u in db.query(User.id).filter(func.lower(User.email) == email).all()]
    if uids:
        removed += db.query(AnalystSubscription).filter(
            AnalystSubscription.user_id.in_(uids)).delete(synchronize_session=False)
    db.commit()
    return removed


@router.post("/follow-email/unsubscribe")
@limiter.limit("30/minute")
async def follow_unsubscribe(request: Request, db: Session = Depends(get_db)):
    token = request.query_params.get("token")
    if not token:
        try:
            body = await request.json()
            token = (body or {}).get("token")
        except Exception:
            token = None
    email = read_unsubscribe_token(token or "")
    if not email:
        raise HTTPException(status_code=400, detail="This unsubscribe link is invalid.")
    _unsubscribe(db, email)
    return {"status": "unsubscribed"}
