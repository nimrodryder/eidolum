"""Private admin pages and tools: only the admin gets anything.

Runs the real app (main.app: AdminAuthMiddleware + router) against an
in-memory SQLite database, like test_company_pages.py. Covers:
  * signed out, a normal user, a bad token and a wrong admin secret get the
    same bare 404 on every route, with none of the content or its title;
  * the admin gets the list (no html) and the page, with no-store + noindex;
  * a new upload of a slug becomes active without a code change, the old one
    can return, other slugs are untouched; bad uploads and blocked words are
    refused;
  * the upload script: file to payload, dry run, direct database write;
  * nothing else in the backend touches the table; the sitemap never lists it;
  * the site's frame for tools keeps scripts away from the site (no
    allow-same-origin), and the site's CSP still lets the tool's inline
    script run.
Also runs on Postgres when TEST_PG_DSN is set (uses the real migration).
"""
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import database  # noqa: E402
import main  # noqa: E402
from auth import create_token  # noqa: E402
from database import get_db  # noqa: E402
from models import User  # noqa: E402
from routers import company_pages as cp_router  # noqa: E402

BACKEND = os.path.join(os.path.dirname(__file__), "..")
ROOT = os.path.join(BACKEND, "..")
MIGRATION = os.path.join(BACKEND, "migrations", "0033_private_pages.sql")
BASE = "/api/admin/private-pages"
SECRET = "test-admin-secret-456"

SQLITE_DDL = """CREATE TABLE admin_private_pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, slug VARCHAR(40) NOT NULL,
    title VARCHAR(120) NOT NULL, html TEXT NOT NULL, note TEXT,
    n_bytes INTEGER NOT NULL,
    uploaded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    uploaded_by VARCHAR(80) NOT NULL, is_active BOOLEAN NOT NULL DEFAULT 0)"""

# Made-up content, so the test can look for it in every refused answer.
SECRET_WORDS = ("Fake brief tool", "QZQZ-tool-body", "zzz-tool-note")


def page(slug="brief", word="QZQZ-tool-body", title="Fake brief tool", note=None):
    out = {"slug": slug, "title": title,
           "html": f"<!DOCTYPE html><html><head><title>{title}</title></head>"
                   f"<body><p>{word}</p><script>document.body.dataset.ok=1</script></body></html>"}
    if note:
        out["note"] = note
    return out


