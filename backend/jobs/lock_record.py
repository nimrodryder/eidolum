"""lock_record.py — seal new calls into record_lock_batches (insert-only).

Takes calls with id above the last locked id, in batches of BATCH_SIZE, and
stores each batch's chained seal (services/record_lock.py). Reads the
predictions table only; no external API. No-op until migration 0028 exists.

A batch is only sealed when it is full, except calls before the first call
from the last day, which are sealed even in a partial batch so nothing waits
more than about a day.
"""
from __future__ import annotations

import time

from sqlalchemy import text as sql_text

from services.record_lock import (
    BATCH_SIZE, GENESIS, LOCK_TABLE, SELECT_CALLS_SQL, fingerprint, seal,
)

MAX_BATCHES_PER_RUN = 200


def _table_exists(db) -> bool:
    try:
        return db.execute(sql_text("SELECT to_regclass(:t)"), {"t": LOCK_TABLE}).scalar() is not None
    except Exception:
        db.rollback()
        return False


def lock_record(db, max_batches: int = MAX_BATCHES_PER_RUN) -> dict:
    t0 = time.time()
    if not _table_exists(db):
        print(f"[lock_record] {LOCK_TABLE} missing — run migrations/0028_record_lock.sql", flush=True)
        return {"batches": 0, "calls": 0, "ms": 0}
    last = db.execute(sql_text(
        f"SELECT batch_no, to_id, seal FROM {LOCK_TABLE} ORDER BY batch_no DESC LIMIT 1"
    )).fetchone()
    batch_no, after_id, prev = (int(last[0]), int(last[1]), last[2]) if last else (0, 0, GENESIS)

    batches = calls = 0
    while batches < max_batches:
        rows = db.execute(sql_text(
            SELECT_CALLS_SQL.format(upper="", limit="LIMIT :n")
        ), {"after_id": after_id, "n": BATCH_SIZE}).fetchall()
        if not rows:
            break
        if len(rows) < BATCH_SIZE:
            # Partial batch: leave calls from the last day open, so the seal
            # is not taken while ingestion is still fixing fresh rows, but
            # seal everything before the first fresh call. (Until 2026-12-22
            # any fresh call held back the whole partial batch; with new
            # calls arriving every day, sealing stopped on 2026-12-19.)
            first_fresh = db.execute(sql_text(
                "SELECT MIN(id) FROM predictions WHERE id > :a AND prediction_date > NOW() - INTERVAL '1 day'"
            ), {"a": after_id}).scalar()
            if first_fresh is not None:
                rows = [r for r in rows if int(r[0]) < int(first_fresh)]
                if not rows:
                    break
        blob = b"".join(fingerprint(r) for r in rows)
        new_seal = seal(prev, blob)
        batch_no += 1
        db.execute(sql_text(f"""
            INSERT INTO {LOCK_TABLE}
                (batch_no, from_id, to_id, n_calls, prev_seal, seal, call_ids, fingerprints)
            VALUES (:b, :f, :t, :n, :p, :s, :ids, :fps)
        """), {"b": batch_no, "f": int(rows[0][0]), "t": int(rows[-1][0]),
               "n": len(rows), "p": prev, "s": new_seal,
               "ids": [int(r[0]) for r in rows], "fps": blob})
        db.commit()
        prev, after_id = new_seal, int(rows[-1][0])
        batches += 1
        calls += len(rows)
    ms = int((time.time() - t0) * 1000)
    print(f"[lock_record] sealed batches={batches} calls={calls} last_batch={batch_no} in {ms}ms", flush=True)
    return {"batches": batches, "calls": calls, "ms": ms}


if __name__ == "__main__":
    from database import BgSessionLocal
    _db = BgSessionLocal()
    try:
        print(lock_record(_db))
    finally:
        _db.close()
