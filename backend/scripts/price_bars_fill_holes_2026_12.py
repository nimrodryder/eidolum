"""Put back real bars on trading days that were moved aside with nothing left.

    files-only  python3 scripts/price_bars_fill_holes_2026_12.py files-only --holes-calls HC.csv --yahoo-dir YDIR [--skip BTC,AMSYF] [--fetch]
    plan        python3 scripts/price_bars_fill_holes_2026_12.py plan OUT --holes-calls HC.csv --yahoo-dir YDIR [--skip ...]
    apply       python3 scripts/price_bars_fill_holes_2026_12.py apply OUT --holes-calls HC.csv --yahoo-dir YDIR \
                    --confirm PLAN_SHA --approved-by MSG_ID --max-bars N [--skip ...]
    undo        python3 scripts/price_bars_fill_holes_2026_12.py undo BACKUP.json --approved-by MSG_ID [--apply]

Why (v5r1 part 2, 12-27): 1,608 trading-day bars sit in price_bars_excluded
with no row left in price_bars. Where a shown call's entry or exit day is one
of them, the price lookup takes the neighbouring day instead (SITM 149729:
the page exits on 11-19, +51%, while the verdict and Yahoo use 11-20, +35%).

Plan, per (ticker, hole day) from holes_calls.csv (read-only session):
  * still a hole: no price_bars row on the day, a price_bars_excluded row exists;
  * Yahoo has a close on that exact day (chart from YDIR, at the day's own
    share scale: later Yahoo splits are multiplied back in);
  * at least 2 stored bars on each side within 10 trading days, each within
    3% of Yahoo on its own day (the stored series is on Yahoo's scale there).
  New close = Yahoo's close on the day x the median stored/Yahoo ratio of
  those neighbours. Anything else is HELD with its reason, never written.
  The plan sha covers plan.csv (written in OUT, PC only: it holds prices).

Apply re-plans inside one transaction and stops unless the sha matches, then
inserts the planned rows (source yahoo_fill_1227), and before commit:
  * every planned key is no longer a hole;
  * v2: shown return of EVERY visible scored call on the filled tickers (not
    only the calls next to a filled day) before and after vs Yahoo: STOP and
    roll back if any call that agreed with Yahoo before does not agree after
    (a dash after counts as not agreeing);
  * bumps price_data_epoch (return_display drops its jump cache).
Backup = the inserted keys (and the touched calls' before/after), so undo can
move exactly those rows to price_bars_excluded (nothing is deleted outright).
"""
import argparse
import csv
import hashlib
import json
import os
import statistics
import sys
import time
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

SOURCE = "yahoo_fill_1227"
NEIGH_MAX = 10          # trading days each side
NEIGH_NEED = 2          # stored bars needed on each side
NEIGH_TOL = 0.03        # each neighbour within 3% of Yahoo
SCORED = ("hit", "near", "miss", "correct", "incorrect")


def as_d(x):
    return x if isinstance(x, date) and not isinstance(x, datetime) else date.fromisoformat(str(x)[:10])


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def read_holes_calls(path, skip):
    keys, calls = set(), {}
    with open(path, newline="") as f:
        r = csv.DictReader(f)
        need = {"id", "ticker", "side", "call_day", "hole_day"}
        if not need <= set(r.fieldnames or []):
            sys.exit(f"STOP: {path} lacks columns {sorted(need - set(r.fieldnames or []))}")
        for row in r:
            tk = row["ticker"].strip()
            if tk.upper() in skip:
                continue
            k = (tk, as_d(row["hole_day"]))
            keys.add(k)
            calls.setdefault(k, set()).add(int(row["id"]))
    return sorted(keys), calls


