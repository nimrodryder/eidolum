"""One verdict per forecaster, on their whole record ("proven record").

Nimrod, 2026-12-16: a reader wants to know whom to listen to, so every card
gives one plain verdict, and the verdict must not change from board to board.
Before this, each board judged a person on its own slice: on the 2025 board
Asiya Merchant (74 checked calls over two years, #1 on the 2-year board) had
only 18 checked calls inside 2025, so she was left off as "not proven", and on
the most-accurate board Richard Davis (121 checked calls) read "not proven"
because he made one call to rise in the last two years.

Now the verdict is decided on the whole history, and a board's period or
filter only decides what a person is ranked on.

Nimrod, 2026-12-18 (after Meet Kevin and Parkev Tatevosian read "proven"
while outside trackers had both behind the S&P 500): the old rule let a
record through when the AVERAGE beat the S&P 500 by any amount, so two or
three lucky calls carried it, and a stock said again and again (four PLTR
calls from one video) counted four times. Now:

  repeats    one call per person + stock + direction + calendar month: the
             repeats are averaged into one call before anything is counted
  proven     30+ such checked calls, right at least half the time (a close
             call counts half), 30+ such calls to rise with a 13-week result
             spread over at least a year, their stocks beat the S&P 500 on
             average, MORE than half of those calls beat it, and the average
             still beats it without the best 5% of calls
  weak       enough calls, but under half right, behind the S&P 500 on
             average, most calls behind it, or the lead rests on a few calls
  not_proven fewer than 30 checked calls, fewer than 30 calls to rise with a
             13-week result, or those calls span less than a year

``record_reason`` names the test that decided a record that is not proven.

Video calls (2026-12-22): a hand check of stored YouTube calls found that
fewer than 1 in 3 is a real forecast on the share price, and about 1 in 3 is
business talk or points the wrong way (/mnt/project-files/youtube-call-quality
REPORT.md). Until the older video calls are re-judged, a record whose checked
calls come mostly from videos is never "proven": it reads not_proven with
reason ``videos_rechecking``. Set VIDEOS_RECHECKING to False once they are.
The display counts (checked_calls, accuracy_pct, up_calls_measured, the
13-week averages) stay the profile's own, every call counted; the verdict's
own numbers are the ``distinct_*`` fields next to them.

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
# The calls to rise must be spread over at least this many days (first to
# last 13-week result), so one good season is not a record.
MIN_SPAN_DAYS = 365
# More than this share of the calls to rise must beat the S&P 500.
MIN_BEAT_SHARE = 50.0
# The average must still beat the S&P 500 without this share of best calls.
TRIM_BEST = 0.05
CACHE_S = 6 * 3600
# Older YouTube calls are being re-judged (see above): a record whose checked
# calls are more than this share from videos cannot be proven until then.
VIDEOS_RECHECKING = True
MAX_VIDEO_SHARE = 50.0

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "records": None}


def judge(checked: int, accuracy: float | None, up_calls: int, above: float | None, *,
          beat_share: float | None = None, above_trimmed: float | None = None,
          span_days: int | None = None) -> tuple[str, str | None]:
    """(verdict, reason) on plain numbers (percent), repeats already merged.
    A test whose number is None is skipped (older callers pass only four)."""
    if checked < MIN_CHECKED or accuracy is None:
        return "not_proven", "few_checked"
    if accuracy < MIN_ACCURACY:
        return "weak", "low_accuracy"
    if up_calls < MIN_UP_CALLS or above is None:
        return "not_proven", "few_up_calls"
    if span_days is not None and span_days < MIN_SPAN_DAYS:
        return "not_proven", "short_history"
    if above <= 0:
        return "weak", "behind_sp500"
    if beat_share is not None and beat_share <= MIN_BEAT_SHARE:
        return "weak", "most_calls_behind"
    if above_trimmed is not None and above_trimmed <= 0:
        return "weak", "rests_on_few_calls"
    return "proven", None


def verdict(checked: int, accuracy: float | None, up_calls: int, above: float | None,
            **more) -> str:
    """The rule above, on plain numbers (accuracy in percent)."""
    return judge(checked, accuracy, up_calls, above, **more)[0]


# One call per person + stock + direction + calendar month (``tbl`` is the
# alias or table name that holds the prediction row).
def _repeat_key(tbl: str) -> str:
    return (f"{tbl}.forecaster_id, UPPER({tbl}.ticker), {tbl}.direction, "
            f"COALESCE(TO_CHAR({tbl}.prediction_date, 'YYYY-MM'), 'id' || {tbl}.id::text)")


def _counts(db: Session, fid: int | None = None) -> dict:
    """{fid: (right, close, wrong, distinct_checked, distinct_accuracy_pct,
    distinct_video_calls)}."""
    from routers.leaderboard import _HEDGED_NA, _YT_VIS_BARE

    one = "AND predictions.forecaster_id = :fid" if fid is not None else ""
    rows = db.execute(sql_text(f"""
        SELECT fid, SUM(r), SUM(c), SUM(w), COUNT(*), AVG(sc), SUM(yt)
        FROM (
            SELECT predictions.forecaster_id AS fid,
                   SUM(CASE WHEN outcome IN ('hit','correct') THEN 1 ELSE 0 END) AS r,
                   SUM(CASE WHEN outcome = 'near' THEN 1 ELSE 0 END) AS c,
                   SUM(CASE WHEN outcome IN ('miss','incorrect') THEN 1 ELSE 0 END) AS w,
                   AVG(CASE WHEN outcome IN ('hit','correct') THEN 1.0
                            WHEN outcome = 'near' THEN 0.5 ELSE 0.0 END) AS sc,
                   MAX(CASE WHEN source_type = 'youtube' THEN 1 ELSE 0 END) AS yt
            FROM predictions
            WHERE predictions.forecaster_id IS NOT NULL
              AND outcome IN ('hit','near','miss','correct','incorrect')
              AND {_YT_VIS_BARE}{_HEDGED_NA} {one}
            GROUP BY {_repeat_key("predictions")}
        ) g
        GROUP BY fid
    """), {"fid": fid} if fid is not None else {}).fetchall()
    return {int(r[0]): (int(r[1] or 0), int(r[2] or 0), int(r[3] or 0), int(r[4] or 0),
                        round(float(r[5]) * 100, 1) if r[5] is not None else None,
                        int(r[6] or 0))
            for r in rows}


def _up_calls(db: Session, fid: int | None = None) -> dict:
    """{fid: dict} over calls to rise whose 13 weeks are over: every call for
    the display numbers, repeats merged for the verdict's."""
    from routers.leaderboard import _leaderboard_filter_clauses
    from services.alpha_rank import ALPHA_TABLE

    built = _leaderboard_filter_clauses(db, scored_only=False)
    if built is None:
        return {}
    where_clauses, params, _ = built
    extra = ["p.direction = 'bullish'", "a.window_close <= CURRENT_DATE"]
    if fid is not None:
        extra.append("p.forecaster_id = :fid")
        params = {**params, "fid": fid}
    where = " AND ".join(where_clauses + extra)
    rows = db.execute(sql_text(f"""
        WITH g AS (
            SELECT p.forecaster_id AS fid, COUNT(*) AS n,
                   SUM(a.stock_return) AS ss, SUM(a.spy_return) AS sm,
                   AVG(a.stock_return) - AVG(a.spy_return) AS x,
                   MIN(a.window_close) AS w0, MAX(a.window_close) AS w1
            FROM {ALPHA_TABLE} a
            JOIN predictions p ON p.id = a.prediction_id
            WHERE {where}
            GROUP BY {_repeat_key("p")}
        ), r AS (
            SELECT g.*, ROW_NUMBER() OVER (PARTITION BY fid ORDER BY x DESC) AS rn,
                   COUNT(*) OVER (PARTITION BY fid) AS k
            FROM g
        )
        SELECT fid, SUM(n), SUM(ss), SUM(sm), COUNT(*), AVG(x),
               SUM(CASE WHEN x > 0 THEN 1 ELSE 0 END),
               AVG(CASE WHEN rn > CEIL(k * {TRIM_BEST}) THEN x END),
               MIN(w0), MAX(w1)
        FROM r
        GROUP BY fid
    """), params).fetchall()
    out = {}
    for fid_, n, ss, sm, k, x, beat, xt, w0, w1 in rows:
        n, k = int(n or 0), int(k or 0)
        if not n or not k:
            continue
        stock, spy = float(ss) / n, float(sm) / n
        out[int(fid_)] = {
            "up_calls_measured": n,
            "avg_13_week_stock_return_pct": round(stock, 2),
            "avg_13_week_sp500_return_pct": round(spy, 2),
            "avg_13_week_return_above_sp500_pct": round(stock - spy, 2),
            "distinct_up_calls": k,
            "distinct_avg_above_sp500_pct": round(float(x), 2) if x is not None else None,
            "up_calls_beat_sp500_pct": round(100.0 * int(beat or 0) / k, 1),
            "above_sp500_without_best_5pct": round(float(xt), 2) if xt is not None else None,
            "measured_span_days": (w1 - w0).days if w0 is not None and w1 is not None else 0,
        }
    return out


