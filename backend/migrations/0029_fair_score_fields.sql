-- 2026-12-23 Fair forecast score (rule G) — DRAFT. DO NOT RUN without the
-- owner's explicit approval; it belongs to the go-live step, after the stock
-- split fix.
--
-- What it adds
--   1. predictions.target_low / predictions.target_high: both ends of a range
--      call ("350 to 450"). Nullable, no default (metadata-only in Postgres).
--      target_price is NOT touched. Neither column is in the record-lock
--      fingerprint (services/record_lock.py FINGERPRINT_COLUMNS), so sealed
--      records do not change.
--   2. prediction_fair_score: one row per scored call with the new fields,
--      beside today's outcome (hit / near / miss), which stays as it is.
--      A derived side table: it can be dropped and rebuilt from prices at any
--      time. Written by jobs/historical_evaluator.py only while the config
--      switch FAIR_SCORE_STORE is 'true'; read by nothing until FAIR_SCORE_SHOW.
--
--   3. prediction_no_date_check: the one-year check for calls with a target and
--      no stated date (their own group: never in the percent or a ranking).
--      Written by jobs/no_date_check.py only while FAIR_SCORE_STORE is 'true'.
--      A 'checked' row is final.
--
-- Until this migration runs, the evaluator skips the write even if the switch
-- is on, so code and migration can land in either order.
--
-- RUN_STARTUP_DDL is false in prod: run MANUALLY against the prod DB as the
-- owner role, under the eidolum-db-change-safely checklist.

ALTER TABLE predictions ADD COLUMN IF NOT EXISTS target_low  NUMERIC(14, 4);
ALTER TABLE predictions ADD COLUMN IF NOT EXISTS target_high NUMERIC(14, 4);

CREATE TABLE IF NOT EXISTS prediction_fair_score (
    prediction_id      INTEGER PRIMARY KEY REFERENCES predictions(id) ON DELETE CASCADE,
    rule_version       VARCHAR(16)  NOT NULL,
    kind               VARCHAR(16)  NOT NULL,          -- direction | number | hold | held
    on_table           REAL         NOT NULL DEFAULT 0, -- points put on the table
    won                REAL         NOT NULL DEFAULT 0, -- points won
    share_of_way       REAL,                           -- 0..1, NULL when no number
    bold               REAL,
    direction_right    BOOLEAN,
    hype               BOOLEAN      NOT NULL DEFAULT FALSE,
    held_reason        VARCHAR(32),                    -- NULL = scored
    touched_target_on  DATE,                           -- display fact, no points
    scored_at          TIMESTAMP    NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_prediction_fair_score_held
    ON prediction_fair_score (held_reason);

CREATE TABLE IF NOT EXISTS prediction_no_date_check (
    prediction_id      INTEGER PRIMARY KEY REFERENCES predictions(id) ON DELETE CASCADE,
    state              VARCHAR(20)  NOT NULL,          -- less_than_a_year | checked | held
    checked_on         DATE,                           -- call date + 12 months (our clock)
    price_said         REAL,
    price_then         REAL,
    share_of_way       REAL,                           -- 0..1 toward the target at the check
    reached            BOOLEAN,                        -- at or past the target at the check
    moved_away         BOOLEAN,                        -- went the other way from the target
    stock_return_pct   REAL,
    index_return_pct   REAL,
    held_reason        VARCHAR(32),
    updated_at         TIMESTAMP    NOT NULL DEFAULT NOW()
);
