"""verify_record.py — recheck the whole locked record once a day.

Read-only on predictions and record_lock_batches; writes one summary row to
homepage_data_cache (id 28). See services/record_verify.py.
"""
from __future__ import annotations

from services.record_verify import save_verification, verify_record


def run_verify_record(db) -> dict:
    try:
        result = verify_record(db)
    except Exception as e:
        print(f"[verify_record] skipped: {e}", flush=True)
        db.rollback()
        return {}
    save_verification(db, result)
    print(
        f"[verify_record] batches={result['batches']} calls={result['calls_locked']} "
        f"changed={len(result['changed_ids'])} deleted={len(result['deleted_ids'])} "
        f"broken={result['broken_batches']} in {result['ms']}ms",
        flush=True,
    )
    return result


if __name__ == "__main__":
    from database import BgSessionLocal
    _db = BgSessionLocal()
    try:
        print({k: v for k, v in run_verify_record(_db).items() if not k.endswith("_ids")})
    finally:
        _db.close()
