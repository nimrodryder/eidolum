"""investor_picks_job.py — database side of the weekly investor email.

The selection rule itself is pure and lives in services/investor_picks.py.
This module loads its inputs from Postgres, stores the result, and computes
the public scorecard.

Life cycle of a portfolio ("run"):

    build_run()    reads predictions + prediction_alpha_13w + price_bars as of a
                   date and stores a DRAFT run. Nothing is public yet.
    publish_run()  an admin (or the autopilot, see jobs/investor_email.py) marks
                   the draft published. The publish date becomes the run's
                   effective date.
    fill_entry_prices()
                   writes each pick's entry price ONCE: the first close AFTER
                   the effective date, i.e. the first price a reader could
                   really have bought at.
    scorecard()    every published run, held until the next published run
                   replaced it, against SPY over the same dates.

Rules this module keeps:
  * Reads predictions, never writes or deletes them.
  * Local tables only (price_bars) — no external price API.
  * Every entry point is a no-op that says so when migration 0027 (or 0026)
    has not been run yet.
  * A run built from stale data (no new calls for days, missing prices) is
    stored with data_fresh = FALSE and cannot be published without force.
"""
from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import text as sql_text

from routers._prediction_filters import hedged_filter_sql
from services.alpha_rank import ALPHA_TABLE
from services.investor_picks import (
    DEFAULT_PARAMS, PickParams, analyst_percentiles, select, stock_scores,
)
from utils.sector import display_sector

REBUILD_EVERY_DAYS = 28
# Freshness gates. The rule needs a live feed of calls and prices; without
# them it would keep "recommending" a portfolio built from old information.
MAX_DAYS_SINCE_LAST_CALL = 10
# A healthy feed brings 2,500-7,000 directional calls a month. When collection
# broke in mid-2026 it kept trickling in ~50 a month, so "a call arrived
# recently" alone is not proof the feed is alive.
MIN_CALLS_LAST_30_DAYS = 500
MAX_PRICE_AGE_DAYS = 7
MIN_CORE_PICKS = 8
BENCHMARK = "SPY"

_RUNS, _PICKS = "investor_pick_runs", "investor_picks"
from services.prediction_visibility import yt_visible_filter as _ytvf  # noqa: E402
_YT_VISIBLE = _ytvf("p")


def _visible() -> str:
    """Same visibility bundle as the leaderboard: hidden rows never vote,
    and neither do calls labelled "being re-checked"."""
    from services.prediction_visibility import not_rechecking_sql
    return f"{_YT_VISIBLE}{hedged_filter_sql('p')} AND {not_rechecking_sql('p')}"


def tables_ready(db) -> bool:
    """True when migrations 0026 + 0027 have both been run."""
    try:
        for t in (ALPHA_TABLE, _RUNS, _PICKS):
            if db.execute(sql_text("SELECT to_regclass(:t)"), {"t": t}).scalar() is None:
                return False
        return True
    except Exception:
        db.rollback()
        return False


# ── loading ──────────────────────────────────────────────────────────────────

def load_skill_rows(db, as_of: date, params: PickParams = DEFAULT_PARAMS) -> list:
    """(forecaster_id, n, mean alpha) from bullish calls whose 13-week window
    closed in the skill window ending at ``as_of`` — point-in-time."""
    rows = db.execute(sql_text(f"""
        SELECT p.forecaster_id, COUNT(*) AS n, AVG(a.alpha_13w) AS mean_alpha
        FROM {ALPHA_TABLE} a
        JOIN predictions p ON p.id = a.prediction_id
        WHERE p.direction = 'bullish'
          AND a.window_close <= :as_of
          AND a.window_close > :lo
          AND {_visible()}
        GROUP BY p.forecaster_id
        HAVING COUNT(*) >= :min_calls
    """), {"as_of": as_of, "lo": as_of - timedelta(days=params.skill_window_days),
           "min_calls": params.min_calls}).fetchall()
    return [(r[0], int(r[1]), float(r[2])) for r in rows]


