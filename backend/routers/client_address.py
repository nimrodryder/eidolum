"""Admin-only check of which address the API sees for a request.

Used once before changing RATE_LIMIT_IP_SOURCE (rate_limit.py): open it
normally, then again with a made-up X-Forwarded-For header, and compare
which candidate stays the same (that one comes from our host, not the caller).
The admin page /admin/address-check on the site does both calls and shows
the answer. It also shows the hourly read budget's busiest visitors this
hour (middleware/read_budget.py), addresses masked.
"""
from fastapi import APIRouter, HTTPException, Request

from middleware.auth import _is_admin_request
from middleware import read_budget
from rate_limit import address_candidates, client_ip_key, ip_source

router = APIRouter(prefix="/admin")


@router.get("/client-address")
def client_address(request: Request):
    if not _is_admin_request(request):
        raise HTTPException(status_code=404, detail="Not found")
    budget = read_budget.current_budget
    return {
        "source_in_use": ip_source(),
        "key_in_use": client_ip_key(request),
        "candidates": address_candidates(request),
        "budget": {
            "mode": read_budget.current_mode,
            "per_hour": budget.per_hour if budget else 0,
            "visitors_over": budget.over_budget() if budget else 0,
            "busiest_this_hour": budget.busiest(5) if budget else [],
            "counting_since": int(budget.started) if budget else None,
            "hours": budget.history() if budget else [],
        },
    }