class _Base:
    pg = False

    def make_engine(self):
        return create_engine("sqlite://", connect_args={"check_same_thread": False},
                             poolclass=StaticPool)

    def create_tables(self, engine):
        User.__table__.create(engine)
        with engine.begin() as c:
            c.execute(text(SQLITE_DDL))

    def setUp(self):
        self.engine = self.make_engine()
        self.create_tables(self.engine)
        with self.engine.begin() as c:
            c.execute(text("INSERT INTO users (id, username, email, password_hash, is_admin) VALUES "
                           "(1, 'boss', 'boss@example.test', 'x', 1), "
                           "(2, 'reader', 'reader@example.test', 'x', 0)"))
        self.Session = sessionmaker(bind=self.engine)
        # The admin check imports `database` at call time; another test file
        # re-imports that module, so patch the one in sys.modules too.
        self._db_mods = {id(m): m for m in (database, sys.modules.get("database")) if m}
        self._old_sessions = {k: m.SessionLocal for k, m in self._db_mods.items()}
        for m in self._db_mods.values():
            m.SessionLocal = self.Session

        def _db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()
        main.app.dependency_overrides[get_db] = _db
        self._env = mock.patch.dict(os.environ, {"ADMIN_SECRET": SECRET})
        self._env.start()
        os.environ.pop("COMPANY_PAGES_BLOCKED_TERMS", None)
        self.client = TestClient(main.app)
        self.admin = {"Authorization": f"Bearer {create_token(1, 'boss')}"}
        self.user = {"Authorization": f"Bearer {create_token(2, 'reader')}"}

    def tearDown(self):
        main.app.dependency_overrides.clear()
        for k, m in self._db_mods.items():
            m.SessionLocal = self._old_sessions[k]
        self._env.stop()
        self.engine.dispose()

    def upload(self, payload, headers=None):
        return self.client.post(BASE, json=payload, headers=headers or self.admin)

    def assert_closed(self, headers):
        routes = [("get", BASE), ("get", f"{BASE}/brief"), ("get", f"{BASE}/brief/versions"),
                  ("post", BASE), ("post", f"{BASE}/brief/versions/1/activate")]
        for method, path in routes:
            kw = {"headers": headers}
            if method == "post":
                kw["json"] = page(word="intruder-upload")
            r = getattr(self.client, method)(path, **kw)
            self.assertEqual(r.status_code, 404, f"{method} {path} -> {r.status_code}")
            self.assertEqual(r.json(), {"detail": "Not found"})
            for w in SECRET_WORDS:
                self.assertNotIn(w, r.text)

    def test_outsiders_get_bare_404_everywhere(self):
        self.assertEqual(self.upload(page(note="zzz-tool-note")).status_code, 200)
        self.assert_closed({})
        self.assert_closed(self.user)
        self.assert_closed({"Authorization": "Bearer not-a-token"})
        self.assert_closed({"X-Admin-Secret": "wrong"})
        self.assert_closed({"Authorization": f"Bearer {create_token(99, 'ghost')}"})
        with self.Session() as db:
            rows = db.execute(text("SELECT html FROM admin_private_pages")).fetchall()
        self.assertEqual(len(rows), 1)                     # intruder uploads changed nothing
        self.assertNotIn("intruder", rows[0][0])

    def test_admin_sees_list_and_page(self):
        self.upload(page())
        r = self.client.get(BASE, headers=self.admin)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertIn("noindex", r.headers["x-robots-tag"])
        pages = r.json()["pages"]
        self.assertEqual([(p["slug"], p["title"]) for p in pages], [("brief", "Fake brief tool")])
        self.assertNotIn("html", pages[0])
        p = self.client.get(f"{BASE}/brief", headers=self.admin)
        self.assertEqual(p.headers["cache-control"], "no-store")
        self.assertIn("QZQZ-tool-body", p.json()["html"])
        self.assertIn("<script>", p.json()["html"])         # stored as uploaded
        self.assertEqual(self.client.get(f"{BASE}/nope", headers=self.admin).status_code, 404)
        self.assertEqual(self.client.get(f"{BASE}/Bad%20Slug", headers=self.admin).status_code, 404)

    def test_admin_secret_header_works(self):
        r = self.upload(page(), headers={"X-Admin-Secret": SECRET})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["version"]["uploaded_by"], "admin-secret")

    def test_new_version_replaces_and_old_can_return(self):
        self.upload(page(word="version-one"))
        self.upload(page(slug="other-tool", title="Other", word="other-body"))
        r = self.upload(page(word="version-two", note="more captions"))
        self.assertEqual(r.json()["version"]["uploaded_by"], "user:1")
        self.assertIn("version-two", self.client.get(f"{BASE}/brief", headers=self.admin).json()["html"])
        vs = self.client.get(f"{BASE}/brief/versions", headers=self.admin).json()["versions"]
        self.assertEqual([(v["id"], v["active"]) for v in vs], [(3, True), (1, False)])
        self.assertEqual(vs[0]["note"], "more captions")
        self.assertEqual(self.client.post(f"{BASE}/brief/versions/1/activate",
                                          headers=self.admin).status_code, 200)
        self.assertIn("version-one", self.client.get(f"{BASE}/brief", headers=self.admin).json()["html"])
        # the other slug is untouched, and a version id of another slug is refused
        self.assertIn("other-body", self.client.get(f"{BASE}/other-tool", headers=self.admin).json()["html"])
        self.assertEqual(self.client.post(f"{BASE}/brief/versions/2/activate",
                                          headers=self.admin).status_code, 404)
        self.assertEqual(len(self.client.get(BASE, headers=self.admin).json()["pages"]), 2)

    def test_turn_off_without_deleting(self):
        from services import private_pages as pp
        self.upload(page())
        with self.Session() as db:
            self.assertEqual(pp.deactivate(db, "brief"), 1)
        self.assertEqual(self.client.get(f"{BASE}/brief", headers=self.admin).status_code, 404)
        self.assertEqual(self.client.get(BASE, headers=self.admin).json()["pages"], [])
        self.assertEqual(len(self.client.get(f"{BASE}/brief/versions", headers=self.admin).json()["versions"]), 1)

    def test_bad_uploads_are_refused(self):
        cases = [page(slug="Bad Slug"), page(slug="x"), page(title=""), page(title="t" * 121)]
        p = page(); p["html"] = "   "; cases.append(p)
        p = page(); p["html"] = "<p>a fragment, not a page</p>"; cases.append(p)
        p = page(); p["html"] = "<!DOCTYPE html>" + "x" * (3 * 1024 * 1024); cases.append(p)
        cases.append([1, 2])
        for c in cases:
            self.assertEqual(self.upload(c).status_code, 422, str(c)[:80])
        self.assertEqual(self.client.get(BASE, headers=self.admin).json()["pages"], [])

    def test_blocked_words_from_env_are_refused(self):
        os.environ["COMPANY_PAGES_BLOCKED_TERMS"] = "Partnerco, someone else"
        r = self.upload(page(word="made for PARTNERCO"))
        self.assertEqual(r.status_code, 422)
        self.assertIn("blocked word", r.json()["detail"])
        self.assertEqual(self.upload(page(title="For someone else")).status_code, 422)
        self.assertEqual(self.upload(page()).status_code, 200)

    def test_middleware_alone_still_closes_routes(self):
        main.app.dependency_overrides[cp_router.admin_only] = lambda: "bypassed"
        self.upload(page(), headers={"X-Admin-Secret": SECRET})
        for h in ({}, self.user):
            r = self.client.get(f"{BASE}/brief", headers=h)
            self.assertEqual(r.status_code, 404)
            self.assertNotIn("QZQZ", r.text)

    def test_sitemap_never_lists_it(self):
        self.upload(page())
        main._sitemap_cache = None
        sm = self.client.get("/sitemap.xml").text
        for w in ("private-pages", "/admin", "Fake brief", "/tools/"):
            self.assertNotIn(w, sm)
        self.assertIn("Disallow: /admin", self.client.get("/robots.txt").text)

    def test_upload_script_direct_db(self):
        from scripts import upload_private_page as up
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "index.html")
            with open(f, "w", encoding="utf-8") as fh:
                fh.write(page(word="from-the-script")["html"])
            with mock.patch.object(up, "write_direct", side_effect=lambda clean: self._save(clean)):
                self.assertEqual(up.main([f, "--slug", "brief", "--title", "Fake brief tool",
                                          "--direct-db"]), 0)
        got = self.client.get(f"{BASE}/brief", headers=self.admin).json()
        self.assertIn("from-the-script", got["html"])

    def _save(self, clean):
        from services import private_pages as pp
        with self.Session() as db:
            return pp.save_page(db, clean, uploaded_by="direct-db")


