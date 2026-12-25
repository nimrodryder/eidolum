"""Private company pages: only the admin gets anything.

Runs the real app (main.app: AdminAuthMiddleware + router) against an
in-memory SQLite database. Covers:
  * signed out, a normal signed-in user, a bad token and a wrong admin secret
    all get the same bare 404 on every route, with no page data, no title;
  * the admin (JWT or X-Admin-Secret header) gets the list and the page,
    with no-store + noindex headers;
  * a new upload becomes active without a code change; an older one can be
    switched back on; bad uploads are refused;
  * the middleware alone still closes the routes if the route check is lost;
  * robots.txt disallows /admin; the sitemap and every other module never
    touch the page tables.
Also runs on Postgres when TEST_PG_DSN is set (uses the real migration).
"""
import os
import re
import sys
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
from routers import company_pages as router_mod  # noqa: E402

BACKEND = os.path.join(os.path.dirname(__file__), "..")
MIGRATION = os.path.join(BACKEND, "migrations", "0031_company_pages.sql")
BASE = "/api/admin/company-pages"
SECRET = "test-admin-secret-123"

SQLITE_DDL = [
    """CREATE TABLE company_page_bundles (
       id INTEGER PRIMARY KEY AUTOINCREMENT,
       uploaded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
       uploaded_by VARCHAR(80) NOT NULL, note TEXT, generated_at VARCHAR(40),
       window_from VARCHAR(10), window_to VARCHAR(10), n_pages INTEGER NOT NULL,
       is_active BOOLEAN NOT NULL DEFAULT 0)""",
    """CREATE TABLE company_pages (
       bundle_id INTEGER NOT NULL REFERENCES company_page_bundles(id) ON DELETE CASCADE,
       ticker VARCHAR(10) NOT NULL, name VARCHAR(120) NOT NULL,
       position INTEGER NOT NULL DEFAULT 0, summary TEXT, data TEXT, html TEXT NOT NULL,
       PRIMARY KEY (bundle_id, ticker))""",
]

# Made-up content, so the test can look for it in every refused answer.
SECRET_WORDS = ("Fakeco Widgets", "QZQZ-page-body", "zzz-voice-channel")


