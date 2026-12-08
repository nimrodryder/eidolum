-- 2026-12-08 Alpha-ranked leaderboard — per-call 13-week alpha.
--
-- One row per directional (bullish/bearish) prediction whose 13-week window
-- has closed AND that has price_bars coverage for both the stock and SPY:
--
--   alpha_13w = sign * (stock 13w return - SPY 13w return), in percent
--               (sign = +1 bullish, -1 bearish; a winning call is positive)
--   entry     = first close AFTER the call date (a follower could trade it)
--   exit      = last close on/before entry + 91 days
--
-- Filled by the worker job jobs/refresh_alpha_13w.py (idempotent INSERT ..
-- ON CONFLICT DO NOTHING, computed entirely from price_bars — no external
-- API). Read by routers/leaderboard.py to rank the leaderboard. The
-- predictions table itself is untouched; this is a derived side table and
-- can be dropped + rebuilt at any time.
--
-- Until this table exists the leaderboard endpoint silently falls back to
-- the previous accuracy ranking, so the code deploy and this migration can
-- land in either order.
--
-- RUN_STARTUP_DDL is false in prod — this file must be run MANUALLY against
-- the prod DB (DATABASE_PUBLIC_URL) as the owner role.

CREATE TABLE IF NOT EXISTS prediction_alpha_13w (
    prediction_id  BIGINT PRIMARY KEY,
    forecaster_id  BIGINT NOT NULL,
    alpha_13w      REAL   NOT NULL,   -- signed excess return vs SPY, percent
    stock_return   REAL   NOT NULL,   -- raw 13w stock return, percent
    spy_return     REAL   NOT NULL,   -- SPY return over the same bars, percent
    entry_date     DATE   NOT NULL,
    window_close   DATE   NOT NULL,   -- entry_date + 91 days
    computed_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_prediction_alpha_13w_window_close
    ON prediction_alpha_13w(window_close);

-- The services run as the least-privilege app_worker role (DML only).
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_worker') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON prediction_alpha_13w TO app_worker;
    END IF;
END $$;
