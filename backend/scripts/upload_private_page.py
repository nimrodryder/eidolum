"""Upload a new version of a private admin page or tool (admin only).

    python scripts/upload_private_page.py <file.html> --slug brief --title "Pre-earnings brief" [--note "text"] [--dry-run]
    python scripts/upload_private_page.py <file.html> --slug brief --title "..." --direct-db

The file is one finished, self-contained HTML page (its own scripts allowed).
The upload becomes the active version of that slug at once; earlier versions
stay stored and can be switched back on. The admin opens it at
/admin/tools/<slug> on the site.

Two ways to send it:
  default      POST to the API with the X-Admin-Secret header, read from
               EIDOLUM_ADMIN_SECRET or ADMIN_SECRET (API base EIDOLUM_API,
               default https://api.eidolum.com). Needs ADMIN_SECRET set on the
               API service too.
  --direct-db  write straight to the database named by DATABASE_PUBLIC_URL or
               DATABASE_URL (e.g. `railway run --service Postgres -- python ...`),
               through the same checks. A production database write: only with
               the owner's OK.
Never pass a secret on the command line.

--dry-run runs the same checks the server runs (size, whole page, blocked
words from COMPANY_PAGES_BLOCKED_TERMS) and sends nothing. It exits 3 when
the checks pass but the admin secret or the blocked-words list is not set.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scripts.upload_company_pages import dry_run_gaps  # noqa: E402
from services.private_pages import PageError, validate_page  # noqa: E402


def build_payload(path: str, slug: str, title: str, note: str = None) -> dict:
    with open(path, encoding="utf-8") as f:
        html = f.read()
    out = {"slug": slug, "title": title, "html": html}
    if note:
        out["note"] = note
    return out


def write_direct(clean: dict) -> dict:
    url = os.getenv("DATABASE_PUBLIC_URL") or os.getenv("DATABASE_URL") or ""
    if not url:
        raise SystemExit("set DATABASE_PUBLIC_URL or DATABASE_URL first")
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):   # name the driver: SQLAlchemy 2.1 defaults to psycopg (v3)
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from services.private_pages import save_page
    engine = create_engine(url)
    try:
        with sessionmaker(bind=engine)() as db:
            return save_page(db, clean, uploaded_by="direct-db")
    finally:
        engine.dispose()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("file")
    ap.add_argument("--slug", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--note")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--direct-db", action="store_true")
    args = ap.parse_args(argv)

    payload = build_payload(args.file, args.slug, args.title, args.note)
    try:
        clean = validate_page(payload)
    except PageError as e:
        print(f"REFUSED: {e}")
        return 2
    print(f"checked: {clean['slug']} \"{clean['title']}\", {clean['bytes']:,} bytes")
    if args.dry_run:
        print("dry run: nothing sent")
        return dry_run_gaps()

    if args.direct_db:
        version = write_direct(clean)
        print(f"stored: version {version['id']} of {version['slug']}, active={version['active']}")
        return 0

    secret = os.getenv("EIDOLUM_ADMIN_SECRET") or os.getenv("ADMIN_SECRET") or ""
    if not secret:
        print("set EIDOLUM_ADMIN_SECRET (or ADMIN_SECRET) first, or use --direct-db")
        return 2
    base = os.getenv("EIDOLUM_API", "https://api.eidolum.com").rstrip("/")
    req = urllib.request.Request(
        f"{base}/api/admin/private-pages",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Admin-Secret": secret,
                 "User-Agent": "eidolum-private-page-upload"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            body = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        print(f"server said {e.code}: {e.read().decode('utf-8', 'replace')[:300]}")
        return 1
    v = body.get("version") or {}
    print(f"stored: version {v.get('id')} of {v.get('slug')}, active={v.get('active')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