def load_calls(db, as_of: date, params: PickParams = DEFAULT_PARAMS) -> tuple:
    """Directional single-stock calls from the last year, plus a sector per
    ticker (the most common display sector among those calls)."""
    look_back = max(params.call_memory_days, params.coverage_days) + 1
    rows = db.execute(sql_text(f"""
        SELECT p.id, p.forecaster_id, UPPER(p.ticker) AS ticker, p.direction,
               p.prediction_date::date AS call_date, COALESCE(p.window_days, 90) AS window_days,
               p.target_price, p.sector
        FROM predictions p
        WHERE p.direction IN ('bullish', 'bearish')
          AND p.prediction_date IS NOT NULL
          AND p.forecaster_id IS NOT NULL
          AND p.ticker IS NOT NULL
          AND COALESCE(p.prediction_category, 'ticker_call') = 'ticker_call'
          AND COALESCE(p.sector, '') <> 'Crypto'
          AND p.prediction_date >= :lo
          AND p.prediction_date <  :hi
          AND {_visible()}
    """), {"lo": as_of - timedelta(days=look_back), "hi": as_of + timedelta(days=1)}).fetchall()
    calls, sector_votes = [], defaultdict(Counter)
    for r in rows:
        calls.append({
            "prediction_id": r[0], "forecaster_id": r[1], "ticker": r[2], "direction": r[3],
            "call_date": r[4], "window_days": int(r[5]),
            "has_target": r[6] is not None and float(r[6]) > 0,
            "target_price": float(r[6]) if r[6] is not None else None,
        })
        sec = display_sector(r[7])
        if sec != "Other":
            sector_votes[r[2]][sec] += 1
    sectors = {tk: votes.most_common(1)[0][0] for tk, votes in sector_votes.items()}
    return calls, sectors


def load_momentum(db, tickers: list, as_of: date, params: PickParams = DEFAULT_PARAMS) -> tuple:
    """({ticker: 6-month change}, {ticker: latest close}). A ticker needs a bar
    within MAX_PRICE_AGE_DAYS of both ends, otherwise it is left out."""
    if not tickers:
        return {}, {}
    rows = db.execute(sql_text("""
        SELECT t.tk, n.close, o.close
        FROM unnest(CAST(:tickers AS text[])) AS t(tk)
        JOIN LATERAL (
            SELECT b.close FROM price_bars b
            WHERE b.ticker = t.tk AND b.bar_date <= :hi AND b.bar_date > :hi_lo
            ORDER BY b.bar_date DESC LIMIT 1
        ) n ON TRUE
        JOIN LATERAL (
            SELECT b.close FROM price_bars b
            WHERE b.ticker = t.tk AND b.bar_date <= :lo AND b.bar_date > :lo_lo
            ORDER BY b.bar_date DESC LIMIT 1
        ) o ON TRUE
        WHERE n.close > 0 AND o.close > 0
    """), {
        "tickers": list(tickers),
        "hi": as_of, "hi_lo": as_of - timedelta(days=MAX_PRICE_AGE_DAYS),
        "lo": as_of - timedelta(days=params.momentum_days),
        "lo_lo": as_of - timedelta(days=params.momentum_days + MAX_PRICE_AGE_DAYS),
    }).fetchall()
    return ({r[0]: float(r[1]) / float(r[2]) - 1 for r in rows},
            {r[0]: float(r[1]) for r in rows})


def forecaster_names(db, ids) -> dict:
    ids = sorted({int(i) for i in ids if i is not None})
    if not ids:
        return {}
    rows = db.execute(sql_text(
        "SELECT id, name, firm, platform FROM forecasters WHERE id = ANY(:ids)"), {"ids": ids}).fetchall()
    return {r[0]: {"name": r[1], "firm": r[2], "platform": r[3]} for r in rows}


def data_freshness(db, as_of: date) -> dict:
    last_call = db.execute(sql_text(f"""
        SELECT MAX(p.prediction_date)::date FROM predictions p
        WHERE p.direction IN ('bullish', 'bearish') AND p.prediction_date < :hi AND {_visible()}
    """), {"hi": as_of + timedelta(days=1)}).scalar()
    recent = db.execute(sql_text(f"""
        SELECT COUNT(*) FROM predictions p
        WHERE p.direction IN ('bullish', 'bearish')
          AND p.prediction_date >= :lo AND p.prediction_date < :hi AND {_visible()}
    """), {"lo": as_of - timedelta(days=30), "hi": as_of + timedelta(days=1)}).scalar()
    last_bar = db.execute(sql_text(
        "SELECT MAX(bar_date) FROM price_bars WHERE ticker = :b AND bar_date <= :d"),
        {"b": BENCHMARK, "d": as_of}).scalar()
    return {
        "calls_last_30_days": int(recent or 0),
        "last_call_date": last_call.isoformat() if last_call else None,
        "days_since_last_call": (as_of - last_call).days if last_call else None,
        "last_benchmark_bar": last_bar.isoformat() if last_bar else None,
        "benchmark_bar_age_days": (as_of - last_bar).days if last_bar else None,
    }


