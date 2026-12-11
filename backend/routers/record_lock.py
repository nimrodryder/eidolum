"""GET /api/record/check/{prediction_id} — was this call edited after we locked it?

Recomputes the call's batch from the live predictions table and compares the
result with the stored seal (services/record_lock.py). Plain answers:

    status = "locked"     sealed, and nothing in its batch changed since
    status = "changed"    the call no longer matches what was locked
    status = "deleted"    the call was locked and has since been removed
    status = "not_yet"    the call is newer than the last sealed batch
    status = "unavailable" the lock table does not exist yet
"""
import time as _time

import base64
import json

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session

from database import get_db
from rate_limit import limiter
from services.record_lock import LOCK_TABLE, SELECT_CALLS_SQL, fingerprint, seal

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
        return {**out, "status": "not_yet"}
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
    return {
        **out,
        "status": status,
        "batch_no": int(batch_no),
        "locked_at": locked_at.isoformat() if locked_at else None,
        "fingerprint": locked_fp.hex(),
        "seal": stored,
    }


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
    return {"labels": out, "verified_at": s.get("verified_at")}
