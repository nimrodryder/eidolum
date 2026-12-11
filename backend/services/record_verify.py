"""Daily re-check of the whole locked record (2026-12).

Walks every sealed batch in order and answers three questions:

* does each batch's seal still match its stored fingerprints, and does it
  chain to the batch before it? (``broken_batches``)
* which locked calls no longer match what was locked? (``changed_ids``)
* which locked calls are gone? (``deleted_ids``)

Only fingerprinted fields count (who, stock, up/down, target, date, horizon,
source link), so outcomes and scores filling in later are not changes.

The result is a small JSON summary that the site reads to show "Locked" or
"Corrected" next to each call, and the counts on the /record page. It is kept
in the existing ``homepage_data_cache`` key/value table under its own id, so
no new table (and no prod DDL) is needed. The homepage reads only id = 1.
"""
from __future__ import annotations

import json
import time

from sqlalchemy import text as sql_text

from services.record_lock import GENESIS, LOCK_TABLE, SELECT_CALLS_SQL, fingerprint, seal

# Row id inside homepage_data_cache (id 1 = homepage payload).
VERIFY_CACHE_ID = 28


def verify_record(db, batches_per_query: int = 10) -> dict:
    """Recheck every sealed batch against the live predictions table."""
    t0 = time.time()
    changed: list[int] = []
    deleted: list[int] = []
    broken: list[int] = []
    n_batches = n_calls = 0
    locked_through = 0
    first_locked_at = last_locked_at = None
    prev_seal = GENESIS
    after_batch = 0
    while True:
        rows = db.execute(sql_text(f"""
            SELECT batch_no, from_id, to_id, prev_seal, seal, call_ids, fingerprints, locked_at
            FROM {LOCK_TABLE}
            WHERE batch_no > :b
            ORDER BY batch_no
            LIMIT :n
        """), {"b": after_batch, "n": batches_per_query}).fetchall()
        if not rows:
            break
        for batch_no, from_id, to_id, stored_prev, stored_seal, call_ids, blob, locked_at in rows:
            blob = bytes(blob)
            if stored_prev != prev_seal or seal(stored_prev, blob) != stored_seal:
                broken.append(int(batch_no))
            prev_seal = stored_seal
            live = {
                int(r[0]): fingerprint(r)
                for r in db.execute(sql_text(
                    SELECT_CALLS_SQL.format(upper="AND p.id <= :to_id", limit="")
                ), {"after_id": int(from_id) - 1, "to_id": int(to_id)}).fetchall()
            }
            for i, cid in enumerate(call_ids):
                cid = int(cid)
                fp = live.get(cid)
                if fp is None:
                    deleted.append(cid)
                elif fp != blob[i * 32:(i + 1) * 32]:
                    changed.append(cid)
            n_batches += 1
            n_calls += len(call_ids)
            locked_through = max(locked_through, int(to_id))
            if locked_at is not None:
                first_locked_at = first_locked_at or locked_at
                last_locked_at = locked_at
            after_batch = int(batch_no)
    return {
        "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "batches": n_batches,
        "calls_locked": n_calls,
        "locked_through_id": locked_through,
        "first_locked_at": first_locked_at.isoformat() if first_locked_at else None,
        "last_locked_at": last_locked_at.isoformat() if last_locked_at else None,
        "broken_batches": broken,
        "changed_ids": changed,
        "deleted_ids": deleted,
        "ms": int((time.time() - t0) * 1000),
    }


def save_verification(db, result: dict) -> None:
    db.execute(sql_text("""
        INSERT INTO homepage_data_cache (id, payload, refreshed_at)
        VALUES (:id, CAST(:payload AS jsonb), NOW())
        ON CONFLICT (id) DO UPDATE SET payload = EXCLUDED.payload, refreshed_at = NOW()
    """), {"id": VERIFY_CACHE_ID, "payload": json.dumps(result)})
    db.commit()


def load_verification(db) -> dict | None:
    try:
        row = db.execute(sql_text(
            "SELECT payload FROM homepage_data_cache WHERE id = :id"
        ), {"id": VERIFY_CACHE_ID}).first()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        return None
    if row is None or not row[0]:
        return None
    return row[0] if isinstance(row[0], dict) else json.loads(row[0])