def compute(db, as_of: date, params: PickParams = DEFAULT_PARAMS) -> dict:
    """Run the rule as of a date. Reads only; returns picks + email sections +
    diagnostics, with analyst names attached."""
    skill_rows = load_skill_rows(db, as_of, params)
    calls, sectors = load_calls(db, as_of, params)
    skill = analyst_percentiles(skill_rows, params)
    scored = stock_scores(calls, skill, as_of, params)
    candidates = [tk for tk, row in scored.items() if row["score"] > 0]
    momentum, last_close = load_momentum(db, candidates, as_of, params)
    result = select(as_of, skill_rows, calls, momentum, sectors, params)

    ids = [b["forecaster_id"] for p in result["picks"] for b in p["backers"]]
    ids += [r["forecaster_id"] for r in result["fresh"] + result["ignore"]]
    names = forecaster_names(db, ids)
    for p in result["picks"]:
        p["signal_price"] = last_close.get(p["ticker"])
        for b in p["backers"]:
            b.update(names.get(b["forecaster_id"], {"name": None, "firm": None}))
    for r in result["fresh"] + result["ignore"]:
        r.update(names.get(r["forecaster_id"], {"name": None, "firm": None}))

    fresh = data_freshness(db, as_of)
    problems = []
    if fresh["days_since_last_call"] is None or fresh["days_since_last_call"] > MAX_DAYS_SINCE_LAST_CALL:
        problems.append(
            f"no new analyst calls since {fresh['last_call_date']}"
            f" ({fresh['days_since_last_call']} days)")
    elif fresh["calls_last_30_days"] < MIN_CALLS_LAST_30_DAYS:
        problems.append(
            f"no steady flow of analyst calls: only {fresh['calls_last_30_days']} in the last 30 days")
    if fresh["benchmark_bar_age_days"] is None or fresh["benchmark_bar_age_days"] > MAX_PRICE_AGE_DAYS:
        problems.append(f"no market prices since {fresh['last_benchmark_bar']}")
    if len(result["core"]) < MIN_CORE_PICKS:
        problems.append(f"only {len(result['core'])} of 11 sectors have a pick with a current price")
    if candidates and len(momentum) < 0.5 * len(candidates):
        problems.append(
            f"current prices for only {len(momentum)} of {len(candidates)} candidate stocks")
    result["diagnostics"] = {
        **fresh,
        "rated_analysts": result["n_rated_analysts"],
        "live_calls_loaded": len(calls),
        "candidates": len(candidates),
        "candidates_with_prices": len(momentum),
        "problems": problems,
    }
    result["data_fresh"] = not problems
    result.pop("skill", None)
    return result


# ── persistence ──────────────────────────────────────────────────────────────

def _run_row(r) -> dict:
    return {
        "id": r[0], "as_of_date": r[1].isoformat(), "status": r[2], "data_fresh": bool(r[3]),
        "created_at": r[4].isoformat() if r[4] else None,
        "published_at": r[5].isoformat() if r[5] else None,
        "effective_date": r[6].isoformat() if r[6] else None,
        "diagnostics": r[7] if isinstance(r[7], dict) else (json.loads(r[7]) if r[7] else {}),
    }


_RUN_COLS = "id, as_of_date, status, data_fresh, created_at, published_at, effective_date, diagnostics"


def list_runs(db, limit: int = 30) -> list:
    rows = db.execute(sql_text(
        f"SELECT {_RUN_COLS} FROM {_RUNS} ORDER BY as_of_date DESC LIMIT :n"), {"n": limit}).fetchall()
    return [_run_row(r) for r in rows]


