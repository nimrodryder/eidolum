"""Private company pages: storage and checks (admin only, 2026-12).

A "bundle" is one upload of the whole set: the list (index.json) plus, for
each company, its data (data.json) and its finished page (index.html). The
newest uploaded bundle is the active one; older bundles are kept so an
earlier one can be switched back on. Loading new weeks of data is a new
upload, never a code change.

None of the page content lives in this repository or in the front-end
bundle: it is stored in the database and served only by the admin-only
endpoints in routers/company_pages.py.

Tables (migrations/0031_company_pages.sql):
  company_page_bundles  one row per upload
  company_pages         one row per company per bundle

Until the tables exist every read returns "nothing loaded yet".
"""
import json
import os
import re

from sqlalchemy import text

TICKER_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")
MAX_COMPANIES = 60
MAX_PAGE_BYTES = 3 * 1024 * 1024        # one finished page
MAX_DATA_BYTES = 3 * 1024 * 1024        # one data.json
MAX_TOTAL_BYTES = 40 * 1024 * 1024      # whole upload

# Numbers shown in the list, copied from each index.json row when present.
SUMMARY_FIELDS = ("statements", "videos", "channels", "up", "down", "neither", "unclear")


class BundleError(ValueError):
    """The upload is refused; the message says why."""


def blocked_terms() -> list:
    """Words a page must never contain (e.g. a partner's name).

    Kept in the server's environment (COMPANY_PAGES_BLOCKED_TERMS, comma
    separated), never in the repository, so the list itself stays private.
    """
    raw = os.getenv("COMPANY_PAGES_BLOCKED_TERMS", "")
    return [t.strip().lower() for t in raw.split(",") if len(t.strip()) >= 3]


def _size(s: str) -> int:
    return len(s.encode("utf-8"))


def validate_bundle(payload: dict) -> dict:
    """Check an upload and return it in stored form. Raises BundleError.

    payload = {
      "index": <index.json>,
      "pages": {"MU": {"html": "<!doctype html>...", "data": {...}}, ...},
      "note": "optional free text",
    }
    """
    if not isinstance(payload, dict):
        raise BundleError("upload must be a JSON object")
    index = payload.get("index")
    pages = payload.get("pages")
    if not isinstance(index, dict) or not isinstance(index.get("companies"), list):
        raise BundleError("index.companies is missing")
    if not isinstance(pages, dict) or not pages:
        raise BundleError("pages is missing")
    rows = index["companies"]
    if not rows:
        raise BundleError("index lists no companies")
    if len(rows) > MAX_COMPANIES:
        raise BundleError(f"too many companies ({len(rows)} > {MAX_COMPANIES})")

    out, seen, total = [], set(), 0
    for pos, row in enumerate(rows):
        if not isinstance(row, dict):
            raise BundleError(f"index row {pos} is not an object")
        ticker = str(row.get("ticker") or "").strip().upper()
        if not TICKER_RE.match(ticker):
            raise BundleError(f"index row {pos}: bad ticker {ticker!r}")
        if ticker in seen:
            raise BundleError(f"{ticker} is listed twice")
        seen.add(ticker)
        page = pages.get(ticker)
        if not isinstance(page, dict):
            raise BundleError(f"{ticker}: no page in the upload")
        html = page.get("html")
        if not isinstance(html, str) or not html.strip():
            raise BundleError(f"{ticker}: page html is empty")
        if _size(html) > MAX_PAGE_BYTES:
            raise BundleError(f"{ticker}: page is larger than {MAX_PAGE_BYTES} bytes")
        data = page.get("data")
        if data is not None and not isinstance(data, dict):
            raise BundleError(f"{ticker}: data must be an object")
        data_json = json.dumps(data, ensure_ascii=False) if data is not None else None
        if data_json and _size(data_json) > MAX_DATA_BYTES:
            raise BundleError(f"{ticker}: data is larger than {MAX_DATA_BYTES} bytes")
        name = str(row.get("name") or (data or {}).get("name") or ticker).strip()[:120]
        summary = {k: row[k] for k in SUMMARY_FIELDS
                   if isinstance(row.get(k), (int, float)) and not isinstance(row.get(k), bool)}
        w = row.get("window") if isinstance(row.get("window"), dict) else {}
        if w.get("from") and w.get("to"):
            summary["window"] = {"from": str(w["from"])[:10], "to": str(w["to"])[:10]}
        total += _size(html) + (_size(data_json) if data_json else 0)
        out.append({"ticker": ticker, "name": name, "position": pos,
                    "summary": summary, "data": data_json, "html": html})

    extra = sorted(set(k.upper() for k in pages) - seen)
    if extra:
        raise BundleError(f"pages not in the index: {', '.join(extra[:10])}")
    if total > MAX_TOTAL_BYTES:
        raise BundleError(f"upload is larger than {MAX_TOTAL_BYTES} bytes")

    terms = blocked_terms()
    if terms:
        index_json = json.dumps(index, ensure_ascii=False).lower()
        for p in out:
            hay = (p["html"] + (p["data"] or "") + p["name"]).lower()
            if any(t in hay for t in terms):
                raise BundleError(f"{p['ticker']}: contains a blocked word")
        if any(t in index_json for t in terms) or any(
                t in str(payload.get("note") or "").lower() for t in terms):
            raise BundleError("index or note contains a blocked word")

    # The set's window: index.window, else the widest span of the rows' windows.
    window = index.get("window") if isinstance(index.get("window"), dict) else {}
    if not (window.get("from") and window.get("to")):
        spans = [p["summary"]["window"] for p in out if "window" in p["summary"]]
        if spans:
            window = {"from": min(w["from"] for w in spans), "to": max(w["to"] for w in spans)}
    return {
        "note": str(payload.get("note") or "")[:500] or None,
        "generated_at": str(index.get("generated_at") or "")[:40] or None,
        "window_from": str(window.get("from") or "")[:10] or None,
        "window_to": str(window.get("to") or "")[:10] or None,
        "pages": out,
    }


