"""Locked record (2026-12): proof that a call was not edited after we saw it.

Every call gets a fingerprint: a SHA-256 of the fields that define it (who,
which stock, up/down, target, date, horizon, source link). Calls are locked
in batches by id order. A batch's seal is

    seal_n = SHA-256(seal_{n-1} + "\\n" + the batch's fingerprints, in id order)

so every seal also covers every earlier batch: changing or deleting any old
call, or dropping a whole batch, breaks every seal after it.

Each batch row also keeps the call ids and their raw fingerprints (32 bytes
each), so checking one call compares only that call: it recomputes the call's
fingerprint from the live predictions table, compares it with the stored one,
and confirms the stored fingerprints still hash to the seal. If anyone (us
included) edited the call after it was locked, the check says so in plain
words, without blaming the other calls in its batch.

Fields that legitimately change later (outcome, scores, evaluation dates)
are NOT in the fingerprint.

The seals live in our own database, so on their own they prove nothing to an
outsider. Publishing each seal somewhere we cannot edit (a public timestamp
service) is a separate step, see record_lock_batches.anchor.
"""
from __future__ import annotations

import hashlib

LOCK_TABLE = "record_lock_batches"
BATCH_SIZE = 5000
GENESIS = "eidolum-record-lock-v1"

# The columns that define a call, in fingerprint order.
FINGERPRINT_COLUMNS = (
    "id", "forecaster_id", "ticker", "direction", "target_price",
    "prediction_date", "window_days", "source_url",
)


def _norm(v) -> str:
    if v is None:
        return ""
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if isinstance(v, float):
        return repr(round(v, 6))
    return str(v)


def fingerprint(row) -> bytes:
    """SHA-256 (32 raw bytes) of one call. ``row`` is a tuple in FINGERPRINT_COLUMNS order."""
    rid, fid, ticker, direction, target, pdate, window, url = row
    parts = [
        _norm(rid), _norm(fid), (ticker or "").upper().strip(), _norm(direction),
        _norm(float(target)) if target is not None else "",
        _norm(pdate), _norm(window), (url or "").strip(),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).digest()


def seal(prev_seal: str, blob: bytes) -> str:
    """Chained seal (hex) over the previous seal and a batch's fingerprints
    (the 32-byte digests concatenated in id order)."""
    h = hashlib.sha256()
    h.update((prev_seal or GENESIS).encode("ascii"))
    h.update(b"\n")
    h.update(bytes(blob))
    return h.hexdigest()


SELECT_CALLS_SQL = f"""
    SELECT {", ".join("p." + c for c in FINGERPRINT_COLUMNS)}
    FROM predictions p
    WHERE p.id > :after_id {{upper}}
    ORDER BY p.id ASC
    {{limit}}
"""
