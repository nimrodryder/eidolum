import hashlib
import hmac
import ipaddress
import os

from slowapi import Limiter
from slowapi.util import get_remote_address

# The new site (web/) renders pages on Vercel's servers and reads this API from
# there. Without this, every page render from Vercel shares one or a few IP
# buckets, so a crawler visiting many expert pages would hit the per-IP limits
# for everyone. The site proves who it is with a shared secret header:
#   X-Eidolum-Site-Key: <SITE_SERVER_KEY>
#   X-Eidolum-Visitor-Ip: <the visitor's IP, when the site knows it>
# With a valid key the visitor's IP is the bucket (same as a direct visit).
# Page renders with no visitor (cached pages being refreshed) are spread over
# SITE_RENDER_BUCKETS buckets by address, so the site gets at most that many
# times the normal per-address allowance. SITE_SERVER_KEY unset = off.
SITE_KEY_HEADER = "x-eidolum-site-key"
VISITOR_IP_HEADER = "x-eidolum-visitor-ip"


def _site_key() -> str:
    return os.environ.get("SITE_SERVER_KEY", "").strip()


def _render_buckets() -> int:
    try:
        return max(1, min(100, int(os.environ.get("SITE_RENDER_BUCKETS", "20"))))
    except ValueError:
        return 20


def _forwarded_ip(request) -> str | None:
    try:
        xff = request.headers.get("x-forwarded-for")
        if xff:
            first = xff.split(",")[0].strip()
            if first:
                return first
    except Exception:
        pass
    return None


def site_bucket(request) -> str | None:
    """Bucket for a request from the site's own server, or None if it isn't one."""
    expected = _site_key()
    if not expected:
        return None
    given = request.headers.get(SITE_KEY_HEADER, "")
    if not given or not hmac.compare_digest(given.encode(), expected.encode()):
        return None
    visitor = request.headers.get(VISITOR_IP_HEADER, "").strip()
    if visitor:
        try:
            return str(ipaddress.ip_address(visitor))
        except ValueError:
            pass
    path = request.url.path
    shard = int(hashlib.sha256(path.encode()).hexdigest(), 16) % _render_buckets()
    return f"site-render:{shard}"


def client_ip_key(request):
    """Rate-limit key = the real client IP.

    Railway runs the app behind a proxy and uvicorn is started WITHOUT
    --proxy-headers, so request.client.host is the proxy's IP, not the
    caller's. That makes get_remote_address() collapse every visitor into a
    single shared bucket — so a per-IP limit becomes a global limit. Read the
    real client from X-Forwarded-For (leftmost entry = original client as seen
    by the edge) and fall back to get_remote_address() when the header is
    absent (e.g. local dev) or malformed.

    Requests from the new site's server with a valid site key use the
    visitor's IP instead (see site_bucket above).
    """
    try:
        site = site_bucket(request)
        if site:
            return site
    except Exception:
        pass
    return _forwarded_ip(request) or get_remote_address(request)


limiter = Limiter(key_func=client_ip_key)
