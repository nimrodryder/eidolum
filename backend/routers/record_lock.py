"""GET /api/record/check/{prediction_id} — was this call edited after we locked it?

Recomputes the call's batch from the live predictions table and compares the
result with the stored seal (services/record_lock.py). Plain answers:

    status = "locked"     sealed, and nothing in its batch changed since
    status = "changed"    the call no longer matches what was locked
    status = "deleted"    the call was locked and has since been removed
    status = "not_yet"    the call is newer than the last sealed batch
    status = "unknown"    there is no call with this id
    status = "unavailable" the lock table does not exist yet
"""
import time as _time
from datetime import timedelta as _timedelta
from urllib.parse import urlparse as _urlparse

import base64
import json

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session

from database import get_db
from rate_limit import limiter
from services.record_lock import FINGERPRINT_COLUMNS, LOCK_TABLE, SELECT_CALLS_SQL, fingerprint, seal

router = APIRouter()

_cache: dict = {}
_CACHE_TTL = 600


def check_call(db: Session, prediction_id: int) -> dict:
    out = {"prediction_id": prediction_id}
    try:
        b = db.execute(sql_text(f"""
            SELECT batch_no, prev_seal, seal, locked_at, call_ids, fingerprints,
                   array_position(call_ids, CAST(:pid AS BIGINT)) AS pos
            FROM {LOCK_TABLE}
            WHERE from_id <= :pid AND to_id >= :pid
            LIMIT 1
        """), {"pid": prediction_id}).fetchone()
    except Exception as e:
        print(f"[RecordLock] unavailable: {e}")
        try:
            db.rollback()
        except Exception:
            pass
        return {**out, "status": "unavailable"}
    if b is None or b[6] is None:
        # Not in any sealed group: a call that is newer than the last seal, or no call at all.
        try:
            exists = db.execute(sql_text("SELECT 1 FROM predictions WHERE id = :pid"), {"pid": prediction_id}).fetchone()
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
            exists = True
        return {**out, "status": "not_yet" if exists else "unknown"}
    batch_no, prev_seal, stored, locked_at, _ids, blob, pos = b
    blob = bytes(blob)
    i = int(pos) - 1                       # array_position is 1-based
    locked_fp = blob[i * 32:(i + 1) * 32]
    row = db.execute(sql_text(
        SELECT_CALLS_SQL.format(upper="AND p.id <= :pid", limit="")
    ), {"after_id": prediction_id - 1, "pid": prediction_id}).fetchone()
    seal_ok = seal(prev_seal, blob) == stored
    if row is None:
        status = "deleted"
    elif not seal_ok:
        status = "changed"
    else:
        status = "locked" if fingerprint(row) == locked_fp else "changed"
    result = {
        **out,
        "status": status,
        "batch_no": int(batch_no),
        "locked_at": locked_at.isoformat() if locked_at else None,
        "fingerprint": locked_fp.hex(),
        "seal": stored,
    }
    if row is not None:
        result.update(_call_summary(db, prediction_id, locked_at))
    return result


def check_day(evaluation_date, prediction_date, window_days):
    """The day a call is due to be checked: its evaluation date, else said date + time frame."""
    if evaluation_date is not None:
        return evaluation_date
    if prediction_date is not None and window_days:
        return prediction_date + _timedelta(days=int(window_days))
    return None


def sealed_before_check_day(locked_at, due) -> bool | None:
    """True when the seal is older than the call's check day, so the call was on the
    sealed record before its result could be known. None when either date is missing."""
    if locked_at is None or due is None:
        return None
    return _naive(locked_at) < _naive(due)


def _naive(d):
    return d.replace(tzinfo=None) if getattr(d, "tzinfo", None) else d


def _call_summary(db: Session, prediction_id: int, locked_at) -> dict:
    """What the call is, in plain fields, for the public check page."""
    try:
        r = db.execute(sql_text("""
            SELECT p.ticker, p.direction, p.target_price, p.prediction_date, p.window_days,
                   p.evaluation_date, p.outcome, p.forecaster_id, f.name,
                   p.source_url, p.source_timestamp_seconds, p.video_timestamp_sec
            FROM predictions p LEFT JOIN forecasters f ON f.id = p.forecaster_id
            WHERE p.id = :pid
        """), {"pid": prediction_id}).fetchone()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        return {}
    if r is None:
        return {}
    due = check_day(r[5], r[3], r[4])
    call = {
        "ticker": r[0],
        "direction": r[1],
        "target_price": float(r[2]) if r[2] is not None else None,
        "prediction_date": r[3].isoformat() if r[3] else None,
        "window_days": r[4],
        "outcome": r[6],
        "forecaster_id": r[7],
        "forecaster_name": r[8],
        # Where it was said, so the page can show the video at the right second.
        "source_url": r[9],
        "source_timestamp_seconds": r[10],
        "video_timestamp_sec": r[11],
    }
    out = {
        "check_day": due.isoformat() if due else None,
        "sealed_before_check_day": sealed_before_check_day(locked_at, due),
        "call": call,
        "fingerprint_recomputable": True,
    }
    if not is_public_social_call(r[9]):
        # Wall St calls come from feeds licensed for personal use: their target and
        # source link stay off this public route. The seal, the group file and this
        # call's fingerprint still check; only the single-call recompute can't.
        call["target_price"] = None
        call["source_url"] = None
        call["withheld"] = list(WITHHELD_FIELDS)
        out["fingerprint_recomputable"] = False
        out["fingerprint_note"] = WITHHELD_NOTE
    return out


