"""Anonymous usage pings from the Eidolum MCP plug-in, and an admin view.

POST /api/mcp/usage        {"tool": ..., "mode": "hosted"|"local", "client": ...}
GET  /api/admin/mcp-usage  per-day counts (admin only, via AdminAuthMiddleware)

Only the tool name, hosted/local and an app family from a fixed list are
kept (see services/mcp_usage.py). No IP, question text or arguments.
"""
from typing import Optional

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
