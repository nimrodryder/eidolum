"""Daily sanity check of price_bars, the table every verdict is scored from.

Why (2026-12-25): from 7 Dec 2026 the nightly Massive job stored each day's
bars one calendar day late (bar date read from the feed's end-of-window
timestamp in UTC; Massive moved that timestamp from 16:00 to 20:00 New York). Saturdays got Friday's close, weekdays got the previous
day's close, and Mondays went missing. Nothing noticed for two weeks; a
hand comparison with Yahoo found it. Each of these checks alone would have
fired on the first bad night:

  1. weekend rows      no US stock has a Saturday or Sunday close
  2. full repeats      a guard ticker's bar equal in open, high, low, close
                       AND volume to its previous bar (two real trading days
                       never match on all five)
  3. missing days      a trading day (weekday, not an NYSE holiday) with no
                       SPY bar, older than the nightly job's normal lag
  4. second source     SPY's last closes compared with Tiingo (free key we
                       already hold); a date-shifted table disagrees on
                       nearly every day

Reported beside them (not part of ok / the brake):
  scored_early         calls scored before their exit-day close (26 Dec)
  holes                trading days whose bar was moved aside with nothing in
                       its place, and the visible scored or pending calls
                       whose entry or exit lands there (27 Dec: SITM 149729
                       showed +51% instead of +35%; services/price_bars_holes)
  scored_early_30d     the same over 30 days: early scores still standing (27 Dec)
  spikes               any ticker's bar in the window that jumps >1.6x or
                       <0.625x and is back within 15% the next bar, plus
                       rows whose source is 'live' (26 Dec 2026 read: 8,428
                       such one-day spikes in the table, e.g. a coin quote
                       61,171 filed inside the ~27 BTC fund series; a call
                       whose entry or exit lands on one is scored wrong)

Read-only on price_bars. The worker job keeps the result in
config['price_bars_check_last'] (JSON) and the daily health email shows each
check as a red/green line. PRICE_BARS_CHECK_BRAKE=on makes the evaluator
score nothing while the last check failed (off by default).

Run by hand: python -m services.price_bars_check
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta

from sqlalchemy import text as sql_text

GUARD_TICKERS = ("SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META")
LOOKBACK_DAYS = 21
SECOND_SOURCE_TICKER = "SPY"
SECOND_SOURCE_TOL = 0.0025          # 0.25%: same close from two feeds agrees to cents
CONFIG_KEY = "price_bars_check_last"
SPIKE_UP, SPIKE_DOWN, SPIKE_BACK = 1.6, 0.625, 0.15

# NYSE full-day closures. Update once a year (source: nyse.com holidays page).
NYSE_HOLIDAYS = {
    date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3),
    date(2026, 5, 25), date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7),
    date(2026, 11, 26), date(2026, 12, 25),
    date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26),
    date(2027, 5, 31), date(2027, 6, 18), date(2027, 7, 5), date(2027, 9, 6),
    date(2027, 11, 25), date(2027, 12, 24),
}


# Years before 2026 (27 Dec 2026: the PC found that scored_bar_day treated old
# holidays as trading days, e.g. Martin Luther King Day 2024-01-15 for CPB
# 785496; calls go back to the 2000s). Computed from the NYSE rules, plus the
# unscheduled closures.
_NYSE_SPECIAL_CLOSURES = {
    date(2001, 9, 11), date(2001, 9, 12), date(2001, 9, 13), date(2001, 9, 14),
    date(2004, 6, 11), date(2007, 1, 2), date(2012, 10, 29), date(2012, 10, 30),
    date(2018, 12, 5), date(2025, 1, 9),
}
_RULE_YEARS = range(1990, 2026)


def _easter(y: int) -> date:
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month = (h + l_ - 7 * m + 114) // 31
    return date(y, month, (h + l_ - 7 * m + 114) % 31 + 1)


def _nth_weekday(y: int, month: int, weekday: int, n: int) -> date:
    d = date(y, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(y: int, month: int, weekday: int) -> date:
    d = date(y, month + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d: date) -> date | None:
    """Saturday -> Friday, Sunday -> Monday."""
    return d - timedelta(days=1) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d


def nyse_holidays(y: int) -> set[date]:
    """NYSE full-day holidays of one year from the exchange's rules (used
    for the years before the hand-kept NYSE_HOLIDAYS list)."""
    out = set()
    ny = date(y, 1, 1)
    if ny.weekday() != 5:               # a Saturday New Year is not moved to Friday
        out.add(_observed(ny))
    if y >= 1998:
        out.add(_nth_weekday(y, 1, 0, 3))   # Martin Luther King Jr. Day
    out.add(_nth_weekday(y, 2, 0, 3))       # Washington's Birthday
    out.add(_easter(y) - timedelta(days=2))  # Good Friday
    out.add(_last_weekday(y, 5, 0))         # Memorial Day
    if y >= 2022:
        out.add(_observed(date(y, 6, 19)))  # Juneteenth
    out.add(_observed(date(y, 7, 4)))
    out.add(_nth_weekday(y, 9, 0, 1))       # Labor Day
    out.add(_nth_weekday(y, 11, 3, 4))      # Thanksgiving
    out.add(_observed(date(y, 12, 25)))
    return {d for d in out if d.year == y}


_PAST_HOLIDAYS = set().union(*(nyse_holidays(y) for y in _RULE_YEARS)) | _NYSE_SPECIAL_CLOSURES


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in NYSE_HOLIDAYS and d not in _PAST_HOLIDAYS


def expected_trading_days(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


# ---------------------------------------------------------------- pure checks
# Each takes plain rows so it can be unit-tested without a database.

def find_weekend_rows(rows) -> list:
    """rows: iterable of (ticker, bar_date). Returns the weekend ones."""
    return [(t, d) for t, d in rows if d.weekday() >= 5]


def find_full_repeats(rows) -> list:
    """rows: (ticker, bar_date, open, high, low, close, volume) sorted by
    ticker, bar_date. Returns (ticker, bar_date, prev_date) where all five
    values equal the ticker's previous bar."""
    out, prev = [], {}
    for t, d, o, h, l, c, v in rows:
        p = prev.get(t)
        if p is not None and v is not None and v > 0:
            po, ph, pl, pc, pv, pd = p
            if (o, h, l, c, v) == (po, ph, pl, pc, pv) and None not in (o, h, l):
                out.append((t, d, pd))
        prev[t] = (o, h, l, c, v, d)
    return out