class TestPrivatePagesSQLite(_Base, unittest.TestCase):
    pass


@unittest.skipUnless(os.getenv("TEST_PG_DSN"), "set TEST_PG_DSN to run on Postgres")
class TestPrivatePagesPostgres(_Base, unittest.TestCase):
    pg = True

    def make_engine(self):
        return create_engine(os.environ["TEST_PG_DSN"])

    def create_tables(self, engine):
        sql = open(MIGRATION, encoding="utf-8").read()
        with engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS admin_private_pages, users CASCADE"))
        User.__table__.create(engine)
        with engine.begin() as c:
            c.exec_driver_sql(sql)


class TestNoTable(unittest.TestCase):
    def test_missing_table(self):
        from services import private_pages as pp
        engine = create_engine("sqlite://")
        db = sessionmaker(bind=engine)()
        self.assertEqual(pp.list_pages(db), {"pages": []})
        self.assertIsNone(pp.get_page(db, "brief"))
        self.assertEqual(pp.list_versions(db, "brief"), [])
        with self.assertRaises(pp.PageError):
            pp.save_page(db, pp.validate_page(page()), "user:1")
        db.close()


class TestUploadScript(unittest.TestCase):
    def test_file_to_payload_and_dry_run(self):
        from scripts import upload_private_page as up
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "index.html")
            with open(f, "w", encoding="utf-8") as fh:
                fh.write(page()["html"])
            p = up.build_payload(f, "brief", "Fake brief tool", note="v2")
            self.assertEqual((p["slug"], p["note"]), ("brief", "v2"))
            ready = {"EIDOLUM_ADMIN_SECRET": "x", "COMPANY_PAGES_BLOCKED_TERMS": "nothing-here"}
            with mock.patch.dict(os.environ, ready):
                self.assertEqual(up.main([f, "--slug", "brief", "--title", "T", "--dry-run"]), 0)
            with mock.patch.dict(os.environ, {"COMPANY_PAGES_BLOCKED_TERMS": ""}):
                self.assertEqual(up.main([f, "--slug", "brief", "--title", "T", "--dry-run"]), 3)
            self.assertEqual(up.main([f, "--slug", "No Good", "--title", "T", "--dry-run"]), 2)


