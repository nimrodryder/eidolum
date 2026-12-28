"""Split guard for the scorers (28 Dec 2026).

Neither live scorer (jobs/evaluator.py: the 15-minute loop and the daily
sweep; jobs/historical_evaluator.py: the batch scorer) knew about stock
splits. They compare the entry close with the exit close as stored, so a call
whose window crosses a split was scored on two different share scales: ALIT
147709 (1-for-20 on 2026-06-30) stored "right, +200" for a stock that fell
73%; AGIG and XAIR the same. The split table (fmp_splits) only fixed the
SHOWN return (services/return_display), never the stored verdict.

Before a call is scored, ``check`` looks at the stored bars between the call
date and the exit day:

  * a split the table lists, whose day shows the split-sized move in the bars
    ("raw", services/verdict_rule.classify_split): the exit price is put on
    the call's share scale (times the split ratio) and the call is scored
    normally. No hold.
  * a listed split the bars have already been adjusted for: nothing to do.
  * a listed split the bars cannot place ("unclear", e.g. no bar after the
    split day yet): HOLD.
  * a one-day move of x2.8 or more, or x0.55 or less, that no listed split
    explains and nobody has cleared: HOLD. Real moves that size happen (XAIR
    rose about x2.5 on news on 2026-01-13; x2.5 stays under the line), so a
    hold is never final: see ``release_held``.

A held call gets evaluation_deferred = TRUE with reason
"rechecking_split:<why>": the site shows it as "Being re-checked" and counts
it nowhere (services/prediction_visibility), and the scorers skip it.

How a held call gets its score (no pile-up):
  * ``release_held`` (daily, from the sweep) re-runs the check for every held
    call. When the cause is gone (the split row was added, the jump was
    cleared, the missing bar arrived) the hold is lifted and the next scorer
    run scores the call, at the call's scale.
  * A jump is cleared by a config row ``split_clear:<TICKER>:<YYYY-MM-DD>``
    (value: who checked and against what, e.g. "yahoo: no split"), written by
    whoever checked the second source. A split is added as an fmp_splits row.

Kill switch: SPLIT_GUARD=off (scorers behave as before).
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from datetime import date, datetime

HOLD_PREFIX = "rechecking_split"
UP_JUMP = 2.8           # one-day rise that looks like a reverse split (1-for-3 or more)
DOWN_JUMP = 0.55        # one-day fall that looks like a forward split (2-for-1 or more)
LISTED_DAYS = 5         # a listed split explains a jump this many days away
CLEAR_KEY = "split_clear:{tk}:{d}"
_CACHE_TTL = 600

_cache: dict = {}       # ticker -> (loaded_at, listed [(date, ratio)], cleared {date})


@dataclass
class GuardResult:
    action: str                     # 'score' or 'hold'
    factor: float = 1.0             # multiply the exit price by this (call's share scale)
    reason: str = ""
    splits_used: list = field(default_factory=list)

    @property
    def hold(self) -> bool:
        return self.action == "hold"


def enabled() -> bool:
    return os.getenv("SPLIT_GUARD", "on").strip().lower() not in ("off", "0", "false", "no")


def _d(x) -> date | None:
    if x is None:
        return None
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    try:
        return date.fromisoformat(str(x)[:10])
    except ValueError:
        return None


def _series(prices: dict):
    from services.verdict_rule import Series
    bars = {}
    for k, v in (prices or {}).items():
        if str(k).startswith("_"):
            continue
        try:
            if v and float(v) > 0:
                bars[str(k)[:10]] = float(v)
        except (TypeError, ValueError):
            continue
    return Series(bars)


def check(prices: dict, entry_day, exit_day, listed, cleared=(), exit_price: float | None = None) -> GuardResult:
    """Pure rule. ``prices`` = {date_str: close} as the scorers hold them;
    ``listed`` = [(date, ratio)] from the split table (ratio = new shares per
    old share, 0.05 for a 1-for-20); ``cleared`` = dates of jumps a person or
    job has checked against a second source and found to be no split;
    ``exit_price`` = the price the scorer is about to use when it is not a
    stored bar (the live quote), so a split on the exit day is seen too."""
    from services.verdict_rule import classify_split
    d0, d1 = _d(entry_day), _d(exit_day)
    if not d0 or not d1 or d1 <= d0:
        return GuardResult("score")
    s = _series(prices)
    inside = sorted((_d(d), float(r)) for d, r in (listed or []) if _d(d) and r and d0 < _d(d) <= d1)
    factor, used = 1.0, []
    for ex, r in inside:
        if abs(r - 1) < 0.05:
            continue
        kind = classify_split(s, ex, r)
        if kind == "unclear":
            return GuardResult("hold", reason=f"{HOLD_PREFIX}:listed_split_unclear:{ex}")
        if kind == "raw":
            factor *= r
            used.append((ex.isoformat(), r))
    cleared = {_d(c) for c in (cleared or ()) if _d(c)}
    explained = [ex for ex, _ in inside]

    def unexplained(day: date, m: float) -> bool:
        if not (m >= UP_JUMP or m <= DOWN_JUMP):
            return False
        if any(abs((day - ex).days) <= LISTED_DAYS for ex in explained):
            return False
        return day not in cleared

    i0 = 0
    while i0 < len(s.d) and s.d[i0] < d0:
        i0 += 1
    last = None
    for i in range(max(i0, 1), len(s.d)):
        if s.d[i] > d1:
            break
        m = s.c[i] / s.c[i - 1]
        if unexplained(s.d[i], m):
            return GuardResult("hold", reason=f"{HOLD_PREFIX}:unlisted_jump:{s.d[i]}:x{m:.4g}")
        last = (s.d[i], s.c[i])
    if exit_price and exit_price > 0:
        prev = last or s.before(d1 if d1 not in s.d else d1)
        if prev and prev[1] > 0 and prev[0] < d1:
            m = float(exit_price) / prev[1]
            if unexplained(d1, m):
                return GuardResult("hold", reason=f"{HOLD_PREFIX}:unlisted_jump:{d1}:x{m:.4g} (quote)")
    return GuardResult("score", factor=factor, splits_used=used)


# ---------------------------------------------------------------- database side

def _load(tickers) -> None:
    """Listed splits and cleared jumps for the tickers not cached yet."""
    now = time.time()
    want = sorted({(t or "").upper() for t in tickers if t}
                  - {t for t, v in _cache.items() if now - v[0] < _CACHE_TTL})
    if not want:
        return
    from sqlalchemy import text
    from database import BgSessionLocal
    db = BgSessionLocal()
    try:
        listed: dict = {t: [] for t in want}
        for tk, d, num, den in db.execute(text(
                "SELECT UPPER(symbol), date, numerator, denominator FROM fmp_splits WHERE UPPER(symbol) = ANY(:t)"),
                {"t": want}).fetchall():
            if num and den and float(num) > 0 and float(den) > 0:
                listed[tk].append((_d(d), float(num) / float(den)))
        cleared: dict = {t: set() for t in want}
        keys = [CLEAR_KEY.format(tk=t, d="") for t in want]
        for (k,) in db.execute(text("SELECT key FROM config WHERE key LIKE 'split_clear:%%' AND "
                                    "split_part(key, ':', 2) = ANY(:t)"), {"t": want}).fetchall():
            parts = k.split(":")
            if len(parts) == 3 and _d(parts[2]):
                cleared.setdefault(parts[1], set()).add(_d(parts[2]))
        del keys
        for t in want:
            _cache[t] = (now, listed.get(t, []), cleared.get(t, set()))
    finally:
        db.close()


def guard(ticker: str, prices: dict, entry_day, exit_day, exit_price: float | None = None) -> GuardResult:
    """``check`` with the split table and cleared jumps read from the database
    (cached 10 minutes). Any failure to read them means: score as before,
    because a broken guard must not stop all scoring; it is logged."""
    if not enabled() or not ticker:
        return GuardResult("score")
    tk = ticker.upper()
    try:
        _load([tk])
        _, listed, cleared = _cache.get(tk, (0, [], set()))
    except Exception as e:  # never print the message: it can hold the host
        print(f"[split_guard] could not read the split table ({type(e).__name__}); scoring as before", flush=True)
        return GuardResult("score")
    return check(prices, entry_day, exit_day, listed, cleared, exit_price)


def release_held(db, fetch_history=None, max_rows: int = 5000) -> dict:
    """Re-check every call held by the guard; lift the hold where the cause is
    gone (split row added, jump cleared, bar arrived), so the next scorer run
    scores it at the call's scale. Returns counts."""
    from sqlalchemy import text
    if fetch_history is None:
        from jobs.historical_evaluator import _fetch_history as fetch_history
    rows = db.execute(text(
        "SELECT id, ticker, prediction_date, evaluation_date, window_days FROM predictions "
        "WHERE evaluation_deferred IS TRUE AND evaluation_deferred_reason LIKE :p "
        "AND (outcome = 'pending' OR outcome IS NULL OR outcome = '') ORDER BY id LIMIT :n"),
        {"p": HOLD_PREFIX + "%", "n": max_rows}).fetchall()
    _cache.clear()
    released, still = [], 0
    by_tk: dict = {}
    for r in rows:
        by_tk.setdefault((r[1] or "").upper(), []).append(r)
    for tk, rs in by_tk.items():
        prices = fetch_history(tk, None, None) or {}
        for pid, _t, pd, ed, wd in rs:
            g = guard(tk, prices, pd, ed)
            if g.hold:
                still += 1
            else:
                released.append(pid)
    if released:
        db.execute(text(
            "UPDATE predictions SET evaluation_deferred = FALSE, evaluation_deferred_reason = NULL "
            "WHERE id = ANY(:i) AND evaluation_deferred IS TRUE AND evaluation_deferred_reason LIKE :p"),
            {"i": released, "p": HOLD_PREFIX + "%"})
        db.commit()
    out = {"held_before": len(rows), "released": len(released), "still_held": still}
    print(f"[split_guard] release_held {out}", flush=True)
    return out
