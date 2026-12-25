-- 2026-12-25 price_bars date shift fix.
--
-- Bars taken out of price_bars are MOVED here, never dropped (Nimrod's rule:
-- delete nothing). First use: weekend / NYSE-holiday rows written by the
-- nightly Massive job when it dated bars from the feed's end-of-window
-- timestamp in UTC (scripts/price_bars_fix_2026_12.py). Nothing reads this
-- table; it exists so every removed bar can be inspected or put back.
--
-- RUN_STARTUP_DDL is false in prod: run MANUALLY as the owner role, before
-- the fix script's --apply (the script needs the table).

CREATE TABLE IF NOT EXISTS price_bars_excluded (
    ticker       VARCHAR(20)   NOT NULL,
    bar_date     DATE          NOT NULL,
    open         NUMERIC(14,4),
    high         NUMERIC(14,4),
    low          NUMERIC(14,4),
    close        NUMERIC(14,4) NOT NULL,
    volume       BIGINT,
    adj_close    NUMERIC(14,4),
    source       VARCHAR(16)   NOT NULL,
    fetched_at   TIMESTAMPTZ,
    reason       TEXT          NOT NULL,
    plan_sha     TEXT,
    excluded_at  TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_price_bars_excluded_tk_date ON price_bars_excluded (ticker, bar_date);

-- The app connects as the least-privilege role (see .claude/skills/database-safety.md).
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_worker') THEN
    GRANT SELECT, INSERT ON price_bars_excluded TO app_worker;
  END IF;
END $$;