# Calls said in public on YouTube or X keep their link and target on the check route.
_SOCIAL_HOSTS = ("youtube.com", "youtu.be", "x.com", "twitter.com")
WITHHELD_FIELDS = ("target_price", "source_url")
WITHHELD_NOTE = (
    "This call's target and source are not published here, so its fingerprint can't be "
    "recomputed from this answer. The group's seal, and this fingerprint's place in the "
    "group, can still be checked."
)


def is_public_social_call(source_url) -> bool:
    """True for a call whose source is a public YouTube video or X post."""
    if not source_url:
        return False
    try:
        host = (_urlparse(str(source_url).strip()).hostname or "").lower()
    except ValueError:
        return False
    return any(host == h or host.endswith("." + h) for h in _SOCIAL_HOSTS)


@router.get("/record/check/{prediction_id}")
@limiter.limit("30/minute")
def get_record_check(request: Request, prediction_id: int, db: Session = Depends(get_db)):
    hit = _cache.get(prediction_id)
    if hit and (_time.time() - hit[1]) < _CACHE_TTL:
        return hit[0]
    result = check_call(db, prediction_id)
    _cache[prediction_id] = (result, _time.time())
    return result


@router.get("/record/proof/{batch_no}.ots")
@limiter.limit("30/minute")
def get_record_proof(request: Request, batch_no: int, db: Session = Depends(get_db)):
    """OpenTimestamps proof for a batch seal. Verify with:
    ots upgrade proof.ots && ots verify -d <seal> proof.ots"""
    from services.opentimestamps import ots_file
    try:
        row = db.execute(sql_text(
            f"SELECT seal, anchor FROM {LOCK_TABLE} WHERE batch_no = :b"
        ), {"b": batch_no}).fetchone()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        row = None
    if not row or not row[1]:
        raise HTTPException(status_code=404, detail="No proof for this batch yet")
    receipts = json.loads(row[1])
    receipt = base64.b64decode(next(iter(receipts.values())))
    return Response(
        content=ots_file(bytes.fromhex(row[0]), receipt),
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="eidolum-batch-{batch_no}.ots"'},
    )


@router.get("/record/group/{batch_no}.json")
@limiter.limit("10/minute")
def get_record_group(request: Request, batch_no: int, db: Session = Depends(get_db)):
    """One sealed group in full: its call ids and their fingerprints, the previous
    seal and its own seal. With it anyone can recompute the seal without us
    (SHA-256 of prev_seal + newline + the fingerprints in order) and compare it
    with the public timestamp from /record/proof/{batch_no}.ots."""
    try:
        r = db.execute(sql_text(
            f"SELECT batch_no, from_id, to_id, n_calls, locked_at, prev_seal, seal, call_ids, fingerprints "
            f"FROM {LOCK_TABLE} WHERE batch_no = :b"
        ), {"b": batch_no}).fetchone()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        r = None
    if not r:
        raise HTTPException(status_code=404, detail="No such sealed group")
    blob = bytes(r[8])
    ids = list(r[7])
    return {
        "batch_no": int(r[0]),
        "from_id": int(r[1]),
        "to_id": int(r[2]),
        "n_calls": int(r[3]),
        "locked_at": r[4].isoformat() if r[4] else None,
        "prev_seal": r[5],
        "seal": r[6],
        "fingerprint_columns": list(FINGERPRINT_COLUMNS),
        "how": (
            "fingerprint = SHA-256 of the call's fields joined by '|' in fingerprint_columns order "
            "(ticker upper-case, target as a number, date in ISO form, empty for a missing value). "
            "seal = SHA-256 of prev_seal (or 'eidolum-record-lock-v1' for the first group), a newline, "
            "then every fingerprint's 32 raw bytes in id order."
        ),
        "calls": [[int(i), blob[k * 32:(k + 1) * 32].hex()] for k, i in enumerate(ids)],
    }


# ── Site-facing summary + per-call labels ──────────────────────────────────
# /record/status feeds the public /record page; /record/labels feeds the
# small "Locked" / "Corrected" tag next to each call. Both read the lock
# table's 150-odd rows plus the daily verification summary
# (services/record_verify.py); neither touches the predictions table.