def get_run(db, run_id: int | None = None, status: str | None = None) -> dict | None:
    """One run with its picks. Without run_id: the latest (optionally by status)."""
    where, params = [], {}
    if run_id is not None:
        where.append("id = :id"); params["id"] = int(run_id)
    if status:
        where.append("status = :st"); params["st"] = status
    r = db.execute(sql_text(
        f"SELECT {_RUN_COLS} FROM {_RUNS} {'WHERE ' + ' AND '.join(where) if where else ''} "
        "ORDER BY as_of_date DESC LIMIT 1"), params).first()
    if not r:
        return None
    run = _run_row(r)
    picks = db.execute(sql_text(f"""
        SELECT ticker, bucket, sector, weight, score, momentum_6m, top_bulls, top_bears,
               coverage, backers, signal_price, entry_date, entry_price
        FROM {_PICKS} WHERE run_id = :id
        ORDER BY CASE bucket WHEN 'satellite' THEN 0 ELSE 1 END, weight DESC, ticker
    """), {"id": run["id"]}).fetchall()
    run["picks"] = [{
        "ticker": p[0], "bucket": p[1], "sector": p[2], "weight": float(p[3]),
        "score": p[4], "momentum_6m": p[5], "top_bulls": p[6], "top_bears": p[7],
        "coverage": p[8],
        "backers": p[9] if isinstance(p[9], list) else (json.loads(p[9]) if p[9] else []),
        "signal_price": p[10],
        "entry_date": p[11].isoformat() if p[11] else None, "entry_price": p[12],
    } for p in picks]
    return run


def build_run(db, as_of: date | None = None, params: PickParams = DEFAULT_PARAMS) -> dict:
    """Compute the portfolio as of a date and store it as a DRAFT.

    A draft for the same date is replaced; a PUBLISHED run for that date is
    never touched. Returns {"ok", "run_id", ...} or {"ok": False, "reason"}.
    """
    if not tables_ready(db):
        return {"ok": False, "reason": "not_set_up",
                "detail": "run migrations 0026 and 0027 first"}
    as_of = as_of or date.today()
    t0 = time.time()
    existing = db.execute(sql_text(
        f"SELECT id, status FROM {_RUNS} WHERE as_of_date = :d"), {"d": as_of}).first()
    if existing and existing[1] == "published":
        return {"ok": False, "reason": "already_published", "run_id": existing[0]}

    result = compute(db, as_of, params)
    if not result["picks"]:
        return {"ok": False, "reason": "no_picks", "diagnostics": result["diagnostics"]}

    if existing:
        db.execute(sql_text(f"DELETE FROM {_PICKS} WHERE run_id = :id"), {"id": existing[0]})
        db.execute(sql_text(f"DELETE FROM {_RUNS} WHERE id = :id"), {"id": existing[0]})
    run_id = db.execute(sql_text(f"""
        INSERT INTO {_RUNS} (as_of_date, status, data_fresh, params, diagnostics)
        VALUES (:d, 'draft', :fresh, CAST(:params AS jsonb), CAST(:diag AS jsonb))
        RETURNING id
    """), {"d": as_of, "fresh": result["data_fresh"], "params": json.dumps(params.as_dict()),
           "diag": json.dumps(result["diagnostics"])}).scalar()
    for p in result["picks"]:
        db.execute(sql_text(f"""
            INSERT INTO {_PICKS} (run_id, ticker, bucket, sector, weight, score, momentum_6m,
                                  top_bulls, top_bears, coverage, backers, signal_price)
            VALUES (:run_id, :ticker, :bucket, :sector, :weight, :score, :mom,
                    :bulls, :bears, :cov, CAST(:backers AS jsonb), :px)
        """), {"run_id": run_id, "ticker": p["ticker"], "bucket": p["bucket"], "sector": p["sector"],
               "weight": p["weight"], "score": p["score"], "mom": p["momentum"],
               "bulls": p["top_bulls"], "bears": p["top_bears"], "cov": p["coverage"],
               "backers": json.dumps(p["backers"]), "px": p["signal_price"]})
    db.commit()
    print(f"[investor_picks] draft run {run_id} as_of={as_of} picks={len(result['picks'])} "
          f"fresh={result['data_fresh']} in {int((time.time() - t0) * 1000)}ms", flush=True)
    return {"ok": True, "run_id": run_id, "data_fresh": result["data_fresh"],
            "diagnostics": result["diagnostics"], "n_picks": len(result["picks"])}


