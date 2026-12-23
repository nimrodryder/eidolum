-- 2026-12-23 One Wall Street action, one row.
-- TRUE = this row is a copy of another row (duplicate_of_id): the same analyst
-- action stored twice by the old FMP backfill (same firm, stock, direction,
-- action words and target, a few days apart), or the same action stored again
-- on a foreign listing of the same company (NFC.DE for NFLX). Copies are hidden
-- from every user surface via routers/_prediction_filters.hedged_filter_sql
-- (kill switch HIDE_DUPLICATE_COPIES) AND taken off the accuracy board
-- (outcome='unresolved'). Nothing is deleted; the old outcome of every row is
-- in the fix's backup file, and the undo puts it back.
-- Rules: backend/services/wallst_copies.py. Filled by
-- backend/scripts/wallst_fix_2026_12_25.py (only after Nimrod's typed approval).
-- Neither column is in the record-lock fingerprint, so sealed rows still check
-- as not edited.
--
-- ORDER: run this BEFORE the code that reads the columns is deployed.
-- Run manually as owner (RUN_STARTUP_DDL=false in prod):
--   psql "$DATABASE_PUBLIC_URL" -f backend/migrations/0030_duplicate_copies.sql
-- ADD COLUMN with a constant default is a catalog-only change on Postgres 11+
-- (no table rewrite). Undo: ALTER TABLE predictions DROP COLUMN duplicate_of_id,
-- DROP COLUMN is_duplicate_copy;  (only while no code reads them)

ALTER TABLE predictions
  ADD COLUMN IF NOT EXISTS is_duplicate_copy BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE predictions
  ADD COLUMN IF NOT EXISTS duplicate_of_id BIGINT NULL;

CREATE INDEX IF NOT EXISTS ix_predictions_is_duplicate_copy
  ON predictions (is_duplicate_copy) WHERE is_duplicate_copy = TRUE;
