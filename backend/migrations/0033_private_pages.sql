-- 2026-12-25 Private admin pages and tools (admin only).
--
-- One row per uploaded version of a page or tool, under a short name (slug),
-- e.g. the pre-earnings brief tool. The newest upload of a slug is active;
-- older versions are kept so one can be switched back on
-- (POST /api/admin/private-pages/{slug}/versions/{id}/activate).
-- Read and written only by services/private_pages.py, behind the admin check.
-- No content is in the repository: it arrives by upload.
--
-- RUN_STARTUP_DDL is false in prod: run MANUALLY against the prod DB as the
-- owner role. Until this table exists the endpoints answer "nothing loaded".
--
-- Turn a page off without deleting: UPDATE admin_private_pages SET is_active = FALSE WHERE slug = '<slug>';
-- Undo: DROP TABLE admin_private_pages;

CREATE TABLE IF NOT EXISTS admin_private_pages (
    id          SERIAL PRIMARY KEY,
    slug        VARCHAR(40) NOT NULL,
    title       VARCHAR(120) NOT NULL,
    html        TEXT NOT NULL,
    note        TEXT,
    n_bytes     INTEGER NOT NULL,
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    uploaded_by VARCHAR(80) NOT NULL,
    is_active   BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS ix_admin_private_pages_slug ON admin_private_pages (slug, is_active);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_worker') THEN
        GRANT SELECT, INSERT, UPDATE ON admin_private_pages TO app_worker;
        GRANT USAGE, SELECT ON SEQUENCE admin_private_pages_id_seq TO app_worker;
    END IF;
END $$;