def find_missing_days(have: set, start: date, end: date) -> list[date]:
    return [d for d in expected_trading_days(start, end) if d not in have]


def compare_second_source(ours: dict, theirs: dict, tol: float = SECOND_SOURCE_TOL) -> list:
    """ours/theirs: {date: close}. Returns (date, ours, theirs) that disagree
    by more than tol, for dates both sides have."""
    bad = []
    for d in sorted(set(ours) & set(theirs)):
        a, b = float(ours[d]), float(theirs[d])
        if b > 0 and abs(a - b) / b > tol:
            bad.append((d, a, b))
    return bad


# ---------------------------------------------------------------- DB + feed

def _tiingo_closes(ticker: str, start: date, end: date) -> dict | None:
    key = os.getenv("TIINGO_API_KEY", "").strip()
    if not key:
        return None
    try:
        import httpx
        r = httpx.get(
            f"https://api.tiingo.com/tiingo/daily/{ticker}/prices",
            params={"startDate": start.isoformat(), "endDate": end.isoformat(),
                    "columns": "date,close", "token": key},
            headers={"Content-Type": "application/json"}, timeout=20,
        )
        if r.status_code != 200:
            return None
        out = {}
        for row in r.json() or []:
            ds = (row.get("date") or "")[:10]
            if ds and row.get("close"):
                out[date.fromisoformat(ds)] = float(row["close"])
        return out
    except Exception:
        return None


