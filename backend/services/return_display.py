"""
Return display validity — split "is this return trustworthy?" from "how do we
bound the number?".

Background: the 2026-06-08 sweep added a blanket +200% cap (eval_caps.bounded_return)
that did double duty — it hid corrupted entry_prices AND clamped the upside, so
genuine winners flattened to "+200%". This module replaces the cap on the DISPLAY
path with a price_bars-backed VALIDITY check, then shows the TRUE return.

A row's return is TRUSTWORTHY iff:
  - price_bars has a close near prediction_date (the entry/ref) AND near the
    evaluation date (so the move is real, not invented), and
  - the stored entry_price is within ENTRY_TOLERANCE of that ref close, and
  - the direction math is valid (a long can't be below -100%).

If price_bars has no coverage, the row is UNVERIFIED → caller renders "—".

Display bounds that remain (real-world, not arbitrary):
  - a P&L return is floored at -100% (no position loses more than its capital;
    a short whose stock more-than-doubled is a real loss but shown as -100%);
  - an ABSOLUTE backstop at +/-2000% catches anything corrupt that slips the
    entry-tolerance check → treated as untrustworthy → "—".

Splits (2026-12-26, rule v3 after two Yahoo checks): price_bars holds some
tickers unadjusted around a split (the table's closes jump by the split
factor). A raw ref-vs-eval comparison then shows the split as the move: SITM
(3:1 on 2026-12-07) showed -49.6% on a call that was a hit at about +51%.
For the lasting, split-sized jumps between the call and the evaluation:
  * the eval close is put back at the call's scale for a jump the split table
    lists (by the table's own factor);
  * an unlisted jump (a drop of a third, a half, ... or a rise of any size)
    is a REAL move unless the stored verdict decides it: on a hit, when one
    reading gains and the other loses, the gain is shown (SITM 3:1, missing
    from the table). Biotech crashes have split sizes, and the second Yahoo
    check (2026-12-27) found unlisted 5x+ rises that were real or matched
    Yahoo (PROK, DEO.BA, CCG, OPAD, BDRBF), so rises are no longer taken out;
  * foreign listings (a ticker with an exchange suffix such as .BA, .L, .DE)
    are left as they are: the split table does not cover their ratio changes
    (MCD.BA, DEO.BA);
  * nothing is taken out, and the value is shown exactly as before, when the
    window also holds another lasting move of 45% or more that is not
    split-sized, or split-sized jumps in both directions: the table then
    holds a stretch at another scale that comes back (a feed fault), and the
    raw ref-vs-eval reading is already on one scale. Yahoo check 2026-12-27:
    CAN/MBRX/OPAD (listed reverse split plus such a stretch) and NONOF/PROK/
    RSMDF/BKGFY moved from right to wrong under rule v2.
A window with no split-sized jump is shown exactly as before.
price_bars ONLY — no paid API calls.
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from typing import Optional

ENTRY_TOLERANCE = 0.10   # entry within 10% of the price_bars close on prediction_date
RETURN_FLOOR = -100.0    # a P&L return can never sit below -100%
RETURN_EXTREME = 2000.0  # |return| above this = corrupt → untrustworthy

# A day-over-day jump in price_bars that looks like a split: within 3% of one
# of these factors (or its inverse) and the next bar stays at the new level.
SPLIT_FACTORS = tuple(float(n) for n in range(2, 51)) + (1.5, 2.5)
SPLIT_TOL = 0.03
SPLIT_LISTED_DAYS = 4          # split table date within this many days of the jump
_JUMP_TTL = 6 * 3600           # per-process cache of each ticker's jumps
_JUMP_CACHE: dict = {}         # ticker -> (loaded_at, [(bar_date, ratio)] split jumps, [bar_date] other lasting big moves, [(bar_date, ratio)] the same moves)
_JUMP_CHUNK = 200              # tickers per jump query
_JUMP_FAILURES = 0             # failed jump queries (the old rule was used)
# A script that rewrites stored prices or adds splits sets the config row
# price_data_epoch (services/price_data_epoch.bump). Each process looks at it
# at most once a minute and drops its jump cache when it has changed, so the
# site stops using pre-repair jumps within about a minute, not 6 hours
# (2026-12-27: "RIGHT -61%" on SITM 151753 for hours after the bar repair).
_EPOCH_CHECK_EVERY = 60
_EPOCH_STATE = {"checked": 0.0, "value": None, "seen": False}
_SPLIT_FAILURES = 0            # failed split-table reads (shown without listed splits)
_COIN_FAILURES = 0             # failed coin-price reads (coin rows shown as "—")
_HIT = ("hit", "correct")
_V5 = True                     # rule v5 on (scripts/split_v5_check_readonly.py compares with it off)
_V5_RATIO_GUARD = True   # v5.2: only plain split ratios (see _split_ratio_class); False = v5 as read in v5r1
_V6 = True               # v6: other real big moves no longer block a confirmed split (see _confirmed_listed); False = v5.2


def split_ratio(prev_close, close, next_close=None) -> Optional[float]:
    """close/prev_close when the jump is split-sized and lasting, else None."""
    try:
        prev_close, close = float(prev_close), float(close)
    except (TypeError, ValueError):
        return None
    if prev_close <= 0 or close <= 0:
        return None
    r = close / prev_close
    j = 1.0 / r if r < 1 else r
    if not any(abs(j / f - 1) <= SPLIT_TOL for f in SPLIT_FACTORS):
        return None
    if next_close is not None:
        try:
            n = float(next_close)
        except (TypeError, ValueError):
            n = None
        if n and n > 0 and not (0.8 <= n / close <= 1.25):
            return None  # it came back: a one-day glitch, not a split
    return r


def _as_date(d):
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    try:
        return date.fromisoformat(str(d)[:10])
    except ValueError:
        return None


def _split_jumps(db, tickers) -> dict:
    """{ticker: [(bar_date, ratio)]} of lasting split-sized jumps in price_bars.
    One query per 200 tickers not cached; a failure leaves them without jumps."""
    now = time.time()
    _check_epoch(db, now)
    want = sorted({t for t in tickers if t})
    miss = [t for t in want if t not in _JUMP_CACHE or now - _JUMP_CACHE[t][0] > _JUMP_TTL]
    for i in range(0, len(miss), _JUMP_CHUNK):
        _load_jumps(db, miss[i:i + _JUMP_CHUNK], now)
    return {t: ([] if _foreign(t) else _JUMP_CACHE.get(t, (0, [], [], []))[1]) for t in want}


def _check_epoch(db, now) -> None:
    """Drop the jump cache when price_data_epoch has changed since the last
    look (at most one tiny query a minute). A failed read changes nothing."""
    if now - _EPOCH_STATE["checked"] < _EPOCH_CHECK_EVERY:
        return
    _EPOCH_STATE["checked"] = now
    from sqlalchemy import text as _t
    from services.price_data_epoch import KEY
    try:
        with db.begin_nested():
            row = db.execute(_t("SELECT value FROM config WHERE key = :k"), {"k": KEY}).fetchall()
        value = row[0][0] if row else None
    except Exception:
        return
    if _EPOCH_STATE["seen"] and value != _EPOCH_STATE["value"]:
        _JUMP_CACHE.clear()
    _EPOCH_STATE["value"], _EPOCH_STATE["seen"] = value, True


def _foreign(ticker) -> bool:
    """A listing with an exchange suffix (MCD.BA, 0NX2.L), not a US share class (BRK.B)."""
    t = (ticker or "").upper()
    return "." in t and len(t.rsplit(".", 1)[1]) >= 2


def _other_moves(db, tickers) -> dict:
    """{ticker: [bar_date]} of lasting day-over-day moves of 45% or more that
    are not split-sized (same query and cache as _split_jumps)."""
    _split_jumps(db, tickers)
    return {t: _JUMP_CACHE.get(t, (0, [], [], []))[2] for t in sorted({t for t in tickers if t})}


def _other_moves_r(db, tickers) -> dict:
    """{ticker: [(bar_date, ratio)]}: the same moves as _other_moves, with
    close / previous close (rule v5 checks them against a listed split)."""
    _split_jumps(db, tickers)
    return {t: ([] if _foreign(t) else _JUMP_CACHE.get(t, (0, [], [], []))[3])
            for t in sorted({t for t in tickers if t})}


def _lasting(close, next_close) -> bool:
    try:
        n = float(next_close) if next_close is not None else None
    except (TypeError, ValueError):
        n = None
    return not (n and n > 0 and float(close) > 0) or 0.8 <= n / float(close) <= 1.25


def _not_back(prev_close, close, next_close) -> bool:
    """A big move whose next day moves again (outside 0.8-1.25) but does not
    come back: the next close stays more than half the move (log) away from
    the previous close. XAIR 2026-07-13: listed 1:20 shown as x17.96, next day
    -23% (x0.77). Rule v6 uses these only next to a listed split."""
    import math
    try:
        pv, c, n = float(prev_close), float(close), float(next_close)
    except (TypeError, ValueError):
        return False
    if pv <= 0 or c <= 0 or n <= 0:
        return False
    a = math.log(c / pv)
    return abs(math.log(n / pv)) >= abs(a) / 2 and math.log(n / pv) * a > 0


def _loose_moves(db, tickers) -> dict:
    """{ticker: [(bar_date, ratio)]} of big moves that _not_back keeps (v6)."""
    _split_jumps(db, tickers)
    return {t: ([] if _foreign(t) else (_JUMP_CACHE.get(t, (0, [], [], [], []))[4:5] or [[]])[0])
            for t in sorted({t for t in tickers if t})}


def _load_jumps(db, miss, now) -> None:
    """One query for a chunk of tickers; a failure is counted and leaves them
    without jumps (the old display rule) until the next try."""
    global _JUMP_FAILURES
    from sqlalchemy import text as _t
    if miss:
        found = {t: [] for t in miss}
        other = {t: [] for t in miss}
        loose = {t: [] for t in miss}
        try:
            with db.begin_nested():
                rows = db.execute(_t("""
                    SELECT ticker, bar_date, close, prev, nxt FROM (
                        SELECT ticker, bar_date, close,
                               LAG(close) OVER w AS prev, LEAD(close) OVER w AS nxt
                        FROM price_bars WHERE ticker = ANY(:tks)
                        WINDOW w AS (PARTITION BY ticker ORDER BY bar_date)
                    ) x
                    WHERE prev > 0 AND close > 0
                      AND (close >= prev * 1.45 OR close * 1.45 <= prev)
                """), {"tks": miss}).fetchall()
            for tk, d, c, pv, nx in rows:
                r = split_ratio(pv, c, nx)
                if r:
                    found.setdefault(tk, []).append((_as_date(d), r))
                elif _lasting(c, nx):
                    other.setdefault(tk, []).append((_as_date(d), float(c) / float(pv)))
                elif _not_back(pv, c, nx):
                    loose.setdefault(tk, []).append((_as_date(d), float(c) / float(pv)))
        except Exception:
            _JUMP_FAILURES += 1
            return
        if len(_JUMP_CACHE) > 50000:
            _JUMP_CACHE.clear()
        for t in miss:
            moves = sorted(other.get(t, []))
            _JUMP_CACHE[t] = (now, sorted(found.get(t, [])), [d for d, _r in moves], moves,
                              sorted(loose.get(t, [])))


def _listed_splits(db, tickers) -> dict:
    """{ticker: [(date, factor)]} from the split table (fmp_splits)."""
    from sqlalchemy import text as _t
    out = {}
    want = sorted({t for t in tickers if t})
    if not want:
        return out
    try:
        with db.begin_nested():
            rows = db.execute(_t(
                "SELECT UPPER(symbol), date, numerator, denominator FROM fmp_splits "
                "WHERE UPPER(symbol) = ANY(:tks)"), {"tks": want}).fetchall()
        for tk, d, num, den in rows:
            if num and den and float(num) > 0 and float(den) > 0:
                out.setdefault(tk, []).append((_as_date(d), float(num) / float(den)))
    except Exception:
        global _SPLIT_FAILURES
        _SPLIT_FAILURES += 1
        return {}
    return out


def _listed_factor(jump_day, ratio, listed):
    """The split table's own price factor (new close / old close) for a jump it
    lists, else None."""
    for d, f in listed:
        if d and abs((d - jump_day).days) <= SPLIT_LISTED_DAYS and abs((1.0 / ratio) / f - 1) <= SPLIT_TOL:
            return 1.0 / f
    return None


def _is_listed(jump_day, ratio, listed) -> bool:
    return _listed_factor(jump_day, ratio, listed) is not None


def _snap(r):
    """The nearest whole split factor (or its inverse) for a split-sized ratio."""
    j = 1.0 / r if r < 1 else r
    f = min(SPLIT_FACTORS, key=lambda x: abs(j / x - 1))
    return f if r >= 1 else 1.0 / f


def _split_ratio_class(f):
    """'small', 'plain' or 'other' for a ratio the split table lists.

    small: under 1.2 either way (stock dividends such as 21:20 or 11:10). Rule
           v4 never takes them out (no 45% jump fits them), so v5 skips them.
    plain: within 0.2% of p/q with q <= 10, either way (3:2, 5:4, 4:3, 6:5,
           2:1, 1:8, 1:12.5 = 2:25 ...). The table stores whole numerator and
           denominator for real splits, so 0.2% is only float noise.
    other: anything else, e.g. spin-offs the table also lists: VRNT 1.963 on
           2021-02-02 (Cognyte, distributed 2021-02-01) and VGR 1.41 on
           2021-12-30 (Douglas Elliman, 1 for 2). The holder kept a real price
           loss there, so v5 must not take them out (v5r1, 12-27: it turned a
           -19.7% miss into +57.7%); the window goes to v4."""
    if not f or f <= 0:
        return "other"
    r = max(f, 1.0 / f)
    if r < 1.2:
        return "small"
    for q in range(1, 11):
        p = round(r * q)
        if p > q and abs(r - p / q) <= 0.002 * r:
            return "plain"
    return "other"


def _confirmed_listed(inside, listed, moves, v6=False):
    """Rule v5: [(split_day, price factor)] for listed splits that a clean
    window confirms, else []. A listed split is confirmed by a lasting move
    within SPLIT_LISTED_DAYS of its date, in its direction, of at least half
    and at most one and a half times its size in log terms (the split plus
    that day's real move: SITM 3:1 with a 17% fall the same day, x0.275).
    v5/v5.2: the window counts only when EVERY lasting big move in it confirms
    a listed split; any other one leaves the decision to rule v4. v6 (_V6):
    other big moves stay in as real moves, and the window goes to v4 only when
    one of them comes back (a stretch at another scale, CAN/MBRX/OPAD)."""
    import math
    cand = sorted(set(inside) | set(moves))
    if not cand:
        return []
    out, used = [], set()
    for sd, f in sorted(listed):
        if not sd or not f or f <= 0 or f == 1:
            continue
        kind = _split_ratio_class(f) if _V5_RATIO_GUARD else "plain"
        if kind == "small":
            continue                                  # v4 never takes these out either
        if kind != "plain":
            return []                                 # spin-off or other: leave it to v4
        want = math.log(1.0 / f)                      # expected log price move
        best = None
        for d, r in cand:
            if (d, r) in used or not r or r <= 0 or abs((d - sd).days) > SPLIT_LISTED_DAYS:
                continue
            q = math.log(r) / want
            if 0.5 <= q <= 1.5 and (best is None or abs(q - 1) < best[0]):
                best = (abs(q - 1), (d, r))
        if best:
            used.add(best[1])
            out.append((sd, 1.0 / f))
    if not out:
        return []
    if len(used) != len(cand):
        if not v6:
            return []
        # v6 (12-28, XAIR 135983: a real x2.5 news jump on 2026-01-13 blocked
        # the listed 1:20 of 2026-07-13, shown +72% where the holder lost 91%):
        # other big moves are real moves and stay in, unless one of them comes
        # back (an opposite move of 0.5-1.5x its size in log terms, matched or
        # not): a stretch at another scale, CAN/MBRX/OPAD -> v4.
        logs = [math.log(r) for _d, r in cand if r and r > 0]
        for d, r in cand:
            if (d, r) in used or not r or r <= 0:
                continue
            a = math.log(r)
            for b in logs:
                if a * b < 0 and 0.5 <= abs(b / a) <= 1.5:
                    return []
    return out


def split_factors(inside, listed, others=(), moves=None, v6=False):
    """(factor to take out, factor the verdict may settle) for the jumps in a
    window (module docstring, rules v3 and v5). others: dates of other lasting
    big moves inside the window; moves: the same moves with their ratios
    (rule v5; None = v4 behaviour)."""
    if moves is not None and listed:
        conf = _confirmed_listed(list(inside), listed, list(moves), v6)
        if conf:
            take = 1.0
            for _sd, pf in conf:
                take *= pf
            return take, 1.0
    if not inside or others:
        return 1.0, 1.0
    if any(r > 1 for _d, r in inside) and any(r < 1 for _d, r in inside):
        return 1.0, 1.0  # a stretch at another scale that comes back: one scale already
    take, maybe = 1.0, 1.0
    for d, r in inside:
        f = _listed_factor(d, r, listed)
        if f is not None:
            take *= f
        else:
            maybe *= _snap(r)
    return take, maybe


def _agrees(v, s) -> bool:
    return v is not None and s is not None and abs(v - s) <= max(3.0, 0.1 * abs(s))


def _pick(direction, entry, ref, ev, outcome, jumps, listed, d0, d1, others=(), moves=None,
          stored=None, loose=()) -> Optional[float]:
    """Display value with lasting split-sized jumps in (d0, d1] handled (module docstring)."""
    inside = [(d, r) for d, r in jumps if d and d0 < d <= d1]
    oth = [d for d in (others or ()) if d and d0 < d <= d1]
    mv = None if moves is None else [(d, r) for d, r in moves if d and d0 < d <= d1]
    take, maybe = split_factors(inside, listed, oth, mv)
    val = _display_from_closes(direction, entry, ref, ev / take if ev else ev)
    if maybe != 1.0 and outcome in _HIT:
        b = _display_from_closes(direction, entry, ref, ev / (take * maybe) if ev else ev)
        if val is not None and b is not None and (val > 0) != (b > 0) and min(val, b) < 0:
            val = max(val, b)  # a right call: the reading that shows a gain
    if _V6 and mv is not None and listed and stored is not None and not _agrees(val, stored):
        # Rule v6 (12-28): a confirmed listed split comes out even when other
        # real big moves sit in the window (XAIR 135983: a x2.5 news jump
        # blocked the listed 1:20; shown +72%, the holder lost 91%), but ONLY
        # when that brings the shown value to the verdict's own stored return.
        # It never moves a row away from it (the CAN stretch, raw right, stays).
        # A big move next to a listed split that is followed by another big
        # day (not a come-back) also confirms it (_not_back).
        near = [(d, r) for d, r in (loose or ()) if d and d0 < d <= d1
                and any(sd and abs((d - sd).days) <= SPLIT_LISTED_DAYS for sd, _f in listed)]
        t6, _m6 = split_factors(inside, listed, oth, mv + near, v6=True)
        if t6 != take:
            v6 = _display_from_closes(direction, entry, ref, ev / t6 if ev else ev)
            if _agrees(v6, stored):
                val = v6
    return val


NO_RETURN_OUTCOMES = ("unresolved", "needs_review")


def stored_return_for_list(outcome, stored, deferred=False, deferred_reason=None):
    """Return a non-scored row may show in a list, from its stored value.

    A row taken out of scoring (outcome unresolved / needs_review, or labelled
    "being re-checked": evaluation_deferred with a reason starting
    "rechecking") shows no return: its stored number is the very value that
    was found doubtful (12-27: SFUN 170305 deferred with its stored -100 still
    listed on the profile as "-100% for this call"). Other non-scored rows keep
    their stored value as before."""
    if (outcome or "") in NO_RETURN_OUTCOMES:
        return None
    if deferred and str(deferred_reason or "").startswith("rechecking"):
        return None
    return stored


def _display_from_closes(direction, entry, ref, ev) -> Optional[float]:
    """Shared validity + display math. Returns the displayable percent or None
    ("—"). No upper cap; shorts/holds floored at -100; impossible long (< -100%)
    or extreme (> 2000%) → None."""
    if ref is None or ref <= 0:
        return None  # no price_bars coverage → unverified
    if entry is None or entry <= 0:
        return None
    if abs(entry - ref) / ref > ENTRY_TOLERANCE:
        return None  # stored entry_price not trustworthy
    if ev is None or ev <= 0:
        return None
    raw_move = (ev - ref) / ref * 100.0
    true_ret = -raw_move if (direction or "").lower() == "bearish" else raw_move
    # A long (bullish) cannot fall below -100%; if it computes there the data is
    # corrupt, not a real return → unverified.
    if (direction or "").lower() == "bullish" and true_ret < RETURN_FLOOR:
        return None
    disp = max(RETURN_FLOOR, true_ret)  # floor shorts/holds at -100
    if disp > RETURN_EXTREME or disp < RETURN_FLOOR:
        return None  # absolute backstop
    return round(disp, 2)


def verified_true_return(
    db, ticker, direction, entry_price, prediction_date, evaluation_date, window_days,
    outcome=None, stored=None,
) -> Optional[float]:
    """Single-row recompute of the TRUE direction-signed return from price_bars,
    or None when unverified/invalid (caller → "—"). For batches prefer
    verified_true_returns_batch — one round-trip instead of two per row."""
    try:
        from services.price_store import get_close
    except Exception:
        return None
    if not ticker or not prediction_date or not entry_price:
        return None
    try:
        entry = float(entry_price)
    except (TypeError, ValueError):
        return None
    if entry <= 0:
        return None
    eval_date = evaluation_date or (prediction_date + timedelta(days=window_days or 90))
    if _coin_priced(ticker):
        got = verified_true_returns_batch(db, [(0, ticker, direction, entry_price,
                                                prediction_date, evaluation_date, window_days, outcome, stored)])
        return got.get(0)
    ref = get_close(ticker, prediction_date, db=db)
    ev = get_close(ticker, eval_date, db=db)
    tk = ticker.upper()
    jumps = _split_jumps(db, [tk]).get(tk, [])
    moves = _other_moves_r(db, [tk]).get(tk, [])
    loose = _loose_moves(db, [tk]).get(tk, []) if _V6 else []
    listed = _listed_splits(db, [tk]).get(tk, []) if (jumps or moves or loose) else []
    others = _other_moves(db, [tk]).get(tk, []) if jumps else []
    return _pick(direction, entry, ref, ev, outcome, jumps, listed,
                 _as_date(prediction_date), _as_date(eval_date), others, moves if _V5 else None,
                 _f_or_none(stored), loose)


def _f_or_none(x):
    try:
        return None if x is None or x == "" else float(x)
    except (TypeError, ValueError):
        return None


def _coin_priced(ticker) -> bool:
    """True for coins that are ALWAYS scored as the coin (BTC, ETH, XRP...).
    Their letters are also ETF / stock tickers in price_bars, so they must be
    checked against the coin price table, never price_bars. Collision symbols
    (LTC, SOL, ...) stay on price_bars: there the equity is the analyst call."""
    try:
        from crypto_prices import is_crypto, COLLISION_SYMBOLS
    except Exception:
        return False
    t = (ticker or "").upper()
    return is_crypto(t) and t not in COLLISION_SYMBOLS


def verified_true_returns_batch(db, items) -> dict:
    """Batched recompute — collapses 2 price_bars lookups per row into ONE query
    via unnest, so a forecaster-profile page costs one round-trip, not 2N
    (per-row get_close measured ~5.9s for a 20-row page; batched ~0.15s).

    items: iterable of (key, ticker, direction, entry_price, prediction_date,
    evaluation_date, window_days[, outcome[, stored actual_return]]). Returns {key: display_percent or
    None}. Pass the stored outcome where the caller has it: it settles a
    split-sized jump the split table does not list (module docstring). Pass the
    stored actual_return too: rule v6 only fires when it brings the shown value
    to it.
    """
    from sqlalchemy import text as _t

    out = {}
    meta = {}      # key -> (direction, entry, ) once validated for the math step
    slot_key = []  # parallel arrays for the unnest lookup
    tickers = []
    dates = []
    for it in items:
        (key, ticker, direction, entry_price, pd, ed, wd), outcome = it[:7], (it[7] if len(it) > 7 else None)
        stored = _f_or_none(it[8]) if len(it) > 8 else None
        if not ticker or not pd or entry_price in (None, ""):
            out[key] = None
            continue
        try:
            entry = float(entry_price)
        except (TypeError, ValueError):
            out[key] = None
            continue
        if entry <= 0:
            out[key] = None
            continue
        eval_date = ed or (pd + timedelta(days=wd or 90))
        meta[key] = (direction, entry, ticker.upper(), outcome, _as_date(pd), _as_date(eval_date), stored)
        slot_key.append((key, "ref")); tickers.append(ticker.upper()); dates.append(pd)
        slot_key.append((key, "eval")); tickers.append(ticker.upper()); dates.append(eval_date)

    closes = {}
    if slot_key:
        # Coins read the coin price table (BTCUSD...), everything else
        # price_bars. A coin must never be checked against the ETF that
        # shares its letters.
        from services.price_fetch import crypto_table_symbol
        eq = [i for i, tk in enumerate(tickers) if not _coin_priced(tk)]
        coin = [i for i, tk in enumerate(tickers) if _coin_priced(tk)]
        lookups = (
            (eq, "price_bars", "b.ticker", "b.bar_date", lambda tk: tk),
            (coin, "fmp_crypto_prices", "b.symbol", "b.date", crypto_table_symbol),
        )
        for idxs, table, key_col, date_col, to_key in lookups:
            if not idxs:
                continue
            sql = _t(f"""
                SELECT u.idx,
                       (SELECT b.close FROM {table} b
                         WHERE {key_col} = u.tk
                           AND {date_col} BETWEEN u.td - 10 AND u.td + 10
                         ORDER BY ABS({date_col} - u.td) LIMIT 1)
                FROM unnest(:idxs ::int[], :tks ::text[], :tds ::date[]) AS u(idx, tk, td)
            """)
            params = {"idxs": idxs, "tks": [to_key(tickers[i]) for i in idxs],
                      "tds": [dates[i] for i in idxs]}
            try:
                if table == "price_bars":
                    rows = db.execute(sql, params).fetchall()
                else:
                    # Savepoint: a missing coin table must not abort the
                    # caller's transaction.
                    with db.begin_nested():
                        rows = db.execute(sql, params).fetchall()
            except Exception:
                if table == "price_bars":
                    return out  # leave every still-pending key as None ("—") on failure
                global _COIN_FAILURES
                _COIN_FAILURES += 1
                continue  # coins stay None ("—")
            for idx, close in rows:
                closes[slot_key[idx]] = float(close) if close is not None else None

    eq_tks = {m[2] for m in meta.values() if not _coin_priced(m[2])}
    jumps = _split_jumps(db, eq_tks) if eq_tks else {}
    moves = _other_moves_r(db, eq_tks) if eq_tks else {}
    loose = _loose_moves(db, eq_tks) if (eq_tks and _V6) else {}
    with_jumps = [t for t, j in jumps.items() if j]
    with_any = sorted({t for t in eq_tks if jumps.get(t) or moves.get(t) or loose.get(t)})
    listed = _listed_splits(db, with_any) if with_any else {}
    others = _other_moves(db, with_jumps) if with_jumps else {}
    for key, (direction, entry, tk, outcome, d0, d1, stored) in meta.items():
        out[key] = _pick(direction, entry, closes.get((key, "ref")), closes.get((key, "eval")),
                         outcome, jumps.get(tk, []), listed.get(tk, []), d0, d1, others.get(tk, []),
                         moves.get(tk, []) if _V5 else None, stored, loose.get(tk, []))
    return out


__all__ = [
    "verified_true_return", "verified_true_returns_batch", "split_ratio",
    "ENTRY_TOLERANCE", "RETURN_FLOOR", "RETURN_EXTREME",
]