def publish_run(db, run_id: int, force: bool = False, today: date | None = None) -> dict:
    """Mark a draft published. Refuses a stale-data run unless force=True."""
    if not tables_ready(db):
        return {"ok": False, "reason": "not_set_up"}
    r = db.execute(sql_text(
        f"SELECT status, data_fresh FROM {_RUNS} WHERE id = :id"), {"id": int(run_id)}).first()
    if not r:
        return {"ok": False, "reason": "not_found"}
    if r[0] == "published":
        return {"ok": True, "already": True}
    if not r[1] and not force:
        return {"ok": False, "reason": "stale_data",
                "detail": "this run was built from stale data; pass force to publish anyway"}
    db.execute(sql_text(f"""
        UPDATE {_RUNS} SET status = 'published', published_at = NOW(), effective_date = :d
        WHERE id = :id AND status = 'draft'
    """), {"id": int(run_id), "d": today or date.today()})
    db.commit()
    return {"ok": True}


def fill_entry_prices(db) -> int:
    """Write entry_date / entry_price for published picks that lack them: the
    first close strictly after the run's effective date. Write-once."""
    if not tables_ready(db):
        return 0
    res = db.execute(sql_text(f"""
        UPDATE {_PICKS} k
        SET entry_date = src.bar_date, entry_price = src.close
        FROM (
            SELECT k2.id, e.bar_date, e.close
            FROM {_PICKS} k2
            JOIN {_RUNS} r ON r.id = k2.run_id
            JOIN LATERAL (
                SELECT b.bar_date, b.close FROM price_bars b
                WHERE b.ticker = k2.ticker AND b.bar_date > r.effective_date
                  AND b.bar_date <= r.effective_date + {MAX_PRICE_AGE_DAYS} AND b.close > 0
                ORDER BY b.bar_date ASC LIMIT 1
            ) e ON TRUE
            WHERE r.status = 'published' AND r.effective_date IS NOT NULL
              AND k2.entry_price IS NULL
        ) src
        WHERE k.id = src.id AND k.entry_price IS NULL
    """))
    db.commit()
    return max(res.rowcount or 0, 0)


def due_for_rebuild(db, today: date | None = None) -> bool:
    """True when the newest run (draft or published) is 4+ weeks old."""
    today = today or date.today()
    last = db.execute(sql_text(f"SELECT MAX(as_of_date) FROM {_RUNS}")).scalar()
    return last is None or (today - last).days >= REBUILD_EVERY_DAYS


# ── scorecard ────────────────────────────────────────────────────────────────

def _pct(x):
    return None if x is None else round(x * 100, 2)


def _benchmark_close(db, d: date, after: bool = False):
    """SPY close: first bar strictly after d (after=True) or last bar on/before d."""
    if after:
        q = ("SELECT bar_date, close FROM price_bars WHERE ticker = :b AND bar_date > :d "
             f"AND bar_date <= :d + {MAX_PRICE_AGE_DAYS} ORDER BY bar_date ASC LIMIT 1")
    else:
        q = ("SELECT bar_date, close FROM price_bars WHERE ticker = :b AND bar_date <= :d "
             "ORDER BY bar_date DESC LIMIT 1")
    r = db.execute(sql_text(q), {"b": BENCHMARK, "d": d}).first()
    return (r[0], float(r[1])) if r else (None, None)