def parse_chart(js):
    res = ((js or {}).get("chart") or {}).get("result")
    if not res:
        return None
    r = res[0]
    ts = r.get("timestamp") or []
    closes = (((r.get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
    bars = {}
    for t, c in zip(ts, closes):
        if c:
            bars[datetime.fromtimestamp(t, tz=timezone.utc).date()] = float(c)
    splits = []
    for s in ((r.get("events") or {}).get("splits") or {}).values():
        if s.get("denominator") and s.get("numerator"):
            splits.append((datetime.fromtimestamp(s["date"], tz=timezone.utc).date(),
                           float(s["numerator"]) / float(s["denominator"])))
    return (bars, sorted(splits)) if bars else None


def load_yahoo(ydir, tk):
    p = os.path.join(ydir, f"{tk.replace('/', '_')}.json")
    if not os.path.exists(p):
        return None
    with open(p) as f:
        return parse_chart(json.load(f))


def fetch_yahoo(ydir, tk):
    """Fetch one chart into YDIR (files + Yahoo; no database). Returns a status word."""
    import urllib.error
    import urllib.parse
    import urllib.request
    p = os.path.join(ydir, f"{tk.replace('/', '_')}.json")
    if os.path.exists(p):
        return "cache"
    sym = tk.replace(".", "-") if "." in tk and len(tk.rsplit(".", 1)[1]) == 1 else tk
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}"
           f"?period1=631152000&period2={int(time.time()) + 86400}&interval=1d&events=split"
           f"&includeAdjustedClose=false")
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 price-check",
                                                       "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                js = json.loads(resp.read().decode())
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                js = {"chart": {"result": None, "error": {"code": "404"}}}
                break
            if e.code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
            return f"http {e.code}"
        except (urllib.error.URLError, TimeoutError):
            if attempt < 3:
                time.sleep(3 * (attempt + 1))
                continue
            return "network error"
    time.sleep(0.35)
    os.makedirs(ydir, exist_ok=True)
    with open(p, "w") as f:
        json.dump(js, f)
    return "fetched" if parse_chart(js) else "fetched (no data)"


def traded(ys, d):
    """Yahoo close on day d at that day's own share scale, or None."""
    c = ys[0].get(d)
    if c is None:
        return None
    for sd, x in ys[1]:
        if sd > d:
            c *= x
    return c


def yahoo_return(ys, direction, d0, d1):
    def near(d):
        for k in range(0, 11):
            for dd in (d - timedelta(days=k), d + timedelta(days=k)):
                if dd in ys[0]:
                    return dd, traded(ys, dd)
        return None
    a0, a1 = near(d0), near(d1)
    if not (a0 and a1 and a0[1] and a1[1]):
        return None
    k = 1.0
    for sd, x in ys[1]:
        if d0 < sd <= a1[0]:
            k *= x
    raw = (a1[1] * k - a0[1]) / a0[1] * 100.0
    return round(max(-100.0, -raw if (direction or "").lower() == "bearish" else raw), 2)


def agree(v, y):
    if y is None:
        return None
    if v is None:
        return False
    return abs(v - y) <= max(3.0, 0.1 * abs(y))


def plan_key(tk, day, stored, excluded_exists, ys):
    """('fill', close, note) or ('hold', None, reason). stored = {date: close} near the day."""
    if day in stored:
        return "hold", None, "not a hole any more (price_bars has the day)"
    if not excluded_exists:
        return "hold", None, "no excluded row on the day"
    if not ys:
        return "hold", None, "no Yahoo chart"
    y = traded(ys, day)
    if not y:
        return "hold", None, "Yahoo has no close on the day"
    before = sorted((d for d in stored if d < day), reverse=True)[:NEIGH_MAX]
    after = sorted(d for d in stored if d > day)[:NEIGH_MAX]
    ok_b, ok_a, bad = [], [], []
    for side, lst in ((ok_b, before), (ok_a, after)):
        for d in lst:
            yd = traded(ys, d)
            if not yd:
                continue
            r = stored[d] / yd
            (side if abs(r - 1) <= NEIGH_TOL else bad).append(r)
            if len(side) >= NEIGH_NEED + 1:
                break
    if len(ok_b) < NEIGH_NEED or len(ok_a) < NEIGH_NEED:
        return "hold", None, (f"neighbours on Yahoo's scale: before {len(ok_b)}, after {len(ok_a)} "
                              f"(need {NEIGH_NEED} each); off-scale {len(bad)}")
    m = statistics.median(ok_b + ok_a)
    return "fill", round(y * m, 4), f"Yahoo {y:.4f} x median ratio {m:.4f} ({len(ok_b)}+{len(ok_a)} neighbours)"


def session(read_only):
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("no DATABASE_PUBLIC_URL / DATABASE_URL in the environment")
    if ".railway.internal" in url:
        sys.exit("this is Railway's internal address; run with the public one (service Postgres)")
    os.environ["DATABASE_URL"] = url
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    opts = "-c statement_timeout=60000" + (" -c default_transaction_read_only=on" if read_only else "")
    try:
        db = Session(create_engine(url, connect_args={"options": opts}))
        ro = db.execute(text("SHOW transaction_read_only")).scalar()
    except Exception as e:  # never print the message: it can hold the host
        sys.exit(f"STOP: could not open the session ({type(e).__name__}; message not printed)")
    if read_only and ro != "on":
        sys.exit("STOP: session is not read only")
    return db


def build_plan(db, keys, ydir):
    from sqlalchemy import text
    plan = []
    for tk, day in keys:
        lo, hi = day - timedelta(days=30), day + timedelta(days=30)
        stored = {as_d(d): float(c) for d, c in db.execute(text(
            "SELECT bar_date, close FROM price_bars WHERE ticker = :t AND bar_date BETWEEN :a AND :b AND close > 0"),
            {"t": tk, "a": lo, "b": hi}).fetchall()}
        exc = db.execute(text("SELECT 1 FROM price_bars_excluded WHERE ticker = :t AND bar_date = :d LIMIT 1"),
                         {"t": tk, "d": day}).fetchone() is not None
        kind, close, note = plan_key(tk, day, stored, exc, load_yahoo(ydir, tk))
        plan.append({"ticker": tk, "bar_date": day.isoformat(), "action": kind,
                     "close": "" if close is None else f"{close:.4f}", "note": note})
    return plan


def write_plan(out, plan):
    os.makedirs(out, exist_ok=True)
    p = os.path.join(out, "plan.csv")
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["ticker", "bar_date", "action", "close", "note"], lineterminator="\n")
        w.writeheader()
        w.writerows(plan)
    return sha256(p)


