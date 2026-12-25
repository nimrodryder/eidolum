"""Weekly quality sample: a fixed random draw of last week's new calls.

Why (2026-12-22): a hand read found that only ~30% of stored YouTube calls
were real forecasts, and nothing measured it week to week. Each week a
reader (Claude on Nimrod's plan, $0) labels a small random sample of the
calls that were added that week, so a drop in quality shows within a week.

What this module does: pick the sample. Nothing here writes to the DB.

- Frame: calls created in the 7 days before ``end`` (UTC midnight), from
  the sources where an AI read free speech or text (YouTube, X, Reddit,
  StockTwits, newsletters, Bluesky). Wall St analyst ratings are left out:
  they are structured data, not speech.
- "kept": calls a regular user can see (same visibility rules as a
  forecaster's record on a stock).
- "hidden_by_judge": calls the prediction judge hid. A smaller draw, so we
  also learn how many real forecasts the filter throws away.
- The draw is fixed by the seed: the same ``end`` always gives the same
  rows, so anyone can re-draw it and check.
- At most ``cap`` rows per forecaster (calls cluster by channel).
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta

from sqlalchemy import text as sql_text

SPEECH_SOURCE_TYPES = ("youtube", "x", "twitter", "reddit", "stocktwits", "newsletter", "bluesky")
JUDGE_MARK_LIKE = "%[prediction_judge_%"
DEFAULT_KEPT = 30
DEFAULT_HIDDEN = 10
CONTEXT_CHARS = 600       # transcript shown on each side of the quote
MAX_CANDIDATES = 20000    # safety bound on one week's frame


def window_for(end: date) -> tuple[datetime, datetime]:
    """The 7 days before ``end`` (exclusive), as UTC datetimes."""
    stop = datetime(end.year, end.month, end.day)
    return stop - timedelta(days=7), stop


def parse_end(value: str | None, today: date | None = None) -> date:
    """``end`` from the query string; default = the most recent Sunday
    (so a run on Sunday covers Sunday..Saturday of the week before)."""
    if value:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("end must be YYYY-MM-DD")
        return date.fromisoformat(value)
    today = today or datetime.utcnow().date()
    return today - timedelta(days=(today.weekday() + 1) % 7)


def seed_for(end: date) -> str:
    return f"eidolum-quality-{end.isoformat()}"


def order_key(seed: str, pid: int) -> str:
    return hashlib.sha256(f"{seed}:{pid}".encode()).hexdigest()


def pick_with_cap(rows: list[dict], n: int, cap: int, seed: str) -> list[dict]:
    """Rows in seeded random order, at most ``cap`` per forecaster, first ``n``."""
    picked, per = [], {}
    for r in sorted(rows, key=lambda r: order_key(seed, r["id"])):
        f = r.get("forecaster_id")
        if per.get(f, 0) >= cap:
            continue
        per[f] = per.get(f, 0) + 1
        picked.append(r)
        if len(picked) >= n:
            break
    return picked


def excerpt(transcript: str | None, quote: str | None, chars: int = CONTEXT_CHARS) -> tuple[str | None, bool]:
    """Transcript around the quote and whether the quote was found in it.
    Never falls back to the start of the transcript: a wrong excerpt would
    mislead the reader."""
    if not transcript or not quote:
        return None, False
    probe = quote.strip()[:100]
    idx = transcript.find(probe)
    if idx < 0:
        idx = transcript.lower().find(probe.lower())
    if idx < 0:
        return None, False
    start = max(0, idx - chars)
    stop = min(len(transcript), idx + len(quote) + chars)
    return (("…" if start else "") + transcript[start:stop]
            + ("…" if stop < len(transcript) else "")), True


def _visible_sql(alias: str = "p") -> str:
    from services.prediction_visibility import stock_record_filter_sql
    return stock_record_filter_sql(alias)


def _frame(db, start: datetime, stop: datetime, hidden: bool) -> list[dict]:
    types = ", ".join(f"'{t}'" for t in SPEECH_SOURCE_TYPES)
    if hidden:
        cond = "AND COALESCE(p.evaluation_summary, '') LIKE :mark"
    else:
        cond = _visible_sql("p")
    rows = db.execute(sql_text(f"""
        SELECT p.id, p.forecaster_id
        FROM predictions p
        WHERE p.created_at >= :a AND p.created_at < :b
          AND p.source_type IN ({types})
          {cond}
        LIMIT {MAX_CANDIDATES}
    """), {"a": start, "b": stop, "mark": JUDGE_MARK_LIKE}).mappings().all()
    return [dict(r) for r in rows]


_DETAIL_SQL = """
    SELECT p.id, p.source_type, p.ticker, p.direction, p.target_price,
           p.window_days, p.source_url, p.created_at, p.prediction_date,
           COALESCE(p.source_verbatim_quote, p.exact_quote) AS quote,
           f.name AS forecaster, p.forecaster_id,
           vt.transcript_text, vt.video_title, vt.video_publish_date
    FROM predictions p
    LEFT JOIN forecasters f ON f.id = p.forecaster_id
    LEFT JOIN video_transcripts vt ON vt.video_id =
        COALESCE(p.transcript_video_id, SUBSTRING(p.source_platform_id FROM 4 FOR 11))
        AND p.source_type = 'youtube'
    WHERE p.id = ANY(:ids)
