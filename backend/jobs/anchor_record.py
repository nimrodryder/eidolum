"""anchor_record.py — stamp sealed batches on OpenTimestamps (free, public).

For every record_lock_batches row with no anchor yet, sends the seal (a
SHA-256) to the public OpenTimestamps calendars and stores their receipts in
`anchor` as JSON {calendar_url: base64 receipt}. The only data that leaves
our servers is the 32-byte seal itself. No-op until migration 0028 exists.
"""
from __future__ import annotations

import base64
import json
import time

from sqlalchemy import text as sql_text

from services.opentimestamps import submit
from services.record_lock import LOCK_TABLE

MAX_PER_RUN = 50


def anchor_record(db, max_batches: int = MAX_PER_RUN, _submit=submit) -> dict:
    t0 = time.time()
    try:
        rows = db.execute(sql_text(
            f"SELECT batch_no, seal FROM {LOCK_TABLE} WHERE anchor IS NULL ORDER BY batch_no LIMIT :n"
        ), {"n": max_batches}).fetchall()
    except Exception as e:
        print(f"[anchor_record] skipped: {e}", flush=True)
        db.rollback()
        return {"anchored": 0, "failed": 0}
    anchored = failed = 0
    for batch_no, seal in rows:
        receipts = _submit(bytes.fromhex(seal))
        if not receipts:
            failed += 1
            continue
        db.execute(sql_text(f"UPDATE {LOCK_TABLE} SET anchor = :a WHERE batch_no = :b AND anchor IS NULL"), {
            "a": json.dumps({k: base64.b64encode(v).decode("ascii") for k, v in receipts.items()}),
            "b": batch_no,
        })
        db.commit()
        anchored += 1
    ms = int((time.time() - t0) * 1000)
    print(f"[anchor_record] anchored={anchored} failed={failed} in {ms}ms", flush=True)
    return {"anchored": anchored, "failed": failed, "ms": ms}
