"""Admin-only check of which address the API sees for a request.

Used once before changing RATE_LIMIT_IP_SOURCE (rate_limit.py): open it
normally, then again with a made-up X-Forwarded-For header, and compare
which candidate stays the same (that one comes from our host, not the caller).
The admin page /admin/address-check on the site does both calls and shows
the answer. It also shows the hourly read budget's busiest visitors this
hour (middleware/read_budget.py), addresses masked, and one line per hour for
the last day, joined from the lines each process saved (so a restart does not
clear it; services/read_budget_store.py).
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from database import get_db

from middleware.auth import _is_admin_request
from middleware import read_budget
from rate_limit import address_candidates, client_ip_key, ip_source
from services import read_budget_store

log = logging.getLogger(__name__)
router = APIRouter(prefix="/admin")


def _day(budget, db) -> list[dict]:
    if budget is None:
        return []
    live = [budget.piece(h) for h in budget.history()]
    saved = []
    if db is not None:
        try:
            saved = read_budget_store.saved_pieces(db)
        except Exception as e:  # the table still shows this process's hours
            log.warning("[read-budget] could not read saved hour lines: %s", type(e).__name__)
    return read_budget_store.merged_hours(saved, live, now=budget.clock())


@router.get("/client-address")
def client_address(request: Request, db: Session = Depends(get_db)):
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
            "hours": _day(budget, db),
            "hours_saved": True,
            "edge_paths_counted": read_budget.count_edge_paths(),
        },
        "data_budget": {
            "mode": read_budget.current_data_mode,
            "mb_per_hour": (budget.data_per_hour // read_budget.MB) if budget and budget.data_per_hour else 0,
            "busiest_this_hour": budget.busiest_data(5) if budget else [],
        },
        "account_depth": _account_depth_status(),
        "calls_budget": {
            "mode": read_budget.current_calls_mode,
            "per_hour": budget.calls.per_hour if budget and budget.calls else 0,
            "per_day": budget.calls.per_day if budget and budget.calls else 0,
            "busiest": budget.calls.busiest(read_budget.mask_address, 5) if budget and budget.calls else [],
        },
    }


def _account_depth_status() -> dict:
    try:
        from services import account_depth
        return account_depth.status()
    except Exception:
        return {}
