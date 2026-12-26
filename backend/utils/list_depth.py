"""How deep the site-wide lists can be paged.

A site-wide list (every call, newest first) can be walked page by page to
the very end. People read the newest pages; nobody clicks to page 7,000. So
those lists stop after PUBLIC_LIST_MAX_ROWS rows (default 1,000). Each
expert's and each stock's own page still lists all of their calls.

PUBLIC_LIST_MAX_ROWS=0 turns the cap off.

Each expert's own call list (the profile pages and /analysts/{name}/
predictions) can have a cap of its own: PUBLIC_PROFILE_MAX_ROWS (default 0 =
off). With it on, an expert's list stops after that many newest calls, and
/analysts/{name}/predictions answers at most PROFILE_MAX_PAGE rows a request.
The site's profile pages load 25 calls at a time and the plug-in reads the
first 100, so a cap of 1,000 is 40 "load more" presses.
"""
import os

DEFAULT_MAX_ROWS = 1000
PROFILE_MAX_PAGE = 50


def list_max_rows() -> int:
    raw = (os.environ.get("PUBLIC_LIST_MAX_ROWS") or "").strip()
    if not raw:
        return DEFAULT_MAX_ROWS
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_MAX_ROWS


def page_within_depth(page: int, per_page: int, max_rows: int) -> bool:
    """True when the page starts inside the first max_rows rows (0 = no cap)."""
    if not max_rows:
        return True
    return (page - 1) * per_page < max_rows


def profile_max_rows() -> int:
    raw = (os.environ.get("PUBLIC_PROFILE_MAX_ROWS") or "").strip()
    try:
        return max(0, int(raw)) if raw else 0
    except ValueError:
        return 0


def clip_to_depth(offset: int, limit: int, max_rows: int) -> int:
    """Rows to fetch so offset + rows stays inside max_rows (0 = no cap).

    0 means the page starts past the cap: answer it empty."""
    if not max_rows:
        return limit
    return max(0, min(limit, max_rows - offset))