def run_check(db, today: date | None = None, second_source=_tiingo_closes) -> dict:
    today = today or datetime.utcnow().date()
    since = today - timedelta(days=LOOKBACK_DAYS)
    res: dict = {"checked_at": datetime.utcnow().isoformat(timespec="seconds"),
                 "since": since.isoformat(), "checks": {}}

    n_weekend = db.execute(sql_text("""
        SELECT COUNT(*) FROM price_bars
         WHERE bar_date >= :s AND EXTRACT(ISODOW FROM bar_date) IN (6, 7)
    """), {"s": since}).scalar() or 0
    sample = db.execute(sql_text("""
        SELECT bar_date, COUNT(*) FROM price_bars
         WHERE bar_date >= :s AND EXTRACT(ISODOW FROM bar_date) IN (6, 7)
         GROUP BY 1 ORDER BY 1
    """), {"s": since}).fetchall()
    res["checks"]["weekend_rows"] = {
        "ok": n_weekend == 0, "count": int(n_weekend),
        "dates": {str(d): int(n) for d, n in sample}}

    rows = db.execute(sql_text("""
        SELECT ticker, bar_date, open, high, low, close, volume FROM price_bars
         WHERE ticker = ANY(:t) AND bar_date >= :s ORDER BY ticker, bar_date
    """), {"t": list(GUARD_TICKERS), "s": since - timedelta(days=7)}).fetchall()
    norm = [(r[0], r[1], *(float(x) if x is not None else None for x in r[2:6]),
             int(r[6]) if r[6] is not None else None) for r in rows]
    reps = [x for x in find_full_repeats(norm) if x[1] >= since]
    res["checks"]["full_repeats"] = {
        "ok": not reps, "count": len(reps),
        "rows": [f"{t} {d} = {pd}" for t, d, pd in reps[:20]]}

    spy = {r[1]: r[5] for r in norm if r[0] == SECOND_SOURCE_TICKER}
    # The nightly job stores day D at ~02:00 UTC on D+1; allow two days.
    missing = find_missing_days(set(spy), since, today - timedelta(days=2))
    res["checks"]["missing_days"] = {
        "ok": not missing, "count": len(missing), "dates": [str(d) for d in missing]}

    theirs = second_source(SECOND_SOURCE_TICKER, since, today) if second_source else None
    if theirs is None:
        res["checks"]["second_source"] = {"ok": True, "skipped": "no second source reachable"}
    else:
        bad = compare_second_source({d: c for d, c in spy.items() if c is not None}, theirs)
        res["checks"]["second_source"] = {
            "ok": not bad, "count": len(bad), "compared": len(set(spy) & set(theirs)),
            "rows": [f"{d} ours {a:.2f} vs {b:.2f}" for d, a, b in bad[:20]]}

    # ok (and the scorer brake) cover the price table only; the early-score
    # check below is reported beside it.
    res["ok"] = all(c.get("ok") for c in res["checks"].values())
    try:
        res["checks"]["scored_early"] = check_scored_early(db, datetime.utcnow())
    except Exception as e:  # never let this line break the price check
        res["checks"]["scored_early"] = {"ok": True, "skipped": f"not run: {e}"}
    try:
        res["checks"]["scored_early_30d"] = check_scored_early(db, datetime.utcnow(), hours=STILL_EARLY_HOURS)
    except Exception as e:  # never let this line break the price check
        try:
            db.rollback()
        except Exception:
            pass
        res["checks"]["scored_early_30d"] = {"ok": True, "skipped": f"not run: {e}"}
    try:
        res["checks"]["spikes"] = check_spikes(db, since)
    except Exception as e:  # never let this line break the price check
        try:
            db.rollback()
        except Exception:
            pass
        res["checks"]["spikes"] = {"ok": True, "skipped": f"not run: {e}"}
    try:
        from services.price_bars_holes import check_holes
        res["checks"]["holes"] = check_holes(db)
    except Exception as e:  # never let this line break the price check
        try:
            db.rollback()
        except Exception:
            pass
        res["checks"]["holes"] = {"ok": True, "skipped": f"not run: {type(e).__name__}"}
    return res