_summary_cache: dict = {}
_SUMMARY_TTL = 600


def _summary(db: Session) -> dict:
    hit = _summary_cache.get("s")
    if hit and (_time.time() - hit[1]) < _SUMMARY_TTL:
        return hit[0]
    from services.record_corrections import CORRECTIONS, explained_calls
    from services.record_verify import load_verification
    out = {"available": False}
    try:
        r = db.execute(sql_text(f"""
            SELECT COUNT(*), COALESCE(SUM(n_calls), 0), MIN(from_id), MAX(to_id),
                   MIN(locked_at), MAX(locked_at),
                   COUNT(anchor), MIN(batch_no) FILTER (WHERE anchor IS NOT NULL)
            FROM {LOCK_TABLE}
        """)).fetchone()
    except Exception as e:
        print(f"[RecordLock] status unavailable: {e}")
        try:
            db.rollback()
        except Exception:
            pass
        r = None
    if r is not None and r[0]:
        ver = load_verification(db) or {}
        changed = [int(i) for i in ver.get("changed_ids") or []]
        deleted = [int(i) for i in ver.get("deleted_ids") or []]
        out = {
            "available": True,
            "batches": int(r[0]),
            "calls_locked": int(r[1]),
            "from_id": int(r[2]),
            "locked_through_id": int(r[3]),
            "first_locked_at": r[4].isoformat() if r[4] else None,
            "last_locked_at": r[5].isoformat() if r[5] else None,
            "batches_stamped": int(r[6]),
            "first_stamped_batch": int(r[7]) if r[7] is not None else None,
            "verified_at": ver.get("verified_at"),
            "changed": len(changed),
            "deleted": len(deleted),
            "broken_batches": ver.get("broken_batches") or [],
            "corrections": CORRECTIONS,
            "explained": explained_calls(),
            "_changed": set(changed),
            "_deleted": set(deleted),
        }
        try:
            groups = db.execute(sql_text(
                f"SELECT batch_no, from_id, to_id, n_calls, locked_at FROM {LOCK_TABLE} ORDER BY batch_no"
            )).fetchall()
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
            groups = []
        out["groups"] = [
            {"batch_no": int(g[0]), "from_id": int(g[1]), "to_id": int(g[2]), "n_calls": int(g[3]),
             "locked_at": g[4].isoformat() if g[4] else None}
            for g in groups
        ]
        out["_group_rows"] = [(int(g[1]), int(g[2]), g[4]) for g in groups]
    _summary_cache["s"] = (out, _time.time())
    return out


@router.get("/record/status")
@limiter.limit("60/minute")
def get_record_status(request: Request, db: Session = Depends(get_db)):
    """How much of the record is locked, when, and what changed after."""
    s = _summary(db)
    return {k: v for k, v in s.items() if not k.startswith("_")}


def label_for(s: dict, pid: int) -> str | None:
    """'locked', 'corrected' (changed or removed after locking) or None (not locked yet)."""
    if not s.get("available") or pid < s["from_id"] or pid > s["locked_through_id"]:
        return None
    if pid in s["_changed"] or pid in s["_deleted"]:
        return "corrected"
    return "locked"


@router.get("/record/labels")
@limiter.limit("120/minute")
def get_record_labels(request: Request, ids: str = "", db: Session = Depends(get_db)):
    """?ids=1,2,3 (up to 200) -> {"1": "locked", "2": "corrected"}; ids not locked yet are left out."""
    s = _summary(db)
    out = {}
    for part in ids.split(",")[:200]:
        part = part.strip()
        if not part.isdigit():
            continue
        lab = label_for(s, int(part))
        if lab:
            out[part] = lab
    return {"labels": out, "seals": seals_for(db, s, [int(k) for k in out]), "verified_at": s.get("verified_at")}


def sealed_at_for(s: dict, pid: int):
    """When the group holding this call was sealed (None if not sealed yet)."""
    for lo, hi, at in s.get("_group_rows") or []:
        if lo <= pid <= hi:
            return at
    return None


def seals_for(db: Session, s: dict, pids: list[int]) -> dict:
    """{id: {"sealed_at", "before_check_day"}} for sealed calls, so a page can say
    "Sealed 13 Dec, before its check day" or "Sealed 9 Dec 2026, after its result"."""
    if not pids:
        return {}
    due = {}
    try:
        for r in db.execute(sql_text(
            "SELECT id, evaluation_date, prediction_date, window_days FROM predictions WHERE id = ANY(:ids)"
        ), {"ids": pids}).fetchall():
            due[int(r[0])] = check_day(r[1], r[2], r[3])
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
    out = {}
    for pid in pids:
        at = sealed_at_for(s, pid)
        if at is None:
            continue
        out[str(pid)] = {
            "sealed_at": at.isoformat(),
            "before_check_day": sealed_before_check_day(at, due.get(pid)),
        }
    return out
