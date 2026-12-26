"""Every public GET route carries a per-route rate limit.

On 2026-12-25 four public routes (the disclosure routes) were found with no
limit at all, so any address could read them as fast as it liked. This check
reads the route files and fails when a new public GET route has no
@limiter.limit(...) decorator. A route that should stay unlimited goes in
EXEMPT with the reason.
"""
import ast
import glob
import os
import unittest

BACKEND = os.path.join(os.path.dirname(__file__), "..")

# Full paths (as served) that are fine without a per-route limit.
EXEMPT = {
    "/health": "platform health probe",
    "/api/health": "platform health probe",
    "/sitemap.xml": "cached for 24 h, crawlers need it",
    "/robots.txt": "static text",
    "/api/logo/{ticker}.png": "images, cached by the browser and CDN",
    "/api/features": "feature switches the site reads on every page",
    "/api/public/flags": "feature switches the site reads on every page",
}
# Path prefixes that are admin-only (checked by AdminAuthMiddleware / the route).
ADMIN_PREFIXES = ("/api/admin",)


def _const(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _router_prefix(tree) -> str:
    for node in ast.walk(tree):
        if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                and getattr(node.value.func, "id", None) == "APIRouter"):
            for kw in node.value.keywords:
                if kw.arg == "prefix" and _const(kw.value) is not None:
                    return _const(kw.value)
    return ""


def _mount_prefixes() -> dict:
    """router module name -> prefix it is mounted under (include_router)."""
    src = open(os.path.join(BACKEND, "main.py")).read()
    tree = ast.parse(src)
    alias_to_module = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "routers":
            for a in node.names:
                alias_to_module[a.asname or a.name] = a.name
    mounts = {}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "include_router" and node.args):
            target = node.args[0]
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name):
                module = alias_to_module.get(target.value.id, target.value.id)
                prefix = next((_const(k.value) for k in node.keywords if k.arg == "prefix"), "") or ""
                mounts[module] = prefix
    return mounts


def _unlimited_routes():
    mounts = _mount_prefixes()
    files = [(os.path.join(BACKEND, "main.py"), None)]
    files += [(f, os.path.splitext(os.path.basename(f))[0])
              for f in sorted(glob.glob(os.path.join(BACKEND, "routers", "*.py")))]
    found = []
    for path, module in files:
        tree = ast.parse(open(path).read())
        base = "" if module is None else mounts.get(module)
        if base is None:
            continue  # router file not mounted
        base += "" if module is None else _router_prefix(tree)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                        and dec.func.attr == "get" and isinstance(dec.func.value, ast.Name)
                        and dec.func.value.id in ("router", "app") and dec.args):
                    continue
                full = base + (_const(dec.args[0]) or "")
                limited = any(isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                              and d.func.attr in ("limit", "shared_limit") for d in node.decorator_list)
                if limited or full in EXEMPT or full.startswith(ADMIN_PREFIXES):
                    continue
                found.append(f"{full}  ({os.path.relpath(path, BACKEND)}:{node.lineno} {node.name})")
    return found


class TestPublicRoutesLimited(unittest.TestCase):
    def test_every_public_get_route_has_a_limit(self):
        missing = _unlimited_routes()
        self.assertEqual(missing, [], "Public GET routes with no @limiter.limit(...): add one, "
                         "or add the path to EXEMPT with the reason:\n  " + "\n  ".join(missing))


if __name__ == "__main__":
    unittest.main()