def bundle(tickers=("FAKE", "ZZZQ"), word="QZQZ-page-body", note=None):
    rows = [{"ticker": t, "name": f"Fakeco Widgets {t}", "statements": 10 + i,
             "channels": 3, "up": 2, "down": 1} for i, t in enumerate(tickers)]
    pages = {t: {"html": f"<!doctype html><title>{t}</title><p>{word} {t}</p>",
                 "data": {"ticker": t, "voices": [{"channel": "zzz-voice-channel"}]}}
             for t in tickers}
    out = {"index": {"version": 1, "generated_at": "2026-12-25T01:00:00Z",
                     "window": {"from": "2026-11-24", "to": "2026-12-23"},
                     "companies": rows}, "pages": pages}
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
            for ddl in SQLITE_DDL:
                c.execute(text(ddl))

    def setUp(self):
        self.engine = self.make_engine()
        self.create_tables(self.engine)
        with self.engine.begin() as c:
            c.execute(text("INSERT INTO users (id, username, email, password_hash, is_admin) VALUES "
                           "(1, 'boss', 'boss@example.test', 'x', 1), "
                           "(2, 'reader', 'reader@example.test', 'x', 0)"))
        self.Session = sessionmaker(bind=self.engine)
        self._old_session = database.SessionLocal
        database.SessionLocal = self.Session   # used by the admin checks

        def _db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()
        main.app.dependency_overrides[get_db] = _db
        self._old_secret = os.environ.get("ADMIN_SECRET")
        os.environ["ADMIN_SECRET"] = SECRET
        self.client = TestClient(main.app)
        self.admin = {"Authorization": f"Bearer {create_token(1, 'boss')}"}
        self.user = {"Authorization": f"Bearer {create_token(2, 'reader')}"}

    def tearDown(self):
        main.app.dependency_overrides.clear()
        database.SessionLocal = self._old_session
        if self._old_secret is None:
            os.environ.pop("ADMIN_SECRET", None)
        else:
            os.environ["ADMIN_SECRET"] = self._old_secret
        os.environ.pop("COMPANY_PAGES_BLOCKED_TERMS", None)
        self.engine.dispose()

    # helpers
    def upload(self, payload, headers=None):
        return self.client.post(f"{BASE}/bundles", json=payload, headers=headers or self.admin)

    def all_routes(self):
        return [("get", BASE), ("get", f"{BASE}/FAKE"), ("get", f"{BASE}/FAKE?data=1"),
                ("get", f"{BASE}/bundles"), ("post", f"{BASE}/bundles"),
                ("post", f"{BASE}/bundles/1/activate")]

    def assert_closed(self, headers):
        for method, path in self.all_routes():
            kw = {"headers": headers}
            if method == "post":
                kw["json"] = bundle(word="intruder-upload")
            r = getattr(self.client, method)(path, **kw)
            self.assertEqual(r.status_code, 404, f"{method} {path} -> {r.status_code}")
            self.assertEqual(r.json(), {"detail": "Not found"})
            for w in SECRET_WORDS:
                self.assertNotIn(w, r.text)

    # tests
    def test_outsiders_get_bare_404_everywhere(self):
        self.assertEqual(self.upload(bundle()).status_code, 200)
        self.assert_closed({})                                         # signed out
        self.assert_closed(self.user)                                  # normal user
        self.assert_closed({"Authorization": "Bearer not-a-token"})    # broken token
        self.assert_closed({"X-Admin-Secret": "wrong"})                # wrong secret
        self.assert_closed({"Authorization": f"Bearer {create_token(99, 'ghost')}"})
        # an outsider's upload attempt changed nothing
        r = self.client.get(BASE, headers=self.admin)
        self.assertEqual(r.json()["bundle"]["id"], 1)
        with self.Session() as db:
            n = db.execute(text("SELECT COUNT(*) FROM company_page_bundles")).scalar()
        self.assertEqual(n, 1)

    def test_admin_sees_list_and_page(self):
        self.upload(bundle())
        r = self.client.get(BASE, headers=self.admin)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertIn("noindex", r.headers["x-robots-tag"])
        body = r.json()
        self.assertEqual([c["ticker"] for c in body["companies"]], ["FAKE", "ZZZQ"])
        self.assertEqual(body["companies"][0]["statements"], 10)
        self.assertNotIn("html", body["companies"][0])                 # list carries no page
        self.assertEqual(body["bundle"]["window"], {"from": "2026-11-24", "to": "2026-12-23"})
        p = self.client.get(f"{BASE}/fake", headers=self.admin).json()  # any case
        self.assertIn("QZQZ-page-body FAKE", p["html"])
        self.assertNotIn("data", p)
        d = self.client.get(f"{BASE}/FAKE?data=1", headers=self.admin).json()
        self.assertEqual(d["data"]["voices"][0]["channel"], "zzz-voice-channel")
        self.assertEqual(self.client.get(f"{BASE}/NOPE", headers=self.admin).status_code, 404)

    def test_admin_secret_header_works(self):
        r = self.upload(bundle(), headers={"X-Admin-Secret": SECRET})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["bundle"]["uploaded_by"], "admin-secret")
        self.assertEqual(self.client.get(BASE, headers={"X-Admin-Secret": SECRET}).status_code, 200)

    def test_new_upload_replaces_and_old_can_return(self):
        self.upload(bundle(tickers=("FAKE",), word="week-one"))
        r = self.upload(bundle(tickers=("FAKE", "NEWQ"), word="week-two", note="two weeks"))
        self.assertEqual(r.json()["bundle"]["uploaded_by"], "user:1")
        self.assertIn("week-two", self.client.get(f"{BASE}/FAKE", headers=self.admin).json()["html"])
        self.assertEqual(len(self.client.get(BASE, headers=self.admin).json()["companies"]), 2)
        bundles = self.client.get(f"{BASE}/bundles", headers=self.admin).json()["bundles"]
        self.assertEqual([(b["id"], b["active"]) for b in bundles], [(2, True), (1, False)])
        self.assertEqual(bundles[0]["note"], "two weeks")
        a = self.client.post(f"{BASE}/bundles/1/activate", headers=self.admin)
        self.assertEqual(a.status_code, 200)
        self.assertIn("week-one", self.client.get(f"{BASE}/FAKE", headers=self.admin).json()["html"])
        self.assertEqual(self.client.get(f"{BASE}/NEWQ", headers=self.admin).status_code, 404)
        self.assertEqual(self.client.post(f"{BASE}/bundles/9/activate",
                                          headers=self.admin).status_code, 404)

    def test_bad_uploads_are_refused(self):
        b = bundle()
        del b["pages"]["ZZZQ"]
        cases = [b]
        b = bundle(); b["pages"]["EXTRA"] = {"html": "<p>x</p>"}; cases.append(b)
        b = bundle(); b["index"]["companies"][0]["ticker"] = "bad ticker!"; cases.append(b)
        b = bundle(); b["index"]["companies"].append(dict(b["index"]["companies"][0])); cases.append(b)
        b = bundle(); b["pages"]["FAKE"]["html"] = "  "; cases.append(b)
        b = bundle(); b["pages"]["FAKE"]["html"] = "x" * (3 * 1024 * 1024 + 1); cases.append(b)
        cases.append({"index": {"companies": []}, "pages": {}})
        for c in cases:
            self.assertEqual(self.upload(c).status_code, 422)
        self.assertIsNone(self.client.get(BASE, headers=self.admin).json()["bundle"])

    def test_blocked_words_from_env_are_refused(self):
        os.environ["COMPANY_PAGES_BLOCKED_TERMS"] = "Partnerco, someone else"
        r = self.upload(bundle(word="talks with PARTNERCO today"))
        self.assertEqual(r.status_code, 422)
        self.assertIn("blocked word", r.json()["detail"])
        self.assertEqual(self.upload(bundle(note="for someone else")).status_code, 422)
        self.assertEqual(self.upload(bundle()).status_code, 200)

    def test_middleware_alone_still_closes_routes(self):
        main.app.dependency_overrides[router_mod.admin_only] = lambda: "bypassed"
        self.upload(bundle(), headers={"X-Admin-Secret": SECRET})
        for h in ({}, self.user):
            r = self.client.get(f"{BASE}/FAKE", headers=h)
            self.assertEqual(r.status_code, 404)
            self.assertNotIn("QZQZ", r.text)

    def test_robots_and_sitemap(self):
        self.upload(bundle())
        robots = self.client.get("/robots.txt").text
        self.assertIn("Disallow: /admin", robots)
        main._sitemap_cache = None
        sm = self.client.get("/sitemap.xml").text
        self.assertNotIn("admin", sm)
        self.assertNotIn("company-pages", sm)
        self.assertNotIn("Fakeco", sm)


