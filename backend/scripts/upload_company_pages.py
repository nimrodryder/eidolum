"""Upload a new set of private company pages (admin only).

    python scripts/upload_company_pages.py <folder> [--note "text"] [--dry-run]

<folder> holds index.json, plus <TICKER>/index.html and <TICKER>/data.json
for each company listed in it (the "page" and "data" paths in index.json
rows are used when present). The upload becomes the active set at once;
the previous set stays stored and can be switched back on.

Auth: the X-Admin-Secret header, read from the EIDOLUM_ADMIN_SECRET
environment variable, or ADMIN_SECRET as the API service has it (so
`railway run --service eidolum -- python scripts/upload_company_pages.py ...`
works). Never pass it on the command line. API base from
EIDOLUM_API (default https://api.eidolum.com).

--dry-run runs the same checks the server runs (sizes, every company has a
page, blocked words from COMPANY_PAGES_BLOCKED_TERMS) and sends nothing.
It exits 3 when the checks pass but the admin secret or the blocked-words
list is not set, so a missing setting shows before upload time.

Loading new weeks of data is only a new upload; no code change.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.company_pages import BundleError, validate_bundle  # noqa: E402


def dry_run_gaps() -> int:
    """After a passing dry run, say what would still stop or weaken the real upload.

    Exit 3 (not 0) when the admin secret is missing, or when no blocked-words
    list is set (so the dry run did not screen partner names). Values are
    never printed, only whether they are set.
    """
    gaps = []
    if not (os.getenv("EIDOLUM_ADMIN_SECRET") or os.getenv("ADMIN_SECRET")):
        gaps.append("EIDOLUM_ADMIN_SECRET / ADMIN_SECRET is not set here: the real "
                    "upload would stop. The API service must have ADMIN_SECRET set too, "
                    "or the route answers 404.")
    if not os.getenv("COMPANY_PAGES_BLOCKED_TERMS", "").strip():
        gaps.append("COMPANY_PAGES_BLOCKED_TERMS is not set here: this dry run did not "
                    "screen for blocked words (partner names).")
    for g in gaps:
        print(f"NOT READY: {g}")
    if gaps:
        return 3
    print("ready: admin secret set, blocked-words list set")
    return 0


def build_payload(folder: str, note: str = None) -> dict:
    with open(os.path.join(folder, "index.json"), encoding="utf-8") as f:
        index = json.load(f)
    pages = {}
    for row in index.get("companies", []):
        t = str(row.get("ticker") or "").strip().upper()
        page_path = os.path.join(folder, row.get("page") or f"{t}/index.html")
        data_path = os.path.join(folder, row.get("data") or f"{t}/data.json")
        entry = {}
        if os.path.exists(page_path):
            with open(page_path, encoding="utf-8") as f:
                entry["html"] = f.read()
        if os.path.exists(data_path):
            with open(data_path, encoding="utf-8") as f:
                entry["data"] = json.load(f)
        pages[t] = entry
    out = {"index": index, "pages": pages}
    if note:
        out["note"] = note
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("folder")
    ap.add_argument("--note")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    payload = build_payload(args.folder, args.note)
    try:
        clean = validate_bundle(payload)
    except BundleError as e:
        print(f"REFUSED: {e}")
        return 2
    print(f"checked: {len(clean['pages'])} companies "
          f"({', '.join(p['ticker'] for p in clean['pages'])}), "
          f"window {clean['window_from']} to {clean['window_to']}")
    if args.dry_run:
        print("dry run: nothing sent")
        return dry_run_gaps()

    secret = os.getenv("EIDOLUM_ADMIN_SECRET") or os.getenv("ADMIN_SECRET") or ""
    if not secret:
        print("set EIDOLUM_ADMIN_SECRET (or ADMIN_SECRET) first")
        return 2
    base = os.getenv("EIDOLUM_API", "https://api.eidolum.com").rstrip("/")
    req = urllib.request.Request(
        f"{base}/api/admin/company-pages/bundles",
        data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "X-Admin-Secret": secret,
                 "User-Agent": "eidolum-company-pages-upload"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            body = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        print(f"server said {e.code}: {e.read().decode('utf-8', 'ignore')[:300]}")
        return 1
    b = body.get("bundle") or {}
    print(f"uploaded: set {b.get('id')} is now active ({b.get('companies')} companies)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
