-- 2026-12-08 Weekly investor email — picks, issues, subscribers.
--
-- investor_pick_runs   one row per portfolio rebuild (every 4 weeks). A run is
--                      a DRAFT until an admin publishes it; only published runs
--                      appear on the public scorecard or in an email.
-- investor_picks       the stocks of a run, with the entry price written ONCE
--                      (first close after the publish date) so the public
--                      scorecard cannot drift if price history is revised.
-- investor_email_issues the exact HTML of every weekly issue (preview before
--                      sending, archive after).
-- investor_email_subscribers  opt-in list for this email only. It is separate
--                      from newsletter_subscribers on purpose: people who
--                      signed up for the daily digest did not ask for stock
--                      picks.
--
-- Nothing here touches the predictions table.
--
-- RUN_STARTUP_DDL is false in prod — this file must be run MANUALLY against
-- the prod DB (DATABASE_PUBLIC_URL) as the owner role. Until it has run, the
-- job, the admin endpoints and the public scorecard all report "not set up"
-- instead of failing. Requires migration 0026 (prediction_alpha_13w).

CREATE TABLE IF NOT EXISTS investor_pick_runs (
    id              SERIAL PRIMARY KEY,
    as_of_date      DATE        NOT NULL UNIQUE,   -- data cut-off the picks were built from
    status          TEXT        NOT NULL DEFAULT 'draft',  -- draft | published
    data_fresh      BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    published_at    TIMESTAMPTZ,
    effective_date  DATE,                           -- publish date; entry = first close AFTER it
    params          JSONB,
    diagnostics     JSONB
);

CREATE TABLE IF NOT EXISTS investor_picks (
    id              SERIAL PRIMARY KEY,
    run_id          INTEGER NOT NULL REFERENCES investor_pick_runs(id) ON DELETE CASCADE,
    ticker          TEXT    NOT NULL,
    bucket          TEXT    NOT NULL,               -- core | satellite
    sector          TEXT,
    weight          REAL    NOT NULL,               -- share of the portfolio, all rows of a run sum to 1
    score           REAL,
    momentum_6m     REAL,                           -- fraction, 0.25 = +25%
    top_bulls       INTEGER,
    top_bears       INTEGER,
    coverage        INTEGER,
    backers         JSONB,
    signal_price    REAL,                           -- close on as_of_date (information only)
    entry_date      DATE,                           -- written once after publishing
    entry_price     REAL,
    UNIQUE (run_id, ticker, bucket)
);
CREATE INDEX IF NOT EXISTS ix_investor_picks_run ON investor_picks(run_id);

CREATE TABLE IF NOT EXISTS investor_email_issues (
    id              SERIAL PRIMARY KEY,
    issue_date      DATE        NOT NULL UNIQUE,
    run_id          INTEGER REFERENCES investor_pick_runs(id) ON DELETE SET NULL,
    subject         TEXT        NOT NULL,
    html            TEXT        NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    sent_at         TIMESTAMPTZ,
    recipients      INTEGER
);

CREATE TABLE IF NOT EXISTS investor_email_subscribers (
    id              SERIAL PRIMARY KEY,
    email           TEXT        NOT NULL UNIQUE,
    token           TEXT        NOT NULL UNIQUE,    -- unsubscribe link
    subscribed_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    unsubscribed_at TIMESTAMPTZ
);

-- The services run as the least-privilege app_worker role (DML only).
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_worker') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON investor_pick_runs, investor_picks,
              investor_email_issues, investor_email_subscribers TO app_worker;
        GRANT USAGE, SELECT ON SEQUENCE investor_pick_runs_id_seq, investor_picks_id_seq,
              investor_email_issues_id_seq, investor_email_subscribers_id_seq TO app_worker;
    END IF;
END $$;