class TestCompanyPagesSQLite(_Base, unittest.TestCase):
    pass


class TestCompanyPagesNoTables(unittest.TestCase):
    """Before the migration runs: admin sees 'nothing loaded', upload refused."""

    def test_missing_tables(self):
        from services import company_pages as cp
        engine = create_engine("sqlite://")
        db = sessionmaker(bind=engine)()
        self.assertEqual(cp.list_companies(db), {"bundle": None, "companies": []})
        self.assertIsNone(cp.get_company(db, "FAKE"))
        self.assertEqual(cp.list_bundles(db), [])
        with self.assertRaises(cp.BundleError):
            cp.save_bundle(db, cp.validate_bundle(bundle()), "user:1")
        db.close()


class TestUploadScript(unittest.TestCase):
    """The upload script reads a folder laid out like the page builder's output."""

    def test_folder_to_payload_and_dry_run(self):
        import json
        import tempfile
        from scripts import upload_company_pages as up
        with tempfile.TemporaryDirectory() as d:
            rows = []
            for t, w in (("FAKE", ("2026-11-24", "2026-12-21")), ("ZZZQ", ("2026-11-30", "2026-12-22"))):
                os.makedirs(os.path.join(d, t))
                with open(os.path.join(d, t, "index.html"), "w", encoding="utf-8") as f:
                    f.write(f"<!doctype html><p>{t}</p>")
                with open(os.path.join(d, t, "data.json"), "w", encoding="utf-8") as f:
                    json.dump({"ticker": t}, f)
                rows.append({"ticker": t, "name": t, "statements": 5,
                             "window": {"from": w[0], "to": w[1]},
                             "page": f"{t}/index.html", "data": f"{t}/data.json"})
            with open(os.path.join(d, "index.json"), "w", encoding="utf-8") as f:
                json.dump({"version": 1, "companies": rows}, f)
            payload = up.build_payload(d, note="week 5")
            self.assertEqual(sorted(payload["pages"]), ["FAKE", "ZZZQ"])
            from services import company_pages as cp
            clean = cp.validate_bundle(payload)
            self.assertEqual((clean["window_from"], clean["window_to"]), ("2026-11-24", "2026-12-22"))
            self.assertEqual(clean["pages"][0]["summary"]["window"]["to"], "2026-12-21")
            ready = {"EIDOLUM_ADMIN_SECRET": "x", "COMPANY_PAGES_BLOCKED_TERMS": "nothing-here"}
            with mock.patch.dict(os.environ, ready):
                self.assertEqual(up.main([d, "--dry-run"]), 0)
            os.remove(os.path.join(d, "ZZZQ", "index.html"))
            self.assertEqual(up.main([d, "--dry-run"]), 2)        # a page is missing

    def test_dry_run_flags_missing_secret_and_blocked_words(self):
        """Prevention (12-25): prod had no ADMIN_SECRET and no blocked-words list,
        and the old dry run still said all good."""
        import contextlib
        import io
        from scripts import upload_company_pages as up
        keys = ("EIDOLUM_ADMIN_SECRET", "ADMIN_SECRET", "COMPANY_PAGES_BLOCKED_TERMS")
        cases = [
            ({}, 3, ["ADMIN_SECRET", "COMPANY_PAGES_BLOCKED_TERMS"]),
            ({"COMPANY_PAGES_BLOCKED_TERMS": "a,b"}, 3, ["ADMIN_SECRET"]),
            ({"ADMIN_SECRET": "s3cr3t-value"}, 3, ["COMPANY_PAGES_BLOCKED_TERMS"]),
            ({"EIDOLUM_ADMIN_SECRET": "s3cr3t-value", "COMPANY_PAGES_BLOCKED_TERMS": "  "}, 3,
             ["COMPANY_PAGES_BLOCKED_TERMS"]),
            ({"EIDOLUM_ADMIN_SECRET": "s3cr3t-value", "COMPANY_PAGES_BLOCKED_TERMS": "a"}, 0, []),
        ]
        for env, code, named in cases:
            clean = {k: v for k, v in os.environ.items() if k not in keys}
            clean.update(env)
            out = io.StringIO()
            with mock.patch.dict(os.environ, clean, clear=True), contextlib.redirect_stdout(out):
                self.assertEqual(up.dry_run_gaps(), code, env)
            text = out.getvalue()
            self.assertNotIn("s3cr3t-value", text)            # never print the value
            self.assertEqual(text.count("NOT READY"), len(named), text)
            for n in named:
                self.assertIn(n, text)


