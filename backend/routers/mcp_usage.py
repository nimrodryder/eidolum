"""Anonymous usage pings from the Eidolum MCP plug-in, and an admin view.

POST /api/mcp/usage        {"tool": ..., "mode": "hosted"|"local", "client": ...,
                            "outcome", "input_kind", "cards", "version", "test",
                            "case": {public arguments, only when the call went wrong}}
GET  /api/admin/mcp-usage  per-day counts (admin only, via AdminAuthMiddleware)
GET  /api/admin/mcp-items  most-asked catalogue items, 3+ asks only (admin only)
GET  /api/admin/plugin-failures         kept failure cases (for the nightly replay)
POST /api/admin/plugin-failures/replay  the replay's results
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
from services import mcp_items, mcp_usage

router = APIRouter()


class UsagePing(BaseModel):
    tool: str = Field(max_length=64)
    mode: str = Field(max_length=16)
    client: Optional[str] = Field(default=None, max_length=200)
    # Since plug-in 0.24.2; all from closed lists (services/mcp_usage.py).
    outcome: Optional[str] = Field(default=None, max_length=16)
    input_kind: Optional[str] = Field(default=None, max_length=20)
    cards: Optional[str] = Field(default=None, max_length=10)
    version: Optional[str] = Field(default=None, max_length=16)
    test: Optional[bool] = None
    # Public arguments of a call that went wrong (services/plugin_failures.py
    # keeps only symbols, numeric ids, fixed sectors, periods and switches).
    case: Optional[dict] = None
    # Part I (2026-12-20). What the answer was about: one item of ours
    # (services/mcp_items.py checks it), counted apart from everything above.
    item_kind: Optional[str] = Field(default=None, max_length=16)
    item: Optional[str] = Field(default=None, max_length=64)
    # A portfolio check as numbers only (closed lists).
    pf_size: Optional[str] = Field(default=None, max_length=8)
    pf_answered: Optional[str] = Field(default=None, max_length=8)
    # G6: the portfolio window and which ready-made prompt was opened.
    pf_window: Optional[str] = Field(default=None, max_length=8)
    prompt: Optional[str] = Field(default=None, max_length=32)


@router.post("/mcp/usage", status_code=204)
@limiter.limit("120/minute")
def mcp_usage_ping(request: Request, ping: UsagePing, db: Session = Depends(get_db)):
    try:
        mcp_usage.record(db, ping.tool, ping.mode, ping.client, outcome=ping.outcome,
                         input_kind=ping.input_kind, cards=ping.cards,
                         version=ping.version, test=bool(ping.test),
                         pf_size=ping.pf_size, pf_answered=ping.pf_answered,
                         pf_window=ping.pf_window, prompt=ping.prompt)
    except Exception as e:  # counting must never break anything
        print(f"[mcp_usage] record failed: {e}", flush=True)
        try:
            db.rollback()
        except Exception:
            pass
    if (ping.item_kind and ping.item and not ping.test and ping.mode in mcp_usage.MODES
            and ping.tool in mcp_usage.TOOLS and ping.tool not in mcp_items.NO_ITEM_TOOLS):
        mcp_items.record(db, ping.item_kind, ping.item)  # never raises
    if (ping.case is not None and not ping.test and ping.mode in mcp_usage.MODES
            and ping.outcome in mcp_usage.OUTCOMES):
        from services import plugin_failures
        plugin_failures.record(db, ping.tool, ping.outcome, ping.case)
    return None


@router.get("/admin/mcp-usage")
def mcp_usage_admin(days: int = Query(30, ge=1, le=366), db: Session = Depends(get_db)):
    rows = mcp_usage.daily_counts(db, days=days)
    return {
        "days": days,
        "total": sum(r["total"] for r in rows),
        "per_day": rows,
        "failing_tools_yesterday": mcp_usage.failing_tools(db),
        "note": "Counts of tool calls only. No IPs, question text or arguments are stored.",
    }


@router.get("/admin/mcp-items")
def mcp_items_admin(days: int = Query(7, ge=1, le=90), db: Session = Depends(get_db)):
    """What plug-in answers were about most (stocks, forecaster ids, boards,
    candidate ids). Only items with 3+ asks in the window are shown."""
    return {"days": days, "minimum": mcp_items.SHOW_MIN, "top": mcp_items.top(db, days=days),
            "note": "Catalogue items only, one counter per item per day. No time, app, "
                    "outcome, IP or typed text is stored next to them. Kept 90 days."}


@router.get("/admin/plugin-failures")
def plugin_failures_admin(limit: int = Query(500, ge=1, le=2000), db: Session = Depends(get_db)):
    """Plug-in calls that went wrong, with public arguments only, for the
    nightly replay (.github/workflows/mcp-replay-failures.yml)."""
    from services import plugin_failures
    try:
        removed = plugin_failures.purge(db)
    except Exception:
        db.rollback()
        removed = 0
    rows = plugin_failures.cases(db, limit=limit)
    return {"count": len(rows), "cases": rows, "expired_removed": removed,
            "note": "Public arguments only (symbols, numeric ids, fixed sectors, periods). "
                    "No names, question text or IPs. Cases expire after 90 days."}


class ReplayResult(BaseModel):
    id: str = Field(max_length=16)
    outcome: str = Field(max_length=16)


class ReplayReport(BaseModel):
    results: list[ReplayResult] = Field(default_factory=list, max_length=2000)


@router.post("/admin/plugin-failures/replay")
def plugin_failures_replay(report: ReplayReport, db: Session = Depends(get_db)):
    from services import plugin_failures
    return plugin_failures.save_replay(db, [r.model_dump() for r in report.results])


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
    # "request": sent by the plug-in's request page after the person pressed
    # Send. A name is kept only with it (services/plugin_demand.py).
    via: Optional[Literal["request"]] = None


@router.post("/mcp/demand", status_code=204)
@limiter.limit("60/minute")
def mcp_gap_note(request: Request, note: GapNote, db: Session = Depends(get_db)):
    """A plug-in answer came up short: count what was missing. Only the gap
    itself is kept (services/plugin_demand.py), never the question."""
    from services import plugin_demand
    plugin_demand.record(db, note.kind, note.value, note.forecaster_id,
                         note.ticker, note.direction, via=note.via)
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
