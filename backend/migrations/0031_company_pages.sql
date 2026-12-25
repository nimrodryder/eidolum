-- 2026-12-25 Private company pages (admin only).
--
-- One bundle per upload of the whole set (list + per-company data + finished
-- page). The newest upload is active; older ones are kept so an earlier one
-- can be switched back on (POST /api/admin/company-pages/bundles/{id}/activate).
-- Read and written only by routers/company_pages.py, behind the admin check.
-- No page content is in the repository: it arrives by upload.
--
-- RUN_STARTUP_DDL is false in prod: run MANUALLY against the prod DB as the
-- owner role. Until these tables exist the endpoints answer "nothing loaded".
--
-- Undo: DROP TABLE company_pages; DROP TABLE company_page_bundles;

CREATE TABLE IF NOT EXISTS company_page_bundles (
    id           SERIAL PRIMARY KEY,
    uploaded_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    uploaded_by  VARCHAR(80) NOT NULL,
    note         TEXT,
    generated_at VARCHAR(40),
    window_from  VARCHAR(10),
    window_to    VARCHAR(10),
    n_pages      INTEGER NOT NULL,
    is_active    BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS company_pages (
    bundle_id INTEGER NOT NULL REFERENCES company_page_bundles(id) ON DELETE CASCADE,
    ticker    VARCHAR(10) NOT NULL,
    name      VARCHAR(120) NOT NULL,
    position  INTEGER NOT NULL DEFAULT 0,
    summary   TEXT,             -- JSON: counts shown in the list
    data      TEXT,             -- JSON: the company's data.json
    html      TEXT NOT NULL,    -- the finished page
    PRIMARY KEY (bundle_id, ticker)
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_worker') THEN
        GRANT SELECT, INSERT, UPDATE ON company_page_bundles TO app_worker;
        GRANT SELECT, INSERT ON company_pages TO app_worker;
        GRANT USAGE, SELECT ON SEQUENCE company_page_bundles_id_seq TO app_worker;
    END IF;
END $$;