def ticker_calls(db, tickers):
    """Every visible scored call on the given tickers (v2: the gate covers all
    of them, not only the calls next to a filled day)."""
    from sqlalchemy import text
    from services.prediction_visibility import visible_where_sql
    tks = sorted(set(tickers) | {t.upper() for t in tickers} | {t.lower() for t in tickers})
    rows = db.execute(text(f"""
        SELECT p.id, p.ticker, p.direction, p.entry_price, p.prediction_date, p.evaluation_date,
               p.window_days, p.outcome
          FROM predictions p
         WHERE p.ticker = ANY(:t) AND p.outcome = ANY(:o) AND {visible_where_sql('p', True)}"""),
        {"t": tks, "o": list(SCORED)}).fetchall()
    return [tuple(r) for r in rows]


def shown(db, items):
    from services import return_display as rd
    rd._JUMP_CACHE.clear()
    return rd.verified_true_returns_batch(db, items) if items else {}


def summary(plan, sha):
    fill = [p for p in plan if p["action"] == "fill"]
    L = [f"plan sha {sha}: {len(plan)} hole days, fill {len(fill)}, held {len(plan) - len(fill)}"]
    L += [f"  {p['ticker']} {p['bar_date']} {p['action']}: {p['note']}" for p in plan]
    return L


def cmd_files_only(a, keys, calls):
    if a.fetch:
        for tk in sorted({k[0] for k in keys}):
            print(f"  Yahoo {tk}: {fetch_yahoo(a.yahoo_dir, tk)}", flush=True)
    have = sum(1 for tk in {k[0] for k in keys} if load_yahoo(a.yahoo_dir, tk))
    print(f"files-only: {len(keys)} hole days on {len({k[0] for k in keys})} tickers, "
          f"{len({i for v in calls.values() for i in v})} calls; Yahoo charts with data {have}")
    for tk, d in keys:
        print(f"  {tk} {d} calls {sorted(calls[(tk, d)])}")
    return 0


def cmd_plan(a, keys, calls):
    db = session(read_only=True)
    plan = build_plan(db, keys, a.yahoo_dir)
    db.rollback()
    sha = write_plan(a.out, plan)
    print("\n".join(summary(plan, sha) + ["(plan only, nothing written)"]))
    return 0