def scorecard(db, today: date | None = None) -> dict:
    """Live track record of every published run vs SPY.

    Each run is held from its entry (first close after publication) until the
    entry of the run that replaced it; the newest run is marked to the latest
    close. A pick with no entry price yet (published, market not open since)
    or no price at all counts as cash (0%) and is flagged.
    """
    if not tables_ready(db):
        return {"ready": False, "live": False, "periods": []}
    today = today or date.today()
    runs = db.execute(sql_text(f"""
        SELECT id, as_of_date, effective_date, published_at FROM {_RUNS}
        WHERE status = 'published' AND effective_date IS NOT NULL
        ORDER BY effective_date ASC, id ASC
    """)).fetchall()
    if not runs:
        return {"ready": True, "live": False, "periods": []}

    starts = [_benchmark_close(db, r[2], after=True) for r in runs]
    periods, cum_p, cum_b = [], 1.0, 1.0
    for i, r in enumerate(runs):
        start_date, bench_in = starts[i]
        # the run ends when the next run with an entry bar begins
        end_date, closed = today, False
        for j in range(i + 1, len(runs)):
            if starts[j][0] is not None:
                end_date, closed = starts[j][0], True
                break
        rows = db.execute(sql_text(f"""
            SELECT k.ticker, k.bucket, k.sector, k.weight, k.entry_date, k.entry_price,
                   x.bar_date, x.close
            FROM {_PICKS} k
            LEFT JOIN LATERAL (
                SELECT b.bar_date, b.close FROM price_bars b
                WHERE b.ticker = k.ticker AND b.bar_date <= :end_date
                  AND b.bar_date >= COALESCE(k.entry_date, :end_date)
                ORDER BY b.bar_date DESC LIMIT 1
            ) x ON TRUE
            WHERE k.run_id = :id
            ORDER BY CASE k.bucket WHEN 'satellite' THEN 0 ELSE 1 END, k.weight DESC, k.ticker
        """), {"id": r[0], "end_date": end_date}).fetchall()
        picks, port, started = [], 0.0, start_date is not None
        for k in rows:
            ret = None
            if k[5] and k[7]:
                ret = float(k[7]) / float(k[5]) - 1
                port += float(k[3]) * ret
            picks.append({
                "ticker": k[0], "bucket": k[1], "sector": k[2], "weight": round(float(k[3]), 4),
                "entry_date": k[4].isoformat() if k[4] else None, "entry_price": k[5],
                "last_date": k[6].isoformat() if k[6] else None, "last_price": k[7],
                "return_pct": _pct(ret),
                # price older than a week at the end of the period = carried forward
                "stale_price": bool(k[6] and (end_date - k[6]).days > MAX_PRICE_AGE_DAYS),
            })
        _, bench_out = _benchmark_close(db, end_date)
        bench = (bench_out / bench_in - 1) if (started and bench_in and bench_out) else None
        if started:
            cum_p *= 1 + port
            cum_b *= 1 + (bench or 0.0)
        periods.append({
            "run_id": r[0], "as_of_date": r[1].isoformat(), "effective_date": r[2].isoformat(),
            "start_date": start_date.isoformat() if start_date else None,
            "end_date": end_date.isoformat(), "closed": closed, "started": started,
            "portfolio_return_pct": _pct(port) if started else None,
            "benchmark_return_pct": _pct(bench),
            "picks": picks,
        })
    first_start = next((s[0] for s in starts if s[0] is not None), None)
    return {
        "ready": True, "live": True,
        "inception_date": first_start.isoformat() if first_start else None,
        "as_of": today.isoformat(),
        "portfolio_return_pct": _pct(cum_p - 1) if first_start else None,
        "benchmark_return_pct": _pct(cum_b - 1) if first_start else None,
        "n_periods": len(periods),
        "periods_beating_benchmark": sum(
            1 for p in periods if p["started"] and p["benchmark_return_pct"] is not None
            and p["portfolio_return_pct"] > p["benchmark_return_pct"]),
        "periods": list(reversed(periods)),
    }


def hide_open_picks(sc: dict) -> dict:
    """Public view of the scorecard: email subscribers see the current picks
    first. A portfolio that has not been replaced yet keeps its dates and its
    total return vs the S&P 500, but its stock names are withheld until the
    next portfolio closes it."""
    out = dict(sc)
    out["periods"] = [
        p if p.get("closed") else {**p, "picks": [], "picks_hidden": True}
        for p in sc.get("periods", [])
    ]
    return out


if __name__ == "__main__":
    # Dry run: print what the rule would pick today (or on a given date).
    # Reads only — stores nothing.   python -m jobs.investor_picks_job [YYYY-MM-DD]
    import sys
    from database import BgSessionLocal
    _db = BgSessionLocal()
    try:
        _d = datetime.strptime(sys.argv[1], "%Y-%m-%d").date() if len(sys.argv) > 1 else date.today()
        _r = compute(_db, _d)
        for _p in _r["picks"]:
            print(f"{_p['bucket']:9s} {_p['ticker']:6s} {_p['sector']:24s} w={_p['weight']:.3f} "
                  f"score={_p['score']:.2f} m6={_p['momentum']:+.1%}")
        print(json.dumps(_r["diagnostics"], indent=2))
    finally:
        _db.close()