def _tables_ready(db) -> bool:
    try:
        db.execute(text("SELECT 1 FROM company_page_bundles WHERE 1 = 0"))
        return True
    except Exception:
        db.rollback()
        return False


def _bundle_row(r) -> dict:
    return {
        "id": r.id,
        "uploaded_at": r.uploaded_at.isoformat() if hasattr(r.uploaded_at, "isoformat") else r.uploaded_at,
        "uploaded_by": r.uploaded_by,
        "note": r.note,
        "generated_at": r.generated_at,
        "window": {"from": r.window_from, "to": r.window_to},
        "companies": r.n_pages,
        "active": bool(r.is_active),
    }


_BUNDLE_COLS = ("id, uploaded_at, uploaded_by, note, generated_at, window_from, "
                "window_to, n_pages, is_active")


def save_bundle(db, clean: dict, uploaded_by: str) -> dict:
    """Store a checked upload as a new bundle and make it the active one."""
    if not _tables_ready(db):
        raise BundleError("company page tables are not created yet (migration 0031)")
    try:
        new_id = db.execute(text(
            "INSERT INTO company_page_bundles "
            "(uploaded_by, note, generated_at, window_from, window_to, n_pages, is_active) "
            "VALUES (:by, :note, :gen, :wf, :wt, :n, :active) RETURNING id"),
            {"by": uploaded_by[:80], "note": clean["note"], "gen": clean["generated_at"],
             "wf": clean["window_from"], "wt": clean["window_to"],
             "n": len(clean["pages"]), "active": False}).scalar()
        for p in clean["pages"]:
            db.execute(text(
                "INSERT INTO company_pages "
                "(bundle_id, ticker, name, position, summary, data, html) "
                "VALUES (:b, :t, :name, :pos, :summary, :data, :html)"),
                {"b": new_id, "t": p["ticker"], "name": p["name"], "pos": p["position"],
                 "summary": json.dumps(p["summary"]), "data": p["data"], "html": p["html"]})
        _activate(db, new_id)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return get_bundle(db, new_id)


def _activate(db, bundle_id: int) -> None:
    db.execute(text("UPDATE company_page_bundles SET is_active = (id = :id)"), {"id": bundle_id})


def activate_bundle(db, bundle_id: int):
    """Switch an earlier bundle back on. Returns the bundle or None."""
    if not _tables_ready(db) or get_bundle(db, bundle_id) is None:
        return None
    _activate(db, bundle_id)
    db.commit()
    return get_bundle(db, bundle_id)


def get_bundle(db, bundle_id: int):
    r = db.execute(text(f"SELECT {_BUNDLE_COLS} FROM company_page_bundles WHERE id = :id"),
                   {"id": bundle_id}).first()
    return _bundle_row(r) if r else None


def list_bundles(db, limit: int = 20) -> list:
    if not _tables_ready(db):
        return []
    rows = db.execute(text(f"SELECT {_BUNDLE_COLS} FROM company_page_bundles "
                           "ORDER BY id DESC LIMIT :n"), {"n": limit}).fetchall()
    return [_bundle_row(r) for r in rows]


def active_bundle(db):
    if not _tables_ready(db):
        return None
    r = db.execute(text(f"SELECT {_BUNDLE_COLS} FROM company_page_bundles "
                        "WHERE is_active ORDER BY id DESC LIMIT 1")).first()
    return _bundle_row(r) if r else None


def list_companies(db) -> dict:
    """The list page: active bundle + one short row per company (no page text)."""
    bundle = active_bundle(db)
    if bundle is None:
        return {"bundle": None, "companies": []}
    rows = db.execute(text(
        "SELECT ticker, name, summary FROM company_pages WHERE bundle_id = :b "
        "ORDER BY position, ticker"), {"b": bundle["id"]}).fetchall()
    return {"bundle": bundle, "companies": [
        {"ticker": r.ticker, "name": r.name, **(json.loads(r.summary) if r.summary else {})}
        for r in rows]}


def get_company(db, ticker: str, with_data: bool = False):
    """One company's finished page from the active bundle, or None."""
    ticker = (ticker or "").strip().upper()
    if not TICKER_RE.match(ticker):
        return None
    bundle = active_bundle(db)
    if bundle is None:
        return None
    r = db.execute(text(
        "SELECT ticker, name, summary, data, html FROM company_pages "
        "WHERE bundle_id = :b AND ticker = :t"), {"b": bundle["id"], "t": ticker}).first()
    if r is None:
        return None
    out = {"ticker": r.ticker, "name": r.name,
           "summary": json.loads(r.summary) if r.summary else {},
           "html": r.html, "bundle": bundle}
    if with_data:
        out["data"] = json.loads(r.data) if r.data else None
    return out
