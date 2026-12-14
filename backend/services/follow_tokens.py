"""Signed links for "follow an expert by email" (2026-12).

Two kinds of link go out by email, and neither needs a database column:

  confirm      sent once when someone types their email under Follow. The
               follow row is only written when the link is opened, so an
               address typed by a stranger never gets the daily email.
               Valid for 3 days.
  unsubscribe  in the footer of every daily email. Stops every follow email
               for that address. Never expires, so old emails keep working.

A token is base64url(JSON payload) + "." + HMAC-SHA256 over it, keyed with
JWT_SECRET and bound to its purpose, so a confirm link cannot be replayed as
an unsubscribe link (or the other way round).
"""
import base64
import hashlib
import hmac
import json
import re
import time

CONFIRM_TTL_SECONDS = 3 * 24 * 3600

EMAIL_RE = re.compile(r"^[^@\s|]{1,64}@[^@\s|]{1,255}\.[^@\s|]{2,}$")


def _secret() -> bytes:
    from auth import JWT_SECRET
    return (JWT_SECRET or "dev-only-follow-secret").encode()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def clean_email(email) -> str | None:
    e = (email or "").strip().lower()
    return e if EMAIL_RE.match(e) else None


def _sign(payload: list) -> str:
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()[:40]
    return f"{body}.{sig}"


def _open(token: str, purpose: str):
    try:
        body, sig = (token or "").strip().split(".", 1)
        expected = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()[:40]
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_unb64(body))
        if payload[0] != purpose:
            return None
        return payload
    except Exception:
        return None


def make_confirm_token(email: str, forecaster_id: int, now: float | None = None) -> str:
    exp = int((now or time.time()) + CONFIRM_TTL_SECONDS)
    return _sign(["follow-confirm", email, int(forecaster_id), exp])


def read_confirm_token(token: str, now: float | None = None):
    """(email, forecaster_id) or None when forged, mangled or expired."""
    p = _open(token, "follow-confirm")
    if not p or len(p) != 4:
        return None
    _, email, fid, exp = p
    if int(exp) < int(now or time.time()):
        return None
    return email, int(fid)


def make_unsubscribe_token(email: str) -> str:
    return _sign(["follow-unsub", email])


def read_unsubscribe_token(token: str):
    """The email address, or None when forged or mangled."""
    p = _open(token, "follow-unsub")
    if not p or len(p) != 2:
        return None
    return p[1]