def cmd_apply(a, keys, calls):
    if not a.approved_by.startswith("cmsg_"):
        sys.exit("STOP: --approved-by must be the id of his typed message (cmsg_...)")
    from sqlalchemy import text
    from services.price_bars_holes import find_holes
    from services.price_data_epoch import bump
    db = session(read_only=False)
    plan = build_plan(db, keys, a.yahoo_dir)
    sha = write_plan(a.out, plan)
    print("\n".join(summary(plan, sha)), flush=True)
    if sha != a.confirm:
        db.rollback()
        sys.exit(f"STOP: re-made plan sha {sha} differs from --confirm {a.confirm}; nothing written")
    fill = [p for p in plan if p["action"] == "fill"]
    if not fill:
        db.rollback()
        sys.exit("STOP: nothing to fill")
    if len(fill) > a.max_bars:
        db.rollback()
        sys.exit(f"STOP: {len(fill)} bars planned, above --max-bars {a.max_bars}; nothing written")
    ids = {i for p in fill for i in calls[(p["ticker"], as_d(p["bar_date"]))]}
    items = [(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7]) for r in ticker_calls(db, {p["ticker"] for p in fill})]
    before = shown(db, items)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    print(f"apply {stamp} plan {sha} approved-by {a.approved_by}", flush=True)
    for p in fill:
        db.execute(text("INSERT INTO price_bars (ticker, bar_date, close, source) VALUES (:t, :d, :c, :s)"),
                   {"t": p["ticker"], "d": as_d(p["bar_date"]), "c": float(p["close"]), "s": SOURCE})
    left = find_holes(db, [(p["ticker"], as_d(p["bar_date"])) for p in fill])
    after = shown(db, items)
    worse, rows, ycache = [], [], {}
    for it in items:
        tk = it[1]
        if tk not in ycache:
            ycache[tk] = load_yahoo(a.yahoo_dir, tk) or load_yahoo(a.yahoo_dir, tk.upper())
        ys = ycache[tk]
        d0 = as_d(it[4])
        d1 = as_d(it[5]) if it[5] else d0 + timedelta(days=it[6] or 90)
        y = yahoo_return(ys, it[2], d0, d1) if ys else None
        b, n = before.get(it[0]), after.get(it[0])
        rows.append({"id": it[0], "ticker": tk, "before": b, "after": n, "yahoo": y,
                     "next_to_fill": it[0] in ids, "agree_before": agree(b, y), "agree_after": agree(n, y)})
        if agree(b, y) is True and agree(n, y) is not True:
            worse.append(it[0])
    moved = [r for r in rows if (r["before"] is None) != (r["after"] is None)
             or (r["before"] is not None and abs(r["before"] - r["after"]) > 0.005)]
    print(f"gate over every visible scored call on {sorted({p['ticker'] for p in fill})}: {len(rows)} calls "
          f"(next to a filled day {sum(1 for r in rows if r['next_to_fill'])}); agree with Yahoo before "
          f"{sum(1 for r in rows if r['agree_before'] is True)}, after {sum(1 for r in rows if r['agree_after'] is True)}; "
          f"Yahoo undecided {sum(1 for r in rows if r['yahoo'] is None)}; shown return changed {len(moved)}; "
          f"agreed before and not after {len(worse)}")
    for r in rows:
        if r["next_to_fill"] or r in moved:
            print(f"  call {r['id']} {r['ticker']}: shown {r['before']} -> {r['after']} | Yahoo {r['yahoo']}"
                  f"{'' if r['next_to_fill'] else ' (not next to a filled day)'}")
    if sum(len(v) for v in left.values()):
        db.rollback()
        sys.exit(f"STOP: holes left after the insert: {left}; rolled back")
    if worse:
        db.rollback()
        sys.exit(f"STOP: calls that agreed with Yahoo and no longer do: {worse}; rolled back")
    backup = os.path.join(a.out, f"backup_{stamp}.json")
    with open(backup, "w") as f:
        json.dump({"plan_sha": sha, "approved_by": a.approved_by, "source": SOURCE,
                   "keys": [[p["ticker"], p["bar_date"]] for p in fill], "calls": rows}, f, default=str)
    bump(db, f"price_bars_fill_holes_2026_12 apply {sha[:12]}")
    db.commit()
    print(f"COMMITTED {len(fill)} bars; backup {backup} sha256 {sha256(backup)}")
    print(f"undo: python3 scripts/price_bars_fill_holes_2026_12.py undo {backup} --approved-by <his id> --apply")
    return 0


