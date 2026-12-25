"""Private admin pages and tools: storage and checks (admin only, 2026-12).

A private page is one finished, self-contained HTML file (it may carry its own
scripts, like the pre-earnings brief tool) kept under a short name ("slug").
Each upload is a new version of that slug and becomes its active version at
once; earlier versions are kept so one can be switched back on. Updating the
content is a new upload, never a code change.

None of the content lives in this repository or in the front-end bundle: it
is stored in the database and served only by the admin-only endpoints in
routers/private_pages.py. The site shows it in a sandboxed frame with no
access to the site itself (no cookies, no storage, no signed-in calls).

Table (migrations/0033_private_pages.sql): admin_private_pages, one row per
version. Until it exists every read returns "nothing loaded yet".
"""
import re

from sqlalchemy import text

from services.company_pages import blocked_terms

SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,39}$")
MAX_HTML_BYTES = 3 * 1024 * 1024
MAX_TITLE = 120
MAX_NOTE = 500


class PageError(ValueError):
    """The upload is refused; the message says why."""


def validate_page(payload: dict) -> dict:
    """Check an upload and return it in stored form. Raises PageError.

    payload = {"slug": "brief", "title": "Pre-earnings brief",
               "html": "<!DOCTYPE html>...", "note": "optional"}
    """
    if not isinstance(payload, dict):
        raise PageError("upload must be a JSON object")
    slug = str(payload.get("slug") or "").strip()
    if not SLUG_RE.match(slug):
        raise PageError("slug must be 2-40 lower-case letters, digits or dashes")
    title = str(payload.get("title") or "").strip()
    if not title:
        raise PageError("title is missing")
    if len(title) > MAX_TITLE:
        raise PageError(f"title is longer than {MAX_TITLE} characters")
    html = payload.get("html")
    if not isinstance(html, str) or not html.strip():
        raise PageError("html is missing")
    size = len(html.encode("utf-8"))
    if size > MAX_HTML_BYTES:
        raise PageError(f"html is too big ({size} bytes > {MAX_HTML_BYTES})")
    if not re.match(r"\s*(<!doctype html|<html)", html, re.I):
        raise PageError("html must be a whole page (start with <!DOCTYPE html> or <html>)")
    note = payload.get("note")
    note = str(note).strip()[:MAX_NOTE] if note else None
    hay = f"{title}\n{html}\n{note or ''}".lower()
    for term in blocked_terms():
        if term in hay:
            raise PageError("the upload contains a blocked word")
    return {"slug": slug, "title": title, "html": html, "note": note, "bytes": size}


def _table_ready(db) -> bool:
    try:
        db.execute(text("SELECT 1 FROM admin_private_pages WHERE 1 = 0"))
        return True
    except Exception:
        db.rollback()
        return False


_COLS = "id, slug, title, note, n_bytes, uploaded_at, uploaded_by, is_active"


def _row(r) -> dict:
    return {
        "id": r.id,
        "slug": r.slug,
        "title": r.title,
        "note": r.note,
        "bytes": r.n_bytes,
        "uploaded_at": r.uploaded_at.isoformat() if hasattr(r.uploaded_at, "isoformat") else r.uploaded_at,
        "uploaded_by": r.uploaded_by,
        "active": bool(r.is_active),
    }


def _activate(db, slug: str, version_id: int) -> None:
    db.execute(text("UPDATE admin_private_pages SET is_active = (id = :id) WHERE slug = :slug"),
               {"id": version_id, "slug": slug})


def save_page(db, clean: dict, uploaded_by: str) -> dict:
    """Store a checked upload as a new version of its slug and make it active."""
    if not _table_ready(db):
        raise PageError("private pages table is not created yet (migration 0033)")
    try:
        new_id = db.execute(text(
            "INSERT INTO admin_private_pages "
            "(slug, title, html, note, n_bytes, uploaded_by, is_active) "
            "VALUES (:slug, :title, :html, :note, :n, :by, :active) RETURNING id"),
            {"slug": clean["slug"], "title": clean["title"], "html": clean["html"],
             "note": clean["note"], "n": clean["bytes"], "by": uploaded_by[:80],
             "active": False}).scalar()
        _activate(db, clean["slug"], new_id)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return get_version(db, clean["slug"], new_id)


def get_version(db, slug: str, version_id: int):
    if not _table_ready(db):
        return None
    r = db.execute(text(f"SELECT {_COLS} FROM admin_private_pages WHERE id = :id AND slug = :slug"),
                   {"id": version_id, "slug": slug}).fetchone()
    return _row(r) if r else None


def activate_version(db, slug: str, version_id: int):
    """Switch an earlier version back on. Returns it, or None."""
    if get_version(db, slug, version_id) is None:
        return None
    _activate(db, slug, version_id)
    db.commit()
    return get_version(db, slug, version_id)


def deactivate(db, slug: str) -> int:
    """Turn a page off (nothing deleted). Returns how many rows were active."""
    if not _table_ready(db):
        return 0
    n = db.execute(text("UPDATE admin_private_pages SET is_active = FALSE "
                        "WHERE slug = :slug AND is_active"), {"slug": slug}).rowcount
    db.commit()
    return n


def list_pages(db) -> dict:
    """The active version of every slug (no html)."""
    if not _table_ready(db):
        return {"pages": []}
    rows = db.execute(text(f"SELECT {_COLS} FROM admin_private_pages "
                           "WHERE is_active ORDER BY title, slug")).fetchall()
    return {"pages": [_row(r) for r in rows]}


def list_versions(db, slug: str, limit: int = 20) -> list:
    if not _table_ready(db):
        return []
    rows = db.execute(text(f"SELECT {_COLS} FROM admin_private_pages WHERE slug = :slug "
                           "ORDER BY id DESC LIMIT :lim"), {"slug": slug, "lim": limit}).fetchall()
    return [_row(r) for r in rows]


def get_page(db, slug: str):
    """The active version of one slug, with its html. None if there is none."""
    if not SLUG_RE.match(slug or "") or not _table_ready(db):
        return None
    r = db.execute(text(f"SELECT {_COLS}, html FROM admin_private_pages "
                        "WHERE slug = :slug AND is_active ORDER BY id DESC LIMIT 1"),
                   {"slug": slug}).fetchone()
    if not r:
        return None
    out = _row(r)
    out["html"] = r.html
    return out
