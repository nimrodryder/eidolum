-- 2026-12-23 Side table for rows taken out of prediction_alpha_13w.
--
-- Coin calls were measured on the stock-exchange instrument that shares their
-- symbol in price_bars (BTC = Grayscale mini trust ...). The fill now skips
-- them; scripts/alpha13w_coin_cleanup.py MOVES the rows already there into
-- this table (one transaction), so nothing is lost and the record of what was
-- taken out, why and under which approved plan stays in the database.
-- --undo moves them back. The first eight columns have exactly the types of
-- prediction_alpha_13w (migration 0026), so a move and its undo are exact.
-- Manual migration (RUN_STARTUP_DDL is false in prod): run before the apply.
CREATE TABLE IF NOT EXISTS prediction_alpha_13w_excluded (
    prediction_id  BIGINT PRIMARY KEY,
    forecaster_id  BIGINT NOT NULL,
    alpha_13w      REAL   NOT NULL,
    stock_return   REAL   NOT NULL,
    spy_return     REAL   NOT NULL,
    entry_date     DATE   NOT NULL,
    window_close   DATE   NOT NULL,
    computed_at    TIMESTAMPTZ NOT NULL,
    reason         TEXT        NOT NULL,
    plan_sha256    TEXT        NOT NULL,
    excluded_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_worker') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON prediction_alpha_13w_excluded TO app_worker;
    END IF;
END $$;
