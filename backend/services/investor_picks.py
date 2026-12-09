"""Investor picks — the stock-selection rule behind the weekly investor email.

This module is PURE: it takes plain rows and returns plain dicts. It never
touches the database, the network or the clock, so the exact same code can be
replayed over history (see scripts/replay_investor_picks.py) and unit-tested
without a DB. The DB loading / persisting lives in jobs/investor_picks_job.py.

THE RULE (chosen in the 2026-12 backtest, ~1,000 variants):

  1. Skill of an analyst, at a point in time = the alpha leaderboard metric
     (services/alpha_rank.py): average 13-week return above the S&P 500 of
     their BULLISH calls whose 13 weeks closed in the last 2 years, shrunk
     toward zero for small samples. Analysts with fewer than ALPHA_MIN_CALLS
     such calls have no skill reading and carry no weight.
     skill percentile = where the analyst stands among all rated analysts.

  2. Score of a stock = sum over every live call on it:
         sign * (skill percentile - 0.5)
     A bullish call from an above-median analyst adds, from a below-median
     analyst subtracts; bearish calls are the mirror image. A call is live
     for its own evaluation window: 12 months when it carries a price
     target, about 3 months when it does not — so calls with a target (the
     ones that carry the signal in the backtest) dominate the score.

  3. Momentum = the stock's price change over the last 6 months.

  4. Combined rank = percentile rank of the score + percentile rank of the
     momentum, among stocks with a positive score.

  5. The portfolio ("balanced" version — the one recommended for the email):
       core      70%: the best stock in each of the 11 sectors (ranked inside
                      the sector), equal weight.
       satellite 30%: the 3 best stocks overall that come from different
                      industries. "Different industry" is measured by who
                      covers them: a candidate is skipped when more than 30%
                      of its covering analysts also cover a stock already
                      chosen.
     Rebuilt once every 4 weeks.

The same skill percentiles also drive the two extra email sections:
  - fresh calls: new bullish calls from top-20% analysts on widely covered
    stocks (the 100 most-covered) — the only kind of fresh call that beat the market;
  - calls to ignore: new bullish calls from bottom-20% analysts — these lagged
    the market in 11 of 14 years.

Nothing here is a promise of future returns. The backtest numbers were chosen
with hindsight, and the rule lost money in its first live months (2026).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, asdict
from datetime import date, timedelta
from typing import Iterable, Mapping, Sequence

from services.alpha_rank import (
    ALPHA_MIN_CALLS, ALPHA_SHRINK_K, ALPHA_WINDOW_DAYS, shrunk_alpha_score,
)
from utils.sector import MORNINGSTAR_SECTORS

CORE = "core"
SATELLITE = "satellite"


@dataclass(frozen=True)
class PickParams:
    # --- analyst skill (shared with the alpha leaderboard) ---
    skill_window_days: int = ALPHA_WINDOW_DAYS
    min_calls: int = ALPHA_MIN_CALLS
    shrink_k: int = ALPHA_SHRINK_K
    # --- which calls count toward a stock's score ---
    # "own_window": a call is live for its own evaluation window (12 months
    #               with a price target, ~3 months without), capped at
    #               call_memory_days. This is the backtested default.
    # "target_only": only calls with a price target, live for call_memory_days.
    call_mode: str = "own_window"
    call_memory_days: int = 365
    default_window_days: int = 90
    # --- momentum ---
    momentum_days: int = 182
    # --- portfolio shape ---
    core_weight: float = 0.70
    n_satellite: int = 3
    satellite_pool: int = 40          # how far down the list to look for 3 diverse names
    # A stock is listed only if at least this many top-ranked analysts are
    # bullish on it. Without it a sector slot could be filled by a stock that
    # no top analyst backs (seen on live data, 2026-12-09).
    min_top_bulls: int = 1
    # True (the replayed rule): one of the three strongest can also be the best
    # stock of its sector, and then carries both weights. The email and the
    # page show such a stock ONCE with the combined weight. Replay 2012-2026:
    # forbidding the overlap cost about 4 points a year, so it stays allowed.
    allow_overlap: bool = True
    max_shared_coverage: float = 0.30
    coverage_days: int = 364          # "who covers this stock" look-back
    # --- extra email sections ---
    top_pct: float = 0.80             # top 20% of analysts
    bottom_pct: float = 0.20          # bottom 20%
    fresh_days: int = 7
    widely_covered_top_n: int = 100   # "widely covered" = one of the 100 most-covered stocks
    max_fresh: int = 8
    max_ignore: int = 8
    max_per_analyst: int = 2          # so one prolific analyst cannot fill a section

    def as_dict(self) -> dict:
        return asdict(self)


DEFAULT_PARAMS = PickParams()


# ── 1. analyst skill ─────────────────────────────────────────────────────────

def analyst_percentiles(skill_rows: Iterable[tuple], params: PickParams = DEFAULT_PARAMS) -> dict:
    """skill_rows: (forecaster_id, n_calls, mean_alpha_13w) per analyst, already
    restricted to bullish calls whose 13w window closed inside the skill window.

    Returns {forecaster_id: {"pct": 0..1, "n": n, "alpha": mean, "score": shrunk}}
    for analysts with at least ``min_calls`` calls. Percentile = share of rated
    analysts with a strictly lower score, so the best analyst is just under 1.0
    and the worst is 0.0. Ties share the same percentile.
    """
    rated = []
    for fid, n, mean in skill_rows:
        n = int(n or 0)
        if n < params.min_calls or mean is None:
            continue
        rated.append((fid, n, float(mean), shrunk_alpha_score(float(mean), n, params.shrink_k)))
    if not rated:
        return {}
    scores = sorted(r[3] for r in rated)
    total = len(scores)
    from bisect import bisect_left
    out = {}
    for fid, n, mean, score in rated:
        out[fid] = {"pct": bisect_left(scores, score) / total, "n": n, "alpha": mean, "score": score}
    return out


# ── 2. stock scores ──────────────────────────────────────────────────────────

def _sign(direction) -> int:
    if direction in (1, -1):
        return int(direction)
    d = str(direction or "").lower()
    return 1 if d == "bullish" else (-1 if d == "bearish" else 0)


def stock_scores(calls: Iterable[Mapping], skill: Mapping, as_of: date,
                 params: PickParams = DEFAULT_PARAMS) -> dict:
    """calls: dicts with forecaster_id, ticker, direction, call_date, window_days, has_target.

    Returns {ticker: {"score", "bulls", "bears", "backers": {fid: contribution}}}
    counting only live calls (see PickParams.call_mode) made strictly before
    ``as_of`` by a rated analyst.
    """
    out: dict = {}
    for c in calls:
        d = c["call_date"]
        if d >= as_of:
            continue
        if params.call_mode == "target_only":
            if not c.get("has_target"):
                continue
            live_days = params.call_memory_days
        else:
            live_days = min(int(c.get("window_days") or params.default_window_days),
                            params.call_memory_days)
        if d + timedelta(days=live_days) <= as_of:
            continue
        s = _sign(c["direction"])
        if not s:
            continue
        sk = skill.get(c["forecaster_id"])
        if sk is None:
            continue
        contrib = s * (sk["pct"] - 0.5)
        row = out.setdefault(c["ticker"], {"score": 0.0, "bulls": 0, "bears": 0, "backers": defaultdict(float)})
        row["score"] += contrib
        if sk["pct"] >= params.top_pct:
            if s > 0:
                row["bulls"] += 1
            else:
                row["bears"] += 1
        row["backers"][c["forecaster_id"]] += contrib
    return out


def coverage_sets(calls: Iterable[Mapping], as_of: date, params: PickParams = DEFAULT_PARAMS) -> dict:
    """{ticker: set(forecaster_id)} — everyone (rated or not, target or not) who
    made a directional call on the stock in the coverage look-back."""
    lo = as_of - timedelta(days=params.coverage_days)
    cov: dict = defaultdict(set)
    for c in calls:
        d = c["call_date"]
        if lo < d <= as_of and _sign(c["direction"]):
            cov[c["ticker"]].add(c["forecaster_id"])
    return cov


# ── 4. ranking ───────────────────────────────────────────────────────────────

def _pct_rank(values: Sequence[float]) -> list:
    """Average-rank percentile in (0, 1], same convention as pandas rank(pct=True)."""
    n = len(values)
    order = sorted(range(n), key=lambda i: values[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg / n
        i = j + 1
    return ranks


def _ranked(cands: list) -> list:
    """cands: dicts with ticker, score, momentum. Adds rank fields and returns
    them best-first. Ties broken by score, then ticker, so output is stable."""
    if not cands:
        return []
    rs = _pct_rank([c["score"] for c in cands])
    rm = _pct_rank([c["momentum"] for c in cands])
    for c, a, b in zip(cands, rs, rm):
        c["combined"] = a + b
    return sorted(cands, key=lambda c: (-c["combined"], -c["score"], c["ticker"]))


# ── 5. the portfolio ─────────────────────────────────────────────────────────

def build_picks(scores: Mapping, momentum: Mapping, sectors: Mapping, coverage: Mapping,
                params: PickParams = DEFAULT_PARAMS) -> dict:
    """Pick the balanced portfolio.

    scores    {ticker: stock_scores() row}
    momentum  {ticker: 6-month price change as a fraction}; a ticker missing
              here has no usable price history and cannot be picked
    sectors   {ticker: display sector}
    coverage  {ticker: set(forecaster_id)}

    Returns {"picks": [...], "core": [...], "satellite": [...], "skipped": {...}}.
    Each pick: ticker, bucket, sector, weight, score, momentum, combined,
    top_bulls, top_bears. Weights add up to 1.0 overall. With
    ``allow_overlap`` a stock can be in both buckets ("picks" then holds one
    row per bucket); without it the three strongest are taken first and each
    sector lists its best stock that is not one of them.
    """
    base = []
    for tk, row in scores.items():
        m = momentum.get(tk)
        if m is None or row["score"] <= 0 or row["bulls"] < params.min_top_bulls:
            continue
        base.append({
            "ticker": tk, "score": row["score"], "momentum": float(m),
            "sector": sectors.get(tk) or "Other",
            "top_bulls": row["bulls"], "top_bears": row["bears"],
        })

    # satellite: best overall, forced to come from different analyst "circles"
    ranked_all = _ranked([dict(c) for c in base])
    satellite, skipped = [], {}
    for cand in ranked_all[: params.satellite_pool]:
        a = coverage.get(cand["ticker"], set())
        clash = None
        for chosen in satellite:
            b = coverage.get(chosen["ticker"], set())
            if a and b and len(a & b) / min(len(a), len(b)) > params.max_shared_coverage:
                clash = chosen["ticker"]
                break
        if clash:
            skipped[cand["ticker"]] = clash
            continue
        satellite.append(cand)
        if len(satellite) >= params.n_satellite:
            break
    taken = set() if params.allow_overlap else {c["ticker"] for c in satellite}

    # core: best stock per sector, ranked inside the sector
    core = []
    by_sector = defaultdict(list)
    for c in base:
        if c["sector"] in MORNINGSTAR_SECTORS:
            by_sector[c["sector"]].append(dict(c))
    for sector in MORNINGSTAR_SECTORS:
        ranked = [r for r in _ranked(by_sector.get(sector, [])) if r["ticker"] not in taken]
        if ranked:
            core.append(ranked[0])

    # weights: if one bucket is empty the other takes the whole portfolio
    cw = params.core_weight if satellite else 1.0
    sw = (1.0 - params.core_weight) if core else 1.0
    picks = []
    for c in core:
        picks.append({**c, "bucket": CORE, "weight": cw / len(core)})
    for c in satellite:
        picks.append({**c, "bucket": SATELLITE, "weight": sw / len(satellite)})
    return {"picks": picks, "core": core, "satellite": satellite, "skipped": skipped,
            "n_candidates": len(base)}


# ── extra email sections ─────────────────────────────────────────────────────

def fresh_and_ignore(calls: Iterable[Mapping], skill: Mapping, coverage: Mapping, as_of: date,
                     params: PickParams = DEFAULT_PARAMS) -> dict:
    """New bullish calls from the last ``fresh_days``.

    fresh  = by a top-20% analyst on a widely covered stock
    ignore = by a bottom-20% analyst
    One row per (analyst, ticker), newest first, best / worst analysts first.
    """
    lo = as_of - timedelta(days=params.fresh_days)
    by_cov = sorted(coverage, key=lambda t: (-len(coverage[t]), t))
    wide = set(by_cov[: params.widely_covered_top_n])
    fresh, ignore, seen = [], [], set()
    for c in sorted(calls, key=lambda c: c["call_date"], reverse=True):
        d = c["call_date"]
        if not (lo < d <= as_of) or _sign(c["direction"]) <= 0:
            continue
        sk = skill.get(c["forecaster_id"])
        if sk is None:
            continue
        key = (c["forecaster_id"], c["ticker"])
        if key in seen:
            continue
        seen.add(key)
        row = {
            "forecaster_id": c["forecaster_id"], "ticker": c["ticker"], "call_date": d,
            "prediction_id": c.get("prediction_id"), "target_price": c.get("target_price"),
            "analyst_pct": sk["pct"], "analyst_alpha": sk["alpha"], "analyst_calls": sk["n"],
            "coverage": len(coverage.get(c["ticker"], ())),
        }
        if sk["pct"] >= params.top_pct and c["ticker"] in wide:
            fresh.append(row)
        elif sk["pct"] < params.bottom_pct:
            ignore.append(row)
    fresh.sort(key=lambda r: (-r["analyst_pct"], -r["coverage"], r["ticker"]))
    ignore.sort(key=lambda r: (r["analyst_pct"], -r["coverage"], r["ticker"]))

    def _capped(rows, limit):
        out, per = [], defaultdict(int)
        for r in rows:
            if per[r["forecaster_id"]] >= params.max_per_analyst:
                continue
            per[r["forecaster_id"]] += 1
            out.append(r)
            if len(out) >= limit:
                break
        return out

    return {"fresh": _capped(fresh, params.max_fresh), "ignore": _capped(ignore, params.max_ignore)}


def select(as_of: date, skill_rows: Iterable[tuple], calls: Sequence[Mapping],
           momentum: Mapping, sectors: Mapping, params: PickParams = DEFAULT_PARAMS) -> dict:
    """End-to-end: rows in, portfolio + email sections out."""
    skill = analyst_percentiles(skill_rows, params)
    scores = stock_scores(calls, skill, as_of, params)
    coverage = coverage_sets(calls, as_of, params)
    result = build_picks(scores, momentum, sectors, coverage, params)
    for p in result["picks"]:
        backers = scores[p["ticker"]]["backers"]
        top = sorted(backers.items(), key=lambda kv: -kv[1])[:5]
        p["backers"] = [{"forecaster_id": fid, "contribution": round(v, 4),
                         "pct": round(skill[fid]["pct"], 4)} for fid, v in top if v > 0]
        p["coverage"] = len(coverage.get(p["ticker"], ()))
    result.update(fresh_and_ignore(calls, skill, coverage, as_of, params))
    result["n_rated_analysts"] = len(skill)
    result["skill"] = skill
    return result
