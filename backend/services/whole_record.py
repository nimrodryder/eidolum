"""One verdict per forecaster, on their whole record ("proven record").

Nimrod, 2026-12-16: a reader wants to know whom to listen to, so every card
gives one plain verdict, and the verdict must not change from board to board.
Before this, each board judged a person on its own slice: on the 2025 board
Asiya Merchant (74 checked calls over two years, #1 on the 2-year board) had
only 18 checked calls inside 2025, so she was left off as "not proven", and on
the most-accurate board Richard Davis (121 checked calls) read "not proven"
because he made one call to rise in the last two years.

Now the verdict is decided on the whole history, and a board's period or
filter only decides what a person is ranked on:

  proven     30+ checked calls, right at least half the time (a close call
             counts half), and the stocks they said would rise beat the S&P
             500 over 13 weeks on average, on 30+ such calls
  weak       enough calls, but under half right or behind the S&P 500
  not_proven fewer than 30 checked calls, or fewer than 30 calls to rise with
             a 13-week result

The counts are the profile's own: right / close / wrong over every checked
call (routers/forecasters.py prediction_counts), and the career 13-week
numbers of /api/forecaster/{id}/track-record (every call to rise whose 13
weeks are over). Two grouped queries over the whole table, so the answer is
built once and kept for CACHE_S; boards are built off the request
(services/heavy_cache), where the 30 s statement limit applies.
"""
from __future__ import annotations

import threading
import time

from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session

MIN_CHECKED = 30
MIN_ACCURACY = 50.0
MIN_UP_CALLS = 30
CACHE_S = 6 * 3600

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "records": None}


def verdict(checked: int, accuracy: float | None, up_calls: int, above: float | None) -> str:
    """The rule above, on plain numbers (accuracy in percent)."""
    if checked < MIN_CHECKED or accuracy is None:
        return "not_proven"
    if accuracy < MIN_ACCURACY:
        return "weak"
    if up_calls < MIN_UP_CALLS or above is None:
        return "not_proven"
    return "proven" if above > 0 else "weak"


def _build(db: Session) -> dict:
    from routers.leaderboard import _HEDGED_NA, _YT_VIS_BARE, _leaderboard_filter_clauses
    from services.alpha_rank import ALPHA_TABLE

    out: dict = {}
    for fid, right, close, wrong in db.execute(sql_text(f"""
        SELECT forecaster_id,
               SUM(CASE WHEN outcome IN ('hit','correct') THEN 1 ELSE 0 END),
               SUM(CASE WHEN outcome = 'near' THEN 1 ELSE 0 END),
               SUM(CASE WHEN outcome IN ('miss','incorrect') THEN 1 ELSE 0 END)
        FROM predictions
        WHERE forecaster_id IS NOT NULL
          AND outcome IN ('hit','near','miss','correct','incorrect')
          AND {_YT_VIS_BARE}{_HEDGED_NA}
        GROUP BY forecaster_id
    """)).fetchall():
        right, close, wrong = int(right or 0), int(close or 0), int(wrong or 0)
        checked = right + close + wrong
        out[int(fid)] = {
            "checked_calls": checked, "right": right, "close": close, "wrong": wrong,
            "accuracy_pct": round((right + 0.5 * close) / checked * 100, 1) if checked else None,
            "up_calls_measured": 0, "avg_13_week_stock_return_pct": None,
            "avg_13_week_sp500_return_pct": None, "avg_13_week_return_above_sp500_pct": None,
        }

    built = _leaderboard_filter_clauses(db, scored_only=False)
    if built is not None:
        where_clauses, params, _ = built
        where = " AND ".join(where_clauses + ["p.direction = 'bullish'", "a.window_close <= CURRENT_DATE"])
        for fid, n, stock, spy in db.execute(sql_text(f"""
            SELECT p.forecaster_id, COUNT(*), AVG(a.stock_return), AVG(a.spy_return)
            FROM {ALPHA_TABLE} a
            JOIN predictions p ON p.id = a.prediction_id
            WHERE {where}
            GROUP BY p.forecaster_id
        """), params).fetchall():
            rec = out.get(int(fid))
            if rec is None or not n:
                continue
            stock, spy = float(stock), float(spy)
            rec.update({
                "up_calls_measured": int(n),
                "avg_13_week_stock_return_pct": round(stock, 2),
                "avg_13_week_sp500_return_pct": round(spy, 2),
                "avg_13_week_return_above_sp500_pct": round(stock - spy, 2),
            })

    for rec in out.values():
        rec["record"] = verdict(rec["checked_calls"], rec["accuracy_pct"],
                                rec["up_calls_measured"], rec["avg_13_week_return_above_sp500_pct"])
    return out


