-- 2026-12-23 Side table for rows taken out of prediction_alpha_13w.
--
-- Coin calls were measured on the stock-exchange instrument that shares their
-- symbol in price_bars (BTC = Grayscale mini trust ...). The fill now skips
-- them; scripts/alpha13w_coin_cleanup.py MOVES the rows already there into
-- this table (one transaction), so nothing is lost and the record of what was
-- taken out, why and under which approved plan stays in the database.
-- --undo moves them back. Manual migration: run before the cleanup apply.
CREATE TABLE IF NOT EXISTS prediction_alpha_13w_excluded (
    prediction_id  INTEGER PRIMARY KEY,
    forecaster_id  INTEGER,
    alpha_13w      NUMERIC,
    stock_return   NUMERIC,
    spy_return     NUMERIC,
    entry_date     DATE,
    window_close   DATE,
    reason         TEXT        NOT NULL,
    plan_sha256    TEXT        NOT NULL,
    excluded_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