"""


def build_sample(db, end: date, n_kept: int = DEFAULT_KEPT, n_hidden: int = DEFAULT_HIDDEN) -> dict:
    """The week's sample. ``items`` carry no verdict (label them blind);
    ``key`` maps each id to kept / hidden_by_judge."""
    start, stop = window_for(end)
    seed = seed_for(end)
    kept_frame = _frame(db, start, stop, hidden=False)
    hidden_frame = _frame(db, start, stop, hidden=True)
    kept = pick_with_cap(kept_frame, n_kept, cap=max(1, n_kept // 10), seed=seed)
    hid = pick_with_cap(hidden_frame, n_hidden, cap=max(1, n_hidden // 5), seed=seed)
    key = {r["id"]: "kept" for r in kept}
    key.update({r["id"]: "hidden_by_judge" for r in hid})

    items = []
    if key:
        rows = db.execute(sql_text(_DETAIL_SQL), {"ids": list(key)}).mappings().all()
        for r in rows:
            ctx, found = excerpt(r["transcript_text"], r["quote"])
            vpub = r["video_publish_date"]
            items.append({
                "id": r["id"],
                "source_type": r["source_type"],
                "forecaster": r["forecaster"],
                "ticker": r["ticker"],
                "stored_direction": r["direction"],
                "target_price": float(r["target_price"]) if r["target_price"] is not None else None,
                "window_days": r["window_days"],
                "source_url": r["source_url"],
                "quote": r["quote"],
                "transcript_context": ctx,
                "quote_found_in_transcript": found if r["source_type"] == "youtube" else None,
                "video_title": r["video_title"],
                "video_publish_date": vpub.isoformat() if vpub else None,
                "stored_call_date": r["prediction_date"].isoformat() if r["prediction_date"] else None,
            })
        # Mixed, seeded order so position does not give away the group.
        items.sort(key=lambda it: order_key(seed + ":order", it["id"]))

    return {
        "end": end.isoformat(),
        "window_utc": [start.isoformat(), stop.isoformat()],
        "seed": seed,
        "frame": {
            "source_types": list(SPEECH_SOURCE_TYPES),
            "kept_rows": len(kept_frame),
            "hidden_by_judge_rows": len(hidden_frame),
            "per_forecaster_cap": {"kept": max(1, n_kept // 10), "hidden_by_judge": max(1, n_hidden // 5)},
        },
        "items": items,
        "key": {str(k): v for k, v in key.items()},
    }
