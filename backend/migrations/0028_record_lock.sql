-- 2026-12-08 Locked record — seals that prove calls were not edited later.
--
-- One row per batch of up to 5,000 calls (by predictions.id order), about
-- 200 KB each (ids + 32-byte fingerprints). The seal
-- chains every earlier batch (see backend/services/record_lock.py), so any
-- later edit or delete of a locked call is detectable by
-- GET /api/record/check/{prediction_id}.
--
-- Filled by the worker job jobs/lock_record.py (insert-only). The
-- predictions table itself is untouched. Until this table exists the job and
-- the endpoint are no-ops.
--
-- `anchor` holds the OpenTimestamps calendar receipts for the seal (JSON:
-- {calendar_url: base64 receipt}), filled by jobs/anchor_record.py. The
-- receipt proves the seal existed by that time once Bitcoin confirms it, so
-- not even we can backdate or rewrite a sealed batch.
--
-- RUN_STARTUP_DDL is false in prod: run MANUALLY against the prod DB as the
-- owner role.

CREATE TABLE IF NOT EXISTS record_lock_batches (
    batch_no     INTEGER PRIMARY KEY,
    from_id      BIGINT  NOT NULL,      -- first prediction id in the batch
    to_id        BIGINT  NOT NULL,      -- last prediction id in the batch
    n_calls      INTEGER NOT NULL,
    prev_seal    TEXT    NOT NULL,
    seal         TEXT    NOT NULL,
    call_ids     BIGINT[] NOT NULL,     -- ids in the batch, ascending
    fingerprints BYTEA   NOT NULL,      -- 32-byte SHA-256 per call, same order
    locked_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    anchor       TEXT
);

CREATE INDEX IF NOT EXISTS ix_record_lock_batches_to_id
    ON record_lock_batches(to_id);

-- The app only adds batches; it never edits or deletes them.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_worker') THEN
        GRANT SELECT, INSERT ON record_lock_batches TO app_worker;
        GRANT UPDATE (anchor) ON record_lock_batches TO app_worker;
    END IF;
END $$;