class TestGuards(unittest.TestCase):
    def test_only_service_and_migration_touch_the_table(self):
        allowed = {os.path.normpath(p) for p in (
            os.path.join(BACKEND, "services", "private_pages.py"), MIGRATION, __file__)}
        hits = []
        for root, dirs, files in os.walk(BACKEND):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", ".pytest_cache", "node_modules")]
            for f in files:
                path = os.path.normpath(os.path.join(root, f))
                if not f.endswith((".py", ".sql")) or path in allowed:
                    continue
                with open(path, encoding="utf-8", errors="ignore") as fh:
                    if re.search(r"(?i)\b(from|join|into|update|table)\s+admin_private_pages\b", fh.read()):
                        hits.append(path)
        self.assertEqual(hits, [])

    def test_test_ddl_matches_migration_columns(self):
        mig = open(MIGRATION, encoding="utf-8").read()
        for line in SQLITE_DDL.split("(", 1)[1].split(","):
            col = line.strip().split(" ")[0]
            if col and col.isidentifier():
                self.assertRegex(mig, rf"\n\s+{col}\s", col)

    def test_tool_frame_keeps_scripts_away_from_the_site(self):
        src = open(os.path.join(ROOT, "frontend", "src", "pages", "AdminPrivateTool.jsx"),
                   encoding="utf-8").read()
        m = re.search(r'sandbox="([^"]*)"', src)
        self.assertIsNotNone(m, "the tool frame must be sandboxed")
        self.assertIn("allow-scripts", m.group(1))
        self.assertNotIn("allow-same-origin", m.group(1))   # no cookies, storage or signed-in calls
        self.assertNotIn("allow-top-navigation", m.group(1))

    def test_site_csp_still_lets_the_tool_run(self):
        """A frame from srcdoc takes the site's CSP. If the CSP is ever enforced
        with script-src lacking 'unsafe-inline', the tool's inline script stops."""
        conf = json.load(open(os.path.join(ROOT, "frontend", "vercel.json"), encoding="utf-8"))
        for block in conf.get("headers", []):
            for h in block.get("headers", []):
                if h["key"].lower() == "content-security-policy":
                    script = re.search(r"script-src([^;]*)", h["value"])
                    self.assertTrue(script and "'unsafe-inline'" in script.group(1),
                                    "enforced CSP would block the admin tool's inline script; "
                                    "serve the tool another way before enforcing it")


if __name__ == "__main__":
    unittest.main()
