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
