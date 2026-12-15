"""Anonymous usage pings from the Eidolum MCP plug-in, and an admin view.

POST /api/mcp/usage        {"tool": ..., "mode": "hosted"|"local", "client": ...}
GET  /api/admin/mcp-usage  per-day counts (admin only, via AdminAuthMiddleware)
POST /api/mcp/demand       one gap a plug-in answer hit (services/plugin_demand.py)
GET  /api/admin/plugin-demand  the most-asked gaps (admin only)

Only the tool name, hosted/local and an app family from a fixed list are
kept (see services/mcp_usage.py). No IP, question text or arguments. Gap
notes keep only the gap itself (a name, a symbol, a forecaster id).
"""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from rate_limit import limiter
from services import mcp_usage

router = APIRouter()


class UsagePing(BaseModel):
    tool: str = Field(max_length=64)
    mode: str = Field(max_length=16)
    client: Optional[str] = Field(default=None, max_length=200)


@router.post("/mcp/usage", status_code=204)
@limiter.limit("120/minute")
def mcp_usage_ping(request: Request, ping: UsagePing, db: Session = Depends(get_db)):
    try:
        mcp_usage.record(db, ping.tool, ping.mode, ping.client)
    except Exception as e:  # counting must never break anything
        print(f"[mcp_usage] record failed: {e}", flush=True)
        try:
            db.rollback()
        except Exception:
            pass
    return None


@router.get("/admin/mcp-usage")
def mcp_usage_admin(days: int = Query(30, ge=1, le=366), db: Session = Depends(get_db)):
    rows = mcp_usage.daily_counts(db, days=days)
    return {
        "days": days,
        "total": sum(r["total"] for r in rows),
        "per_day": rows,
        "note": "Counts of tool calls only. No IPs, question text or arguments are stored.",
    }


@router.get("/admin/video-requests")
def video_requests_admin(limit: int = Query(200, ge=1, le=5000), db: Session = Depends(get_db)):
    """Requested YouTube videos Eidolum has not checked yet, most asked first.
    For the YouTube pipeline to pick up. Video ids only: nothing about who asked."""
    from services import video_requests
    rows = video_requests.pending(db, limit=limit)
    return {"count": len(rows), "videos": rows,
            "note": "Public video ids and ask counts only. No IPs or user data are stored."}


GapKind = Literal["name", "ticker", "call", "forecaster"]


class GapNote(BaseModel):
    kind: GapKind
    value: Optional[str] = Field(default=None, max_length=80)
    forecaster_id: Optional[int] = Field(default=None, ge=1)
    ticker: Optional[str] = Field(default=None, max_length=15)
    direction: Optional[Literal["up", "down"]] = None


@router.post("/mcp/demand", status_code=204)
@limiter.limit("60/minute")
def mcp_gap_note(request: Request, note: GapNote, db: Session = Depends(get_db)):
    """A plug-in answer came up short: count what was missing. Only the gap
    itself is kept (services/plugin_demand.py), never the question."""
    from services import plugin_demand
    plugin_demand.record(db, note.kind, note.value, note.forecaster_id,
                         note.ticker, note.direction)
    return None


@router.get("/admin/plugin-demand")
def plugin_demand_admin(
    kind: Optional[GapKind] = None,
    limit: int = Query(200, ge=1, le=5000),
    since_days: Optional[int] = Query(None, ge=1, le=90),
    db: Session = Depends(get_db),
):
    """What plug-in users asked for that Eidolum does not cover yet, most asked first."""
    from services import plugin_demand
    try:
        removed = plugin_demand.purge(db)
    except Exception:
        db.rollback()
        removed = 0
    rows = plugin_demand.pending(db, kind=kind, limit=limit, since_days=since_days)
    return {"count": len(rows), "gaps": rows, "expired_removed": removed,
            "note": "Gaps only (names, symbols, forecaster ids). No question text "
                    "or IPs are stored. Entries expire after 90 days."}
