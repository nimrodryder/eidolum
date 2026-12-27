"""Every public GET route that hands out quotes or source links is metered.

On 2026-12-27 the per-stock route (/api/asset/{ticker}/consensus, up to 70
calls with quote and link per ask) was found outside both per-visitor meters,
because it sits on the edge-proxy list. This check reads the route files and
fails when a public GET route whose code returns exact_quote or source_url is
not on the call data meter (read_budget.is_data_path, edge paths included) and
not in QUOTE_EXEMPT with the reason.

It reads only the route function's own code, so a route that builds rows in a
helper is not seen; keep helpers' routes on the meter by hand.
"""
import ast
import glob
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from test_public_routes_limited import (  # noqa: E402
    ADMIN_PREFIXES, BACKEND, _const, _mount_prefixes, _router_prefix,
)
from middleware.read_budget import is_data_path  # noqa: E402

QUOTE_EXEMPT = {
    "/api/activity/recent-predictions": "newest calls feed, fixed short list",
    "/api/activity/recently-scored": "newest scored feed, fixed short list",
    "/api/activity/expiring": "calls ending soon, fixed short list",
    "/api/predictions/today": "today's calls, capped feed",
    "/api/predictions/recent": "feed capped at the newest 1,000 rows (PUBLIC_LIST_MAX_ROWS)",
    "/api/forecaster/{forecaster_id}/latest-quote": "one row per ask",
    "/api/forecaster/{forecaster_id}/positions": "holdings, no call rows",
}


def _quote_routes():
    mounts = _mount_prefixes()
    found = []
    for path in sorted(glob.glob(os.path.join(BACKEND, "routers", "*.py"))):
        module = os.path.splitext(os.path.basename(path))[0]
        base = mounts.get(module)
        if base is None:
            continue
        src = open(path).read()
        tree = ast.parse(src)
        base += _router_prefix(tree)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                        and dec.func.attr == "get" and getattr(dec.func.value, "id", "") in ("router", "app")
                        and dec.args):
                    continue
                full = base + (_const(dec.args[0]) or "")
                if full.startswith(ADMIN_PREFIXES):
                    continue
                body = ast.get_source_segment(src, node) or ""
                if "exact_quote" in body or "source_url" in body:
                    found.append((full, f"{os.path.relpath(path, BACKEND)}:{node.lineno}"))
    return found


class TestQuoteRoutesMetered(unittest.TestCase):
    def test_quote_routes_are_metered_or_exempt(self):
        routes = _quote_routes()
        self.assertGreater(len(routes), 5)  # the scan itself still finds routes
        missing = [f"{full}  ({where})" for full, where in routes
                   if full not in QUOTE_EXEMPT and not is_data_path(re.sub(r"\{[^}]+\}", "X", full), True)]
        self.assertEqual(missing, [], "Routes that return quotes/links but are not on the call data meter: "
                         "add them to read_budget._DATA_RE (or _EDGE_DATA_RE), or to QUOTE_EXEMPT with the "
                         "reason:\n  " + "\n  ".join(missing))

    def test_exempt_list_has_no_stale_entries(self):
        seen = {full for full, _ in _quote_routes()}
        self.assertEqual(sorted(set(QUOTE_EXEMPT) - seen), [])


if __name__ == "__main__":
    unittest.main()