def whole_records(db: Session) -> dict:
    """{forecaster_id: whole-record block with its "record" verdict}. Built at
    most once per CACHE_S; a failed build keeps the last good answer (or {})."""
    with _lock:
        if _cache["records"] is not None and time.time() - _cache["at"] < CACHE_S:
            return _cache["records"]
        try:
            records = _build(db)
        except Exception as e:  # a board still answers, without verdicts
            print(f"[WholeRecord] build failed: {e}")
            try:
                db.rollback()
            except Exception:
                pass
            return _cache["records"] or {}
        _cache.update(at=time.time(), records=records)
        return records


def attach(db: Session, rows) -> None:
    """Add `whole_record` to each board row that names a forecaster."""
    if not isinstance(rows, list) or not rows:
        return
    records = whole_records(db)
    if not records:
        return
    for r in rows:
        if isinstance(r, dict) and r.get("id") is not None:
            rec = records.get(r["id"])
            if rec is not None:
                r["whole_record"] = rec


def whole_record_for(db: Session, forecaster_id: int, counts: dict | None = None) -> dict | None:
    """One forecaster's block (for the profile page answer). From the shared
    answer when it is built; otherwise from ``counts`` (the profile's own
    prediction_counts) and one small 13-week query on this forecaster."""
    with _lock:
        records = _cache["records"]
    if records is not None:
        rec = records.get(forecaster_id)
        if rec is not None or counts is None:
            return rec
    if counts is None:
        return None
    right, close, wrong = (int(counts.get(k) or 0) for k in ("hits", "nears", "misses"))
    checked = right + close + wrong
    rec = {
        "checked_calls": checked, "right": right, "close": close, "wrong": wrong,
        "accuracy_pct": round((right + 0.5 * close) / checked * 100, 1) if checked else None,
        "up_calls_measured": 0, "avg_13_week_stock_return_pct": None,
        "avg_13_week_sp500_return_pct": None, "avg_13_week_return_above_sp500_pct": None,
    }
    try:
        from routers.leaderboard import _leaderboard_filter_clauses
        from services.alpha_rank import ALPHA_TABLE

        built = _leaderboard_filter_clauses(db, scored_only=False)
        if built is not None:
            where_clauses, params, _ = built
            where = " AND ".join(where_clauses + [
                "p.forecaster_id = :fid", "p.direction = 'bullish'", "a.window_close <= CURRENT_DATE"])
            n, stock, spy = db.execute(sql_text(f"""
                SELECT COUNT(*), AVG(a.stock_return), AVG(a.spy_return)
                FROM {ALPHA_TABLE} a JOIN predictions p ON p.id = a.prediction_id
                WHERE {where}
            """), {**params, "fid": forecaster_id}).first()
            if n:
                stock, spy = float(stock), float(spy)
                rec.update({
                    "up_calls_measured": int(n),
                    "avg_13_week_stock_return_pct": round(stock, 2),
                    "avg_13_week_sp500_return_pct": round(spy, 2),
                    "avg_13_week_return_above_sp500_pct": round(stock - spy, 2),
                })
    except Exception as e:
        print(f"[WholeRecord] {forecaster_id}: {e}")
        try:
            db.rollback()
        except Exception:
            pass
        return None
    rec["record"] = verdict(checked, rec["accuracy_pct"], rec["up_calls_measured"],
                            rec["avg_13_week_return_above_sp500_pct"])
    return rec
