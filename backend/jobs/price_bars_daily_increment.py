"""
price_bars_daily_increment.py — keep price_bars current for free.

FMP was the original source here (one call per ticker), but the FMP plan
was cancelled in late 2026 and every call now returns 429 "Limit Reach".

Source now: Massive (formerly Polygon) "grouped daily" endpoint on the
free Basic plan. ONE request returns the end-of-day bar for every US
stock/ETF (~12k tickers) for one trading day, so a month of prices costs
~21 requests. Free-plan limits: 5 requests/minute and ~2 years of
history; a day's bars are published ~8:15 PM ET (01:15 UTC next day),
so the worker runs this at 02:00 UTC.

Logic:
  - Start from the day after the newest bar this job already wrote
    (source='massive_grouped'); on the very first run start from
    PRICE_BARS_BACKFILL_START (config, default 2026-06-01, which is
    where price_bars coverage collapsed). Never earlier than ~2 years.
  - Walk weekdays up to today, one request per day, sleeping 13s
    between calls to stay under 5/min.
  - Weekday holidays return 0 results and are skipped.
  - A 403 for a recent day means "not published yet" — stop and pick
    it up next run.
  - At most PRICE_BARS_INCREMENTAL_MAX_CALLS days per run (default 60,
    ~13 min), so a long backfill spreads over a few nights.
  - Bars are inserted with ON CONFLICT DO NOTHING, so bars already
    fetched by the evaluator are kept.

Feature flag: ENABLE_PRICE_BARS_INCREMENTAL in the config table.
"""
import os
import time
from datetime import date as _date, datetime, timedelta

import httpx
from sqlalchemy import text as sql_text

from database import BgSessionLocal
from feature_flags import _read_bool, _read_int

MASSIVE_KEY = os.getenv("MASSIVE_API_KEY", "").strip()
GROUPED_URL = "https://api.massive.com/v2/aggs/grouped/locale/us/market/stocks/{day}"
SOURCE = "massive_grouped"
TAG = "[price_bars_increment]"

DEFAULT_MAX_CALLS = 60
DEFAULT_BACKFILL_START = _date(2026, 6, 1)
INTER_CALL_DELAY_SEC = 13.0  # free plan: 5 requests/minute
HISTORY_LIMIT_DAYS = 2 * 365 - 5  # free plan serves ~2 years back
CHUNK = 500


def _read_date(db, key: str, default: _date) -> _date:
    try:
        row = db.execute(
            sql_text("SELECT value FROM config WHERE key = :k"), {"k": key}
        ).first()
        if row and row[0]:
            return datetime.strptime(str(row[0]).strip()[:10], "%Y-%m-%d").date()
    except Exception:
        pass
    return default


def _last_fetched_day(db):
    """Newest bar_date this job wrote, looking back at most ~2 years."""
    row = db.execute(sql_text("""
        SELECT MAX(bar_date) FROM price_bars
         WHERE source = :s AND bar_date >= CURRENT_DATE - 800
    """), {"s": SOURCE}).first()
    return row[0] if row and row[0] else None


def days_to_fetch(last_done, backfill_start: _date, today: _date, max_days: int) -> list:
    """Weekdays after `last_done` (or from `backfill_start`) through today."""
    earliest = today - timedelta(days=HISTORY_LIMIT_DAYS)
    start = (last_done + timedelta(days=1)) if last_done else backfill_start
    start = max(start, earliest)
    out = []
    d = start
    while d <= today and len(out) < max_days:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def parse_grouped(payload: dict) -> list:
    """Massive grouped-daily JSON -> list of bar dicts (ticker, date, ohlcv)."""
    out = []
    for r in (payload or {}).get("results") or []:
        t = (r.get("T") or "").strip().upper()
        c = r.get("c")
        ts = r.get("t")
        if not t or len(t) > 20 or c is None or ts is None:
            continue
        try:
            close = float(c)
        except (TypeError, ValueError):
            continue
        if close <= 0:
            continue
        out.append({
            "ticker": t,
            "date": datetime.utcfromtimestamp(ts / 1000).strftime("%Y-%m-%d"),
            "open": r.get("o"), "high": r.get("h"), "low": r.get("l"),
            "close": close,
            "volume": int(r["v"]) if r.get("v") is not None else None,
        })
    return out


