"""Wall St vs YouTube vs X: the same yardsticks, side by side.

Powers GET /api/sources/showdown (used by the AI-assistant plug-in's source
comparison). For each source, over one period:

  accuracy       right / close / wrong over calls whose window ended in the
                 period (the site-wide rule: close counts half).
  up_vs_sp500    up calls' 13-week return minus the S&P 500's over the same
                 days (prediction_alpha_13w): average and median, so a few
                 huge winners can't carry the number alone.
  direction      up and down calls that went the stated way, next to what
                 saying "up" every time would have scored on the same stocks
                 and dates (the always-up baseline).
  forecasters    how many forecasters had calls checked, and how many of
                 those with 10+ measured up calls beat the S&P 500 on average.

Read-only, Eidolum's own outcomes and returns only: no prices, targets,
quotes or links. Community/user predictions are left out.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import text as sql_text

from services.alpha_rank import ALPHA_MIN_CALLS, ALPHA_TABLE
from services.scored_summary import SOURCE_CASE, SOURCES, _RIGHT, _SCORED, _WRONG, _counts, _visible

PERIODS = {"12m": 365, "2y": 730, "all": None}


def _r(x, nd=2):
    return round(float(x), nd) if x is not None else None


def _empty():
    return {
        "forecasters": 0,
        "accuracy": _counts(0, 0, 0),
        "up_vs_sp500": {"calls": 0, "avg_alpha": None, "median_alpha": None},
        "direction": {"calls": 0, "right_pct": None, "always_up_pct": None},
        "forecasters_vs_sp500": {"measured": 0, "beat_sp500": 0},
    }


def build_showdown(db, period="2y", sector=None, now=None):
    now = now or datetime.utcnow()
    days = PERIODS.get(period, PERIODS["2y"])
    period = period if period in PERIODS else "2y"
    start = (now - timedelta(days=days)) if days else None
    params = {"now": now}
    extra = ""
    if sector:
        from services.sector_filter import sector_filter_sql
        clause, sp = sector_filter_sql(db, sector)
        extra = f" AND {clause}"
        params.update(sp)
    out = {s: _empty() for s in SOURCES}

    # 1. accuracy, and how many forecasters had calls checked
    when = "p.evaluation_date <= :now" + (" AND p.evaluation_date > :start" if start else "")
    if start:
        params["start"] = start
    for src, right, close, wrong, nf in db.execute(sql_text(f"""
        SELECT src,
               COUNT(*) FILTER (WHERE outcome IN {_RIGHT}),
               COUNT(*) FILTER (WHERE outcome = 'near'),
               COUNT(*) FILTER (WHERE outcome IN {_WRONG}),
               COUNT(DISTINCT forecaster_id)
        FROM (SELECT {SOURCE_CASE} AS src, p.outcome, p.forecaster_id
              FROM predictions p
              WHERE p.outcome IN {_SCORED} AND {when} AND {_visible()}{extra}) t
        GROUP BY src
    """), params).fetchall():
        if src in out:
            out[src]["accuracy"] = _counts(right, close, wrong)
            out[src]["forecasters"] = int(nf or 0)

    # 2-3. returns vs the S&P 500 and the always-up baseline (13-week windows
    # closed in the period). Optional: the side table may be missing.
    a_when = "a.window_close <= CAST(:now AS date)" + (
        " AND a.window_close > CAST(:start AS date)" if start else "")
    try:
        rows = db.execute(sql_text(f"""
            SELECT src,
                   COUNT(*) FILTER (WHERE dir = 'bullish'),
                   AVG(alpha) FILTER (WHERE dir = 'bullish'),
                   percentile_cont(0.5) WITHIN GROUP (ORDER BY alpha)
                       FILTER (WHERE dir = 'bullish'),
                   COUNT(*),
                   COUNT(*) FILTER (WHERE (dir = 'bullish' AND sret > 0)
                                       OR (dir = 'bearish' AND sret < 0)),
                   COUNT(*) FILTER (WHERE sret > 0)
            FROM (SELECT {SOURCE_CASE} AS src, p.direction AS dir,
                         a.alpha_13w AS alpha, a.stock_return AS sret
                  FROM {ALPHA_TABLE} a JOIN predictions p ON p.id = a.prediction_id
                  WHERE p.direction IN ('bullish', 'bearish') AND {a_when}
                    AND {_visible()}{extra}) t
            GROUP BY src
        """), params).fetchall()
        per_forecaster = db.execute(sql_text(f"""
            SELECT src, COUNT(*), COUNT(*) FILTER (WHERE avg_alpha > 0)
            FROM (SELECT {SOURCE_CASE} AS src, p.forecaster_id, AVG(a.alpha_13w) AS avg_alpha
                  FROM {ALPHA_TABLE} a JOIN predictions p ON p.id = a.prediction_id
                  WHERE p.direction = 'bullish' AND {a_when} AND {_visible()}{extra}
                  GROUP BY 1, 2
                  HAVING COUNT(*) >= :min_calls) t
            GROUP BY src
        """), {**params, "min_calls": ALPHA_MIN_CALLS}).fetchall()
    except Exception as e:  # side table missing or still building
        print(f"[SourceShowdown] returns unavailable: {e}")
        try:
            db.rollback()
        except Exception:
            pass
        rows, per_forecaster = [], []

    for src, n_up, avg, med, n_dir, dir_right, rose in rows:
        if src not in out:
            continue
        n_up, n_dir = int(n_up or 0), int(n_dir or 0)
        out[src]["up_vs_sp500"] = {
            "calls": n_up,
            "avg_alpha": _r(avg) if n_up >= ALPHA_MIN_CALLS else None,
            "median_alpha": _r(med) if n_up >= ALPHA_MIN_CALLS else None,
        }
        if n_dir >= ALPHA_MIN_CALLS:
            out[src]["direction"] = {
                "calls": n_dir,
                "right_pct": round(100.0 * int(dir_right or 0) / n_dir, 1),
                "always_up_pct": round(100.0 * int(rose or 0) / n_dir, 1),
            }
        else:
            out[src]["direction"]["calls"] = n_dir
    for src, measured, beat in per_forecaster:
        if src in out:
            out[src]["forecasters_vs_sp500"] = {"measured": int(measured or 0),
                                                "beat_sp500": int(beat or 0)}

    return {
        "as_of": now.replace(microsecond=0).isoformat() + "Z",
        "period": period,
        "from": start.date().isoformat() if start else None,
        "to": now.date().isoformat(),
        "sector": sector,
        "min_up_calls_per_forecaster": ALPHA_MIN_CALLS,
        "sources": out,
    }