def find_spikes(rows) -> list:
    """rows: (ticker, prev_close, bar_date, close, next_close, source) for
    consecutive bars of one ticker. A spike is one bar out of line
    (>SPIKE_UP x or <SPIKE_DOWN x the bar before) with the next bar back
    within SPIKE_BACK of the bar before."""
    out = []
    for tk, pc, d, c, nc, src in rows:
        if not pc or pc <= 0 or c is None or nc is None:
            continue
        r = c / pc
        if (r > SPIKE_UP or r < SPIKE_DOWN) and abs(nc / pc - 1) <= SPIKE_BACK:
            out.append((tk, d, pc, c, nc, src))
    return out


def check_spikes(db, since: date) -> dict:
    """One-day spikes and 'live' rows filed since ``since`` (all tickers)."""
    rows = db.execute(sql_text("""
        SELECT ticker, prev_close, bar_date, close, next_close, source FROM (
            SELECT ticker, bar_date, source, close::float AS close,
                   LAG(close::float) OVER w AS prev_close, LEAD(close::float) OVER w AS next_close
              FROM price_bars WHERE bar_date >= :s
            WINDOW w AS (PARTITION BY ticker ORDER BY bar_date)) x
         WHERE bar_date >= :s2 AND prev_close > 0 AND next_close IS NOT NULL
           AND (close > :up * prev_close OR close < :down * prev_close)
    """), {"s": since - timedelta(days=7), "s2": since, "up": SPIKE_UP, "down": SPIKE_DOWN}).fetchall()
    spikes = find_spikes([(r[0], r[1], r[2], r[3], r[4], r[5]) for r in rows])
    live = db.execute(sql_text(
        "SELECT COUNT(*) FROM price_bars WHERE bar_date >= :s AND source = 'live'"), {"s": since}).scalar() or 0
    return {"ok": not spikes and not live, "count": len(spikes), "live_rows": int(live),
            "rows": ([f"{int(live)} live rows"] if live else [])
            + [f"{tk} {d} {pc:g}>{c:g}>{nc:g} ({src})" for tk, d, pc, c, nc, src in spikes[:20]]}


def scored_bar_day(eval_day: date) -> date:
    """The trading day whose close the scorer uses for this evaluation date:
    the day itself, else the nearest trading day, the earlier one on a tie
    (jobs.historical_evaluator._closest_price walks the bars oldest first and
    keeps the first strict minimum). Saturday -> Friday, Sunday -> Monday,
    Fri 25 Dec 2026 -> Thu 24 Dec, Sat 26 Dec 2026 -> Thu 24 Dec (a tie with
    Mon 28 Dec)."""
    for k in range(0, 11):
        for d in (eval_day - timedelta(days=k), eval_day + timedelta(days=k)):
            if is_trading_day(d):
                return d
    return eval_day


def scored_ready_at(eval_day: date) -> datetime:
    """When the close the scorer uses for this evaluation date is in
    price_bars (the nightly job stores day D by EXIT_READY_UTC_HOUR on D+1)."""
    from jobs.historical_evaluator import EXIT_READY_UTC_HOUR
    d = scored_bar_day(eval_day)
    return datetime.combine(d + timedelta(days=1), datetime.min.time()) + timedelta(hours=EXIT_READY_UTC_HOUR)


def find_scored_early(rows) -> list:
    """Rows (id, ticker, evaluation_date, evaluated_at) scored before the
    close the scorer uses was in price_bars.

    27 Dec 2026: this used jobs.historical_evaluator.exit_ready_at, the
    evaluator's own wait, which rolls a weekend or holiday exit FORWARD to
    the next trading day. The scorer then takes the nearest close, often the
    earlier one, which already existed. So 18 calls with a 25/26 Dec exit,
    scored after the 24 Dec close was stored, were flagged as early; a PC
    files-only check found all 18 fine. The check now asks the same question
    as the scorer: was the close it uses stored yet?"""
    out = []
    for pid, tk, ed, ev in rows:
        if ed is None or ev is None:
            continue
        ed = ed.date() if isinstance(ed, datetime) else ed
        if ev < scored_ready_at(ed):
            out.append((pid, tk, ed, ev))
    return out


