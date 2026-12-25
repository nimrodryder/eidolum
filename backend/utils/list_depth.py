"""How deep the site-wide lists can be paged.

A site-wide list (every call, newest first) can be walked page by page to
the very end. People read the newest pages; nobody clicks to page 7,000. So
those lists stop after PUBLIC_LIST_MAX_ROWS rows (default 1,000). Each
expert's and each stock's own page still lists all of their calls.

PUBLIC_LIST_MAX_ROWS=0 turns the cap off.
"""
import os

DEFAULT_MAX_ROWS = 1000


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