def cmd_undo(a):
    from sqlalchemy import text
    from services.price_bars_holes import refuse_holes
    from services.price_data_epoch import bump
    with open(a.backup) as f:
        data = json.load(f)
    keys = [(k[0], as_d(k[1])) for k in data["keys"]]
    if not keys:
        sys.exit("STOP: backup holds no keys")
    db = session(read_only=not a.apply)
    n = 0
    for tk, d in keys:
        row = db.execute(text("SELECT source FROM price_bars WHERE ticker = :t AND bar_date = :d"),
                         {"t": tk, "d": d}).fetchone()
        if row and row[0] == SOURCE:
            n += 1
    print(f"undo: {n} of {len(keys)} filled bars still in price_bars with source {SOURCE}")
    if not a.apply:
        db.rollback()
        print("dry run; add --apply to move them to price_bars_excluded")
        return 0
    if not a.approved_by.startswith("cmsg_"):
        sys.exit("STOP: --approved-by must be the id of his typed message (cmsg_...)")
    for tk, d in keys:
        db.execute(text(
            "INSERT INTO price_bars_excluded (ticker, bar_date, open, high, low, close, volume, adj_close, source, reason) "
            "SELECT ticker, bar_date, open, high, low, close, volume, adj_close, source, :r "
            "FROM price_bars WHERE ticker = :t AND bar_date = :d AND source = :s"),
            {"t": tk, "d": d, "s": SOURCE, "r": f"undo yahoo_fill_1227 ({a.approved_by})"})
        db.execute(text("DELETE FROM price_bars WHERE ticker = :t AND bar_date = :d AND source = :s"),
                   {"t": tk, "d": d, "s": SOURCE})
    # undo puts the holes back on purpose: the calls it re-opens are the ones the fill touched
    refuse_holes(db, keys, allowed_ids=[int(c["id"]) for c in data.get("calls", [])])
    bump(db, "price_bars_fill_holes_2026_12 undo")
    db.commit()
    print(f"undone: {n} bars moved to price_bars_excluded")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("files-only", "plan", "apply"):
        p = sub.add_parser(name)
        if name != "files-only":
            p.add_argument("out")
        p.add_argument("--holes-calls", required=True)
        p.add_argument("--yahoo-dir", required=True)
        p.add_argument("--skip", default="BTC,AMSYF", help="tickers left out on purpose (coin fix, hand check)")
        if name == "files-only":
            p.add_argument("--fetch", action="store_true", help="fetch missing Yahoo charts (no database)")
        if name == "apply":
            p.add_argument("--confirm", required=True)
            p.add_argument("--approved-by", required=True)
            p.add_argument("--max-bars", type=int, required=True)
    u = sub.add_parser("undo")
    u.add_argument("backup")
    u.add_argument("--approved-by", default="")
    u.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "undo":
        return cmd_undo(a)
    skip = {s.strip().upper() for s in a.skip.split(",") if s.strip()}
    keys, calls = read_holes_calls(a.holes_calls, skip)
    print(f"inputs: {len(keys)} hole days (skipped tickers: {sorted(skip)})", flush=True)
    return {"files-only": cmd_files_only, "plan": cmd_plan, "apply": cmd_apply}[a.cmd](a, keys, calls)


if __name__ == "__main__":
    t = time.time()
    try:
        rc = main()
    except SystemExit:
        raise
    except Exception as e:  # a driver message can hold the host: type and place only
        import traceback
        tb = traceback.extract_tb(e.__traceback__)
        where = next((f"{os.path.basename(f.filename)}:{f.lineno}" for f in reversed(tb)
                      if f.filename.endswith("price_bars_fill_holes_2026_12.py")), "?")
        sys.exit(f"STOP: {type(e).__name__} at {where} (message not printed)")
    sys.exit(rc)