# The 48 h line goes back to 0 two nights after an early score even when the
# row was never scored again (27 Dec 2026: 18 calls scored early on 26 Dec
# 00:21Z showed on the 27 Dec line and would have read 0 on 28 Dec while
# still wrong). This second line counts every call scored early in the last
# 30 days that still holds that score; it clears only when the rows are
# scored again after their close.
STILL_EARLY_HOURS = 30 * 24
# A score taken 15+ days after the exit day can't be before its close
# (exit_ready_at is at most 11 days after the exit day); the query skips those.
_EARLY_PREFILTER_DAYS = 15


def check_scored_early(db, now: datetime, hours: int = 48) -> dict:
    """Calls scored in the last ``hours`` before their exit-day close was in
    the table (26 Dec 2026: the scorer took another day's close)."""
    rows = db.execute(sql_text("""
        SELECT id, ticker, evaluation_date, evaluated_at FROM predictions
         WHERE outcome IN ('hit', 'near', 'miss', 'correct', 'incorrect')
           AND evaluated_at >= :s AND evaluation_date IS NOT NULL
           AND evaluated_at < evaluation_date + make_interval(days => :pre)
           AND COALESCE(prediction_category, 'ticker_call') IN ('ticker_call', 'sector_call')
    """), {"s": now - timedelta(hours=hours), "pre": _EARLY_PREFILTER_DAYS}).fetchall()
    early = find_scored_early(rows)
    return {"ok": not early, "count": len(early), "checked": len(rows),
            "rows": [f"{pid} {tk} {ed} scored {str(ev)[:16]}" for pid, tk, ed, ev in early[:20]]}


def save_result(db, res: dict) -> None:
    db.execute(sql_text("""
        INSERT INTO config (key, value) VALUES (:k, :v)
        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
    """), {"k": CONFIG_KEY, "v": json.dumps(res, default=str)})
    db.commit()


def last_result(db) -> dict | None:
    try:
        row = db.execute(sql_text("SELECT value FROM config WHERE key = :k"),
                         {"k": CONFIG_KEY}).first()
        return json.loads(row[0]) if row and row[0] else None
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        return None


def brake_on(db) -> bool:
    """True when PRICE_BARS_CHECK_BRAKE=on and the last check failed."""
    if os.getenv("PRICE_BARS_CHECK_BRAKE", "off").lower() not in ("on", "true", "1", "yes"):
        return False
    last = last_result(db)
    return bool(last) and not last.get("ok", True)


def health_lines(db) -> list[tuple[str, bool, str]]:
    """(name, ok, detail) for the daily health email."""
    last = last_result(db)
    if not last:
        if os.getenv("PRICE_BARS_CHECK_ENABLED", "off").lower() in ("on", "true", "1", "yes"):
            return [("טבלת המחירים: בדיקה יומית", False, "הבדיקה לא רצה עדיין")]
        return []
    out = []
    names = {"weekend_rows": "מחירים בסופי שבוע", "full_repeats": "יום שחוזר על היום הקודם",
             "missing_days": "ימי מסחר חסרים (SPY)", "second_source": "SPY מול מקור שני",
             # "before the wait time", not "wrong": a call whose exit day is a
             # holiday or weekend may have used a close that already existed
             # (27 Dec 2026: 18 such calls were first told as wrong).
             "scored_early": "נוקדו לפני זמן ההמתנה, 48 שעות (לא בהכרח שגוי)",
             "scored_early_30d": "נוקדו לפני זמן ההמתנה ועוד לא נוקדו מחדש, 30 יום (לא בהכרח שגוי)",
             "spikes": "קפיצות של יום אחד ושורות live"}
    for k, c in last.get("checks", {}).items():
        if c.get("skipped"):
            detail = c["skipped"]
        else:
            items = c.get("rows") or c.get("dates") or []
            if isinstance(items, dict):
                items = list(items)
            detail = f"{c.get('count', 0)}" + (": " + ", ".join(items[:5]) if items else "")
        out.append((f"טבלת המחירים: {names.get(k, k)}", bool(c.get("ok")), detail))
    return out


if __name__ == "__main__":
    from database import BgSessionLocal
    _db = BgSessionLocal()
    try:
        print(json.dumps(run_check(_db), indent=1, default=str))
    finally:
        _db.close()
