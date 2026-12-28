"""Trading days left with no bar after a bar was moved aside.

27 Dec 2026: the 26 Dec early-score write moved SITM's wrong 3x 'live' bar of
2026-11-20 into price_bars_excluded and nothing replaced it. Call 149729 ends
on Saturday 11-21, so its page took the 11-19 close (+51.23%) while its
verdict and Yahoo used 11-20 (+34.86%). Nothing noticed the empty day.

  * Any script that moves bars aside calls refuse_holes() in the same
    transaction, after its own inserts: a trading day left empty that a
    visible scored or pending call takes as its entry or exit stops the
    write, unless the plan lists those call ids (allowed_ids) because the
    same write marks them or the operator has accepted them.
  * The daily price check reports check_holes() beside the brake.
  * tests/test_price_bars_holes.py fails for any script that inserts into
    price_bars_excluded without calling refuse_holes.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

NEAR_DAYS = 3          # the price lookup takes the nearest bar; a call within 3 days of a hole can land on its neighbour
SCORED_OR_OPEN = ("hit", "near", "miss", "correct", "incorrect", "pending")


def _d(x):
    return x.date() if isinstance(x, datetime) else x


def _rows(conn, sql: str, params: dict):
    """Run one SELECT on a SQLAlchemy session/connection or a psycopg2 cursor."""
    if hasattr(conn, "mogrify"):                      # psycopg2 cursor
        conn.execute(re.sub(r"(?<!:):(\w+)", r"%(\1)s", sql), params)
        return conn.fetchall()
    from sqlalchemy import text
    return conn.execute(text(sql), params).fetchall()


def holes_from_rows(rows) -> dict:
    """{ticker: {date}} of trading days among (ticker, bar_date) rows."""
    from services.price_bars_check import is_trading_day
    out: dict = {}
    for tk, d in rows:
        d = _d(d)
        if d and is_trading_day(d):
            out.setdefault(tk, set()).add(d)
    return out


def calls_touching(calls, holes: dict) -> list:
    """calls: (id, ticker, entry_day, exit_day). [(id, ticker, side, call_day,
    hole_day)] for a call whose entry or exit day is a hole, or lies within
    NEAR_DAYS of one with no trading day in between that has a bar."""
    from services.price_bars_check import is_trading_day
    out = []
    for pid, tk, d0, d1 in calls:
        hs = holes.get(tk)
        if not hs:
            continue
        for side, d in (("entry", _d(d0)), ("exit", _d(d1))):
            if d is None:
                continue
            best = None
            for h in hs:
                gap = abs((h - d).days)
                if gap > NEAR_DAYS:
                    continue
                lo = min(h, d)
                between = (lo + timedelta(days=k) for k in range(gap + 1))
                if all(x == h or x in hs or not is_trading_day(x) for x in between):
                    if best is None or gap < abs((best - d).days):
                        best = h
            if best is not None:
                out.append((pid, tk, side, d, best))
    return out


def find_holes(conn, keys=None) -> dict:
    """Trading-day rows of price_bars_excluded with no row left in price_bars
    (all of them, or only those among keys [(ticker, date)])."""
    sql = """SELECT DISTINCT e.ticker, e.bar_date FROM price_bars_excluded e
              WHERE EXTRACT(ISODOW FROM e.bar_date) BETWEEN 1 AND 5
                AND NOT EXISTS (SELECT 1 FROM price_bars b
                                 WHERE b.ticker = e.ticker AND b.bar_date = e.bar_date)"""
    if keys is not None:
        keys = list(keys)
        if not keys:
            return {}
        tks = sorted({k[0] for k in keys})
        sql += " AND e.ticker = ANY(:t)"
        rows = _rows(conn, sql, {"t": tks})
        want = {(k[0], _d(k[1]) if not isinstance(k[1], str) else date.fromisoformat(k[1][:10])) for k in keys}
        rows = [r for r in rows if (r[0], _d(r[1])) in want]
    else:
        rows = _rows(conn, sql, {})
    return holes_from_rows(rows)


def _calls_on(conn, tickers, visible_only=True) -> list:
    if not tickers:
        return []
    vis = ""
    if visible_only:
        from services.prediction_visibility import visible_where_sql
        vis = " AND " + visible_where_sql("p", True)
    rows = _rows(conn, f"""
        SELECT p.id, p.ticker, p.prediction_date,
               COALESCE(p.evaluation_date, p.prediction_date + make_interval(days => COALESCE(p.window_days, 90)))
          FROM predictions p
         WHERE p.ticker = ANY(:t) AND p.outcome = ANY(:o){vis}""",
                 {"t": sorted(tickers), "o": list(SCORED_OR_OPEN)})
    return [(r[0], r[1], r[2], r[3]) for r in rows]


def check_after_move(conn, keys) -> tuple[dict, list]:
    """(holes among the moved keys, calls touching them)."""
    holes = find_holes(conn, keys)
    return holes, calls_touching(_calls_on(conn, holes), holes)


def refuse_holes(conn, keys, allowed_ids=()) -> list:
    """Call inside the write's transaction, after its inserts. Raises
    SystemExit (the caller rolls back) when a moved key leaves a trading day
    empty that a visible scored or pending call uses and the call is not in
    allowed_ids. Returns the touching calls."""
    holes, touch = check_after_move(conn, keys)
    allowed = {int(x) for x in allowed_ids}
    bad = [t for t in touch if int(t[0]) not in allowed]
    if bad:
        sample = ", ".join(f"{p} {tk} {side} {d} hole {h}" for p, tk, side, d, h in bad[:10])
        raise SystemExit(f"STOP: {len(bad)} calls take their entry or exit on a trading day this write "
                         f"leaves with no bar ({sum(len(v) for v in holes.values())} days); put a real bar "
                         f"back or list the calls in the plan. First: {sample}")
    return touch


def check_holes(conn) -> dict:
    """Daily line: trading days with no bar after a move, and the visible
    scored or pending calls on them (not part of ok / the brake)."""
    holes = find_holes(conn)
    touch = calls_touching(_calls_on(conn, holes), holes) if holes else []
    n = sum(len(v) for v in holes.values())
    return {"ok": not touch, "count": len({t[0] for t in touch}), "holes": n,
            "rows": [f"{n} days with no bar on {len(holes)} tickers"]
            + [f"{p} {tk} {side} {d} (no bar {h})" for p, tk, side, d, h in touch[:20]]}