_EMPTY_UP = {
    "up_calls_measured": 0, "avg_13_week_stock_return_pct": None,
    "avg_13_week_sp500_return_pct": None, "avg_13_week_return_above_sp500_pct": None,
    "distinct_up_calls": 0, "distinct_avg_above_sp500_pct": None,
    "up_calls_beat_sp500_pct": None, "above_sp500_without_best_5pct": None,
    "measured_span_days": 0,
}


def _block(right: int, close: int, wrong: int, distinct: int, distinct_acc: float | None,
           videos: int = 0, up: dict | None = None) -> dict:
    checked = right + close + wrong
    rec = {
        "checked_calls": checked, "right": right, "close": close, "wrong": wrong,
        "accuracy_pct": round((right + 0.5 * close) / checked * 100, 1) if checked else None,
        "distinct_checked_calls": distinct, "distinct_accuracy_pct": distinct_acc,
        **_EMPTY_UP, **(up or {}),
    }
    rec["record"], rec["record_reason"] = judge(
        rec["distinct_checked_calls"], rec["distinct_accuracy_pct"],
        rec["distinct_up_calls"], rec["distinct_avg_above_sp500_pct"],
        beat_share=rec["up_calls_beat_sp500_pct"],
        above_trimmed=rec["above_sp500_without_best_5pct"],
        span_days=rec["measured_span_days"],
    )
    rec["video_calls_pct"] = round(100.0 * videos / distinct, 1) if distinct else None
    if (VIDEOS_RECHECKING and rec["record"] == "proven"
            and (rec["video_calls_pct"] or 0) > MAX_VIDEO_SHARE):
        rec["record"], rec["record_reason"] = "not_proven", "videos_rechecking"
    return rec


def _build(db: Session) -> dict:
    counts = _counts(db)
    ups = _up_calls(db)
    return {fid: _block(*c, up=ups.get(fid)) for fid, c in counts.items()}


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
    answer when it is built; otherwise the same two queries on this one
    forecaster (``counts``, the profile's prediction_counts, only says
    whether to try)."""
    with _lock:
        records = _cache["records"]
    if records is not None:
        rec = records.get(forecaster_id)
        if rec is not None or counts is None:
            return rec
    if counts is None:
        return None
    try:
        c = _counts(db, forecaster_id).get(forecaster_id) or (0, 0, 0, 0, None, 0)
        up = _up_calls(db, forecaster_id).get(forecaster_id)
    except Exception as e:
        print(f"[WholeRecord] {forecaster_id}: {e}")
        try:
            db.rollback()
        except Exception:
            pass
        return None
    return _block(*c, up=up)