def _fetch_day(day: _date):
    """Returns (status, bars). status: 'ok' | 'not_ready' | 'rate_limited' | 'error'."""
    try:
        r = httpx.get(
            GROUPED_URL.format(day=day.isoformat()),
            # split-adjusted, like the FMP-built history
            params={"adjusted": "true", "apiKey": MASSIVE_KEY},
            timeout=60,
        )
    except Exception as e:
        print(f"{TAG} {day} exception: {e}", flush=True)
        return "error", []
    if r.status_code == 200:
        return "ok", parse_grouped(r.json())
    if r.status_code == 403:
        return "not_ready", []
    if r.status_code == 429:
        return "rate_limited", []
    print(f"{TAG} {day} HTTP {r.status_code}", flush=True)
    return "error", []


def _insert_bars(db, bars: list) -> int:
    for i in range(0, len(bars), CHUNK):
        chunk = bars[i:i + CHUNK]
        values, params = [], {}
        for j, b in enumerate(chunk):
            values.append(
                f"(:t{j}, CAST(:d{j} AS date), :o{j}, :h{j}, :l{j}, "
                f"CAST(:c{j} AS numeric), :v{j}, :s)"
            )
            params.update({
                f"t{j}": b["ticker"], f"d{j}": b["date"], f"o{j}": b["open"],
                f"h{j}": b["high"], f"l{j}": b["low"], f"c{j}": b["close"],
                f"v{j}": b["volume"],
            })
        params["s"] = SOURCE
        db.execute(sql_text(
            "INSERT INTO price_bars (ticker, bar_date, open, high, low, close, volume, source) "
            "VALUES " + ",".join(values) + " ON CONFLICT (ticker, bar_date) DO NOTHING"
        ), params)
    return len(bars)


def run_daily_increment():
    """Entry point called by worker.py via the _standalone wrapper."""
    db = BgSessionLocal()
    try:
        if not _read_bool(db, "ENABLE_PRICE_BARS_INCREMENTAL", default=False):
            print(f"{TAG} disabled (ENABLE_PRICE_BARS_INCREMENTAL=false)", flush=True)
            return
        if not MASSIVE_KEY:
            print(f"{TAG} skipped — MASSIVE_API_KEY not set", flush=True)
            return

        max_calls = _read_int(db, "PRICE_BARS_INCREMENTAL_MAX_CALLS", DEFAULT_MAX_CALLS)
        backfill_start = _read_date(db, "PRICE_BARS_BACKFILL_START", DEFAULT_BACKFILL_START)
        days = days_to_fetch(_last_fetched_day(db), backfill_start,
                             datetime.utcnow().date(), max_calls)
        if not days:
            print(f"{TAG} up to date — nothing to do", flush=True)
            return

        print(f"{TAG} starting — {len(days)} days {days[0]}..{days[-1]}", flush=True)
        t0 = time.time()
        fetched = bars_total = 0
        for i, day in enumerate(days):
            if i:
                time.sleep(INTER_CALL_DELAY_SEC)
            status, bars = _fetch_day(day)
            if status == "rate_limited":
                time.sleep(65)
                status, bars = _fetch_day(day)
            if status == "not_ready":
                print(f"{TAG} {day} not published yet — stopping", flush=True)
                break
            if status != "ok":
                print(f"{TAG} {day} failed — stopping, will retry next run", flush=True)
                break
            fetched += 1
            if not bars:
                continue  # market holiday
            try:
                bars_total += _insert_bars(db, bars)
                db.commit()
            except Exception as e:
                db.rollback()
                print(f"{TAG} {day} insert failed: {e}", flush=True)
                break
        print(
            f"{TAG} done — days={fetched}/{len(days)} bars={bars_total:,} "
            f"elapsed={time.time() - t0:.0f}s",
            flush=True,
        )
    finally:
        try:
            db.close()
        except Exception:
            pass


if __name__ == "__main__":
    run_daily_increment()