class TestOnlyRouterTouchesTables(unittest.TestCase):
    """No search, sitemap, feed or other module may read the private tables."""

    def test_table_names_only_in_service_and_migration(self):
        allowed = {
            os.path.normpath(os.path.join(BACKEND, "services", "company_pages.py")),
            os.path.normpath(MIGRATION),
            os.path.normpath(__file__),
        }
        hits = []
        for root, dirs, files in os.walk(BACKEND):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", ".pytest_cache", "node_modules")]
            for f in files:
                if not f.endswith((".py", ".sql")):
                    continue
                path = os.path.normpath(os.path.join(root, f))
                if path in allowed:
                    continue
                with open(path, encoding="utf-8", errors="ignore") as fh:
                    if re.search(r"(?i)\b(from|join|into|update|table)\s+company_page(s|_bundles)\b", fh.read()):
                        hits.append(path)
        self.assertEqual(hits, [])

    def test_test_ddl_matches_migration_columns(self):
        mig = open(MIGRATION, encoding="utf-8").read()
        for ddl in SQLITE_DDL:
            body = ddl.split("(", 1)[1]
            for line in body.split(","):
                col = line.strip().split(" ")[0]
                if col and col.isidentifier() and col.upper() not in ("PRIMARY", "REFERENCES"):
                    self.assertRegex(mig, rf"\n\s+{col}\s", col)


@unittest.skipUnless(os.getenv("TEST_PG_DSN"), "set TEST_PG_DSN to run on Postgres")
class TestCompanyPagesPostgres(_Base, unittest.TestCase):
    pg = True

    def make_engine(self):
        return create_engine(os.environ["TEST_PG_DSN"])

    def create_tables(self, engine):
        sql = open(MIGRATION, encoding="utf-8").read()
        with engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS company_pages, company_page_bundles, users CASCADE"))
        User.__table__.create(engine)
        with engine.begin() as c:
            c.exec_driver_sql(sql)


if __name__ == "__main__":
    unittest.main()
