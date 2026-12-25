"""Admin-only check of which address the API sees for a request.

Used once before changing RATE_LIMIT_IP_SOURCE (rate_limit.py): open it
normally, then again with a made-up X-Forwarded-For header, and compare
which candidate stays the same (that one comes from our host, not the caller).
"""
from fastapi import APIRouter, HTTPException, Request

from middleware.auth import _is_admin_request
from rate_limit import address_candidates, client_ip_key, ip_source

router = APIRouter(prefix="/admin")


@router.get("/client-address")
def client_address(request: Request):
    if not _is_admin_request(request):
        raise HTTPException(status_code=404, detail="Not found")
    return {
        "source_in_use": ip_source(),
        "key_in_use": client_ip_key(request),
        "candidates": address_candidates(request),
    }
