"""Fix 13-week rows (prediction_alpha_13w) whose window holds a split.

price_bars holds some tickers unadjusted around a split, and the 13-week
stock return then shows the split as the move (2:1 reads as -50%). The worker
job applies the split rule to new rows from this branch on
(services/alpha13w_splits): a listed split, or an unlisted rise of 5x or more,
is taken out; other jumps are real moves. This script brings the EXISTING
rows in line.

    plan   (read only)  python3 scripts/alpha13w_split_fix_2026_12.py plan OUT [--check-connection]
    yahoo  (no DB)      python3 scripts/alpha13w_split_fix_2026_12.py yahoo OUT
    apply               python3 scripts/alpha13w_split_fix_2026_12.py apply OUT --plan-sha SHA \
                            --approved-by MSG_ID --max-rows N [--apply]
    undo                python3 scripts/alpha13w_split_fix_2026_12.py undo BACKUP.json.gz \
                            --approved-by MSG_ID [--apply]

plan writes OUT/plan.csv (one row per 13-week row whose window holds a
split-sized jump: action update / remove / same), OUT/adds.csv (calls with no
row that the new job will add because a listed split brings their return back
inside the bounds; the job adds them, not this script), OUT/summary.txt with
the board replica before/after and the proven records touched, and the plan's
sha256 (over plan.csv). No prices are written to OUT; returns only.

yahoo reads OUT/plan.csv only and checks every update/remove row against
Yahoo's split-adjusted daily closes (cache in OUT/yahoo/).

apply re-plans inside its own transaction, refuses when the sha differs or a
row count is above --max-rows, saves a backup of every row it touches, updates
/ removes, re-plans again inside the same transaction (must be 0 actions) and
commits only with --apply. undo puts the backed-up rows back.
The database address comes from the environment (railway run -s Postgres);
an internal Railway address is refused. Nothing is printed that holds it.
"""
import argparse
import csv
import gzip
import hashlib
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

PLAN_COLS = ["prediction_id", "forecaster_id", "ticker", "direction", "entry_date", "exit_date",
             "window_close", "action", "reason", "old_alpha", "new_alpha", "old_stock", "new_stock",
             "spy", "new_spy", "jumps", "others"]


def session(read_only):
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("STOP: no DATABASE_PUBLIC_URL / DATABASE_URL in the environment")
    if ".railway.internal" in url:
        sys.exit("STOP: this is Railway's internal address; run with the public one (service Postgres)")
    os.environ["DATABASE_URL"] = url
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    opts = "-c statement_timeout=60000"
    if read_only:
        opts = "-c default_transaction_read_only=on " + opts
    db = Session(create_engine(url, connect_args={"options": opts}))
    db.execute(text("SELECT 1"))
    if read_only and db.execute(text("SHOW transaction_read_only")).scalar() != "on":
        sys.exit("STOP: session is not read only")
    return db


# ---------------------------------------------------------------- planning

_ROW_SQL = """
SELECT a.prediction_id, a.forecaster_id, UPPER(p.ticker), p.direction, a.entry_date,
       a.window_close, a.alpha_13w, a.stock_return, a.spy_return
FROM {t} a JOIN predictions p ON p.id = a.prediction_id
WHERE p.ticker IS NOT NULL
"""

_CLOSES_SQL = """
SELECT u.pid, e.close, x.bar_date, x.close, se.close, sx.close
FROM unnest(:pids ::int[], :tks ::text[], :eds ::date[]) AS u(pid, tk, ed)
LEFT JOIN LATERAL (SELECT b.close FROM price_bars b
                   WHERE b.ticker = u.tk AND b.bar_date = u.ed LIMIT 1) e ON TRUE
LEFT JOIN LATERAL (SELECT b.bar_date, b.close FROM price_bars b
                   WHERE b.ticker = u.tk AND b.bar_date <= u.ed + {h} AND b.bar_date > u.ed + {h} - 7
                   ORDER BY b.bar_date DESC LIMIT 1) x ON TRUE
LEFT JOIN LATERAL (SELECT b.close FROM price_bars b
                   WHERE b.ticker = 'SPY' AND b.bar_date <= u.ed AND b.bar_date > u.ed - 7
                   ORDER BY b.bar_date DESC LIMIT 1) se ON TRUE
LEFT JOIN LATERAL (SELECT b.close FROM price_bars b
                   WHERE b.ticker = 'SPY' AND b.bar_date <= x.bar_date AND b.bar_date > x.bar_date - 7
                   ORDER BY b.bar_date DESC LIMIT 1) sx ON TRUE
"""


def build_plan(db, log=print):
    """Rows of the plan (dicts, PLAN_COLS) for every 13-week row whose window
    holds a split-sized jump. Read only."""
    from sqlalchemy import text
    from services import return_display as rd
    from services.alpha_rank import ALPHA_HORIZON_DAYS, ALPHA_TABLE
    from services.alpha13w_splits import adjust_exit, values, window_jumps

    t0 = time.time()
    rows = db.execute(text(_ROW_SQL.format(t=ALPHA_TABLE))).fetchall()
    tks = sorted({r[2] for r in rows})
    log(f"  13-week rows {len(rows)}, tickers {len(tks)} ({time.time() - t0:.0f}s)")
    before = rd._JUMP_FAILURES
    jumps = rd._split_jumps(db, tks)
    if rd._JUMP_FAILURES != before:
        raise SystemExit(f"STOP: {rd._JUMP_FAILURES - before} jump queries failed; plan not valid")
    hit = [r for r in rows if window_jumps(jumps.get(r[2]), r[4], r[5])]
    log(f"  rows with a split-sized jump in the window: {len(hit)} ({time.time() - t0:.0f}s)")
    listed = rd._listed_splits(db, sorted({r[2] for r in hit})) if hit else {}
    others = rd._other_moves(db, sorted({r[2] for r in hit})) if hit else {}
    closes = {}
    for i in range(0, len(hit), 2000):
        part = hit[i:i + 2000]
        got = db.execute(text(_CLOSES_SQL.format(h=int(ALPHA_HORIZON_DAYS))),
                         {"pids": [r[0] for r in part], "tks": [r[2] for r in part],
                          "eds": [r[4] for r in part]}).fetchall()
        for pid, ec, xd, xc, sec, sxc in got:
            closes[pid] = (ec, xd, xc, sec, sxc)
    out = []
    for pid, fid, tk, direction, ed, wc, a_old, s_old, spy_old in hit:
        ec, xd, xc, sec, sxc = closes.get(pid, (None,) * 5)
        jl = window_jumps(jumps.get(tk), ed, xd or wc)
        rec = {"prediction_id": pid, "forecaster_id": fid, "ticker": tk, "direction": direction,
               "entry_date": ed, "exit_date": xd, "window_close": wc,
               "old_alpha": _f(a_old), "old_stock": _f(s_old), "spy": _f(spy_old),
               "jumps": ";".join(f"{d}:{r:.4f}" for d, r in jl),
               "others": ";".join(str(d) for d in (others.get(tk) or []) if ed < d <= (xd or wc)),
               "new_alpha": "", "new_stock": "",
               "new_spy": ""}
        if direction not in ("bullish", "bearish"):
            rec.update(action="same", reason="not directional now (left to its own fix)")
        elif ec is None or xc is None or sec is None or sxc is None:
            rec.update(action="same", reason="a close is missing; left as is")
        elif not jl:
            rec.update(action="same", reason="jump after the exit bar")
        else:
            sgn = 1 if direction == "bullish" else -1
            x_adj, status = adjust_exit(ed, xd, xc, jumps.get(tk), listed.get(tk), others.get(tk))
            v = values(sgn, ec, x_adj, sec, sxc)
            if v is None and status == "split":
                rec.update(action="remove", reason="return out of bounds after the split")
            elif v is None:
                rec.update(action="same", reason="out of bounds without a split (not in this fix)")
            elif status != "split":
                mixed = any(r > 1 for _d, r in jl) and any(r < 1 for _d, r in jl)
                rec.update(action="same", reason=("window holds a stretch at another scale (left as is)"
                                                  if rec["others"] or mixed else
                                                  "jump kept as a real move (not in this fix)"))
            elif abs(v[0] - (rec["old_alpha"] or 0)) <= 0.011 and abs(v[1] - (rec["old_stock"] or 0)) <= 0.011:
                rec.update(action="same", reason="already at the entry's scale",
                           new_alpha=v[0], new_stock=v[1], new_spy=v[2])
            else:
                rec.update(action="update", reason="split taken out",
                           new_alpha=v[0], new_stock=v[1], new_spy=v[2])
        out.append(rec)
    out.sort(key=lambda r: r["prediction_id"])
    return out


def _f(v):
    return None if v is None else round(float(v), 2)


def plan_sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def change_rows(path):
    """The rows of a plan.csv that change something (update / remove), as
    read from the file. Apply compares these, not the whole file: the
    insert-only 13-week job adds rows all day, and a new row that changes
    nothing must not void an approved plan (2026-12-27: one new SCYX row
    between plan and apply stopped the approved run)."""
    with open(path, newline="") as f:
        return [r for r in csv.DictReader(f) if r.get("action") in ("update", "remove")]


def write_plan(rows, out):
    path = os.path.join(out, "plan.csv")
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=PLAN_COLS, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in PLAN_COLS})
    return path


def board_rows(db):
    """(fid, pid, alpha) rows the alpha board ranks (same filters as the board)."""
    from sqlalchemy import text
    from routers import leaderboard as lb
    from services.alpha_rank import ALPHA_TABLE, ALPHA_WINDOW_DAYS
    where, params, _ = lb._leaderboard_filter_clauses(db, scored_only=False)
    where = list(where) + ["p.direction = 'bullish'", "a.window_close <= CURRENT_DATE",
                           f"a.window_close > CURRENT_DATE - {int(ALPHA_WINDOW_DAYS)}"]
    return db.execute(text(f"""
        SELECT p.forecaster_id, a.prediction_id, a.alpha_13w
        FROM {ALPHA_TABLE} a JOIN predictions p ON p.id = a.prediction_id
        WHERE {" AND ".join(where)}"""), params).fetchall()


def rank(rows, override=None, adds=()):
    from services.alpha_rank import ALPHA_MIN_CALLS, shrunk_alpha_score
    override = override or {}
    g = defaultdict(list)
    for fid, pid, a in rows:
        if pid in override:
            a = override[pid]
        if a is None:
            continue
        g[fid].append(float(a))
    for fid, a in adds:
        g[fid].append(float(a))
    sc = [(shrunk_alpha_score(sum(v) / len(v), len(v)), len(v), -fid, fid)
          for fid, v in g.items() if len(v) >= ALPHA_MIN_CALLS]
    sc.sort(reverse=True)
    return [x[3] for x in sc]


def adds_by_job(db, log=print):
    """Calls with no row now that the new job will add in its look-back
    (listed split brings the return inside the bounds). Read only."""
    from jobs.refresh_alpha_13w import RETRY_LOOKBACK_DAYS, _BATCH_DAYS, candidate_rows
    from services.alpha_rank import ALPHA_HORIZON_DAYS
    today = date.today()
    hi_cap = today - timedelta(days=ALPHA_HORIZON_DAYS + 1)
    cur = today - timedelta(days=RETRY_LOOKBACK_DAYS)
    adds, totals = [], Counter()
    while cur < hi_cap:
        nxt = min(cur + timedelta(days=_BATCH_DAYS), hi_cap)
        rows, counts = candidate_rows(db, cur, nxt)
        totals.update(counts)
        adds += [r for r in rows if r["split"] == "split"]
        cur = nxt
    log(f"  job look-back: candidates {totals['candidates']}, would add {len(adds)} with a split taken out, "
        f"out of bounds {totals['out_of_bounds']}")
    return adds, totals


def cmd_plan(a):
    os.makedirs(a.out, exist_ok=True)
    db = session(read_only=True)
    print("connected, read only", flush=True)
    if a.check_connection:
        return
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [f"alpha13w_split_fix plan {started} (tool-run, read only)"]
    rows = build_plan(db, log=lambda s: (print(s, flush=True), lines.append(s)))
    db.rollback()
    adds, totals = adds_by_job(db, log=lambda s: (print(s, flush=True), lines.append(s)))
    db.rollback()
    try:
        board = board_rows(db)
    except Exception as e:  # report, don't stop: the plan itself is still valid
        lines.append(f"  board rows: could not read ({type(e).__name__}: {str(e)[:120]})")
        board = []
    db.rollback()
    on_board = {pid for _f, pid, _a in board}
    for r in rows:
        r["on_board"] = int(r["prediction_id"] in on_board)
    path = write_plan(rows, a.out)
    with open(os.path.join(a.out, "on_board.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["prediction_id", "on_board"])
        for r in rows:
            w.writerow([r["prediction_id"], r["on_board"]])
    sha = plan_sha(path)
    with open(os.path.join(a.out, "adds.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["prediction_id", "forecaster_id", "entry_date", "alpha", "stock"])
        for r in adds:
            w.writerow([r["pid"], r["fid"], r["entry"], r["alpha"], r["stock"]])
    acts = Counter(r["action"] for r in rows)
    lines.append(f"  plan rows {len(rows)}: {dict(acts)}; reasons {dict(Counter(r['reason'] for r in rows))}")
    lines.append(f"  PLAN_SHA256 {sha}")
    ch = [r for r in rows if r["action"] in ("update", "remove")]
    lines.append(f"  board rows changed: {sum(r['on_board'] for r in ch)} of {len(board)} "
                 f"(update {sum(r['on_board'] for r in ch if r['action'] == 'update')}, "
                 f"remove {sum(r['on_board'] for r in ch if r['action'] == 'remove')})")
    override = {r["prediction_id"]: (r["new_alpha"] if r["action"] == "update" else None) for r in ch}
    # adds that land in the board window and are bullish (the job signs by direction)
    from sqlalchemy import text
    add_board = []
    if adds:
        from services.alpha_rank import ALPHA_WINDOW_DAYS
        ok = {x[0] for x in db.execute(text(
            "SELECT id FROM predictions WHERE id = ANY(:i) AND direction = 'bullish'"),
            {"i": [r["pid"] for r in adds]})}
        lo = date.today() - timedelta(days=int(ALPHA_WINDOW_DAYS))
        add_board = [(r["fid"], r["alpha"]) for r in adds
                     if r["pid"] in ok and lo < r["wclose"] <= date.today()]
    lines.append(f"  job adds in the board window: {len(add_board)}")
    before = rank(board)
    after_fix = rank(board, override)
    after_all = rank(board, override, add_board)
    try:
        from routers import leaderboard as lb
        live = [x.get("id") or x.get("forecaster_id") for x in (lb._build_alpha_leaderboard(db, limit=100) or [])]
    except Exception:
        live = []
    db.rollback()
    ids = set(before[:100]) | set(after_fix[:100]) | set(after_all[:100])
    names = dict(db.execute(text("SELECT id, name FROM forecasters WHERE id = ANY(:f)"),
                            {"f": sorted(ids)}).fetchall()) if ids else {}
    lines.append(f"  replica vs live top 100: same names {len(set(before[:100]) & set(live))} of {len(live)}; "
                 f"same order in top 20: {before[:20] == live[:20]}")
    for label, aft in (("this fix", after_fix), ("this fix + job adds", after_all)):
        for k in (20, 100):
            enter = [names.get(f, f) for f in aft[:k] if f not in before[:k]]
            leave = [names.get(f, f) for f in before[:k] if f not in aft[:k]]
            lines.append(f"  {label}, top {k}: enter {enter}; leave {leave}")
        moved = [(names.get(f, f), before.index(f) + 1, aft.index(f) + 1)
                 for f in before[:20] if f in aft and aft.index(f) != before.index(f)]
        lines.append(f"  {label}, top 20 moves (name, before, after): {moved}")
    try:
        from services.whole_record import whole_records
        recs = whole_records(db)
        touched = Counter(r["forecaster_id"] for r in ch)
        proven = sorted(((names.get(f) or f, f, n) for f, n in touched.items()
                         if (recs.get(f) or {}).get("record") == "proven"), key=lambda x: -x[2])
        lines.append(f"  proven records holding changed rows: {len(proven)} {proven[:15]}")
    except Exception as e:
        lines.append(f"  proven check: could not run ({type(e).__name__}: {str(e)[:120]})")
    db.rollback()
    txt = "\n".join(lines) + "\n"
    open(os.path.join(a.out, "summary.txt"), "w").write(txt)
    print(txt)


# ---------------------------------------------------------------- yahoo (no DB)

def _yahoo(ticker, d_from, d_to, cache, pause):
    os.makedirs(cache, exist_ok=True)
    path = os.path.join(cache, f"{ticker}_{d_from}_{d_to}.json")
    if os.path.exists(path):
        data = json.load(open(path))
    else:
        p1 = int(datetime(d_from.year, d_from.month, d_from.day, tzinfo=timezone.utc).timestamp())
        p2 = int(datetime(d_to.year, d_to.month, d_to.day, tzinfo=timezone.utc).timestamp())
        url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ticker)}"
               f"?period1={p1}&period2={p2}&interval=1d&events=split")
        time.sleep(pause)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode())
        except Exception as e:  # noqa: BLE001 - recorded, not fatal
            data = {"error": f"{type(e).__name__}"}
        json.dump(data, open(path, "w"))
    res = ((data or {}).get("chart") or {}).get("result")
    if not res:
        return None
    r = res[0]
    bars = {}
    for t, c in zip(r.get("timestamp") or [], ((r.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []):
        if c:
            bars[datetime.fromtimestamp(t, tz=timezone.utc).date()] = float(c)
    return bars or None


def _near(bars, d, back_only=False, days=4):
    best = None
    for k, v in bars.items():
        if back_only and k > d:
            continue
        g = abs((k - d).days)
        if g <= days and (best is None or g < best[0]):
            best = (g, v)
    return best[1] if best else None


def cmd_yahoo(a):
    path = os.path.join(a.out, "plan.csv")
    rows = [r for r in csv.DictReader(open(path)) if r["action"] in ("update", "remove")]
    ob_path = os.path.join(a.out, "on_board.csv")
    ob = {x["prediction_id"]: x["on_board"] for x in csv.DictReader(open(ob_path))} if os.path.exists(ob_path) else {}
    for r in rows:
        r["on_board"] = ob.get(r["prediction_id"], "")
    by_t = defaultdict(list)
    for r in rows:
        by_t[r["ticker"]].append(r)
    res = []
    for t, items in sorted(by_t.items()):
        eds = [date.fromisoformat(r["entry_date"]) for r in items]
        xds = [date.fromisoformat(r["exit_date"] or r["window_close"]) for r in items]
        bars = _yahoo(t, min(eds) - timedelta(days=10), max(xds) + timedelta(days=10),
                      os.path.join(a.out, "yahoo"), a.pause)
        for r, ed, xd in zip(items, eds, xds):
            y = None
            if bars:
                e, x = _near(bars, ed), _near(bars, xd, back_only=True, days=7)
                if e and x:
                    y = round((x / e - 1) * 100, 2)
            old = float(r["old_stock"]) if r["old_stock"] else None
            new = float(r["new_stock"]) if r["new_stock"] else None
            if y is None:
                v = "no yahoo"
            elif r["action"] == "update":
                v = ("new right" if abs(new - y) <= max(3.0, 0.1 * abs(y)) else
                     "old right" if old is not None and abs(old - y) <= max(3.0, 0.1 * abs(y)) else "both off")
            else:
                v = ("remove ok: old wrong" if old is None or abs(old - y) > max(3.0, 0.1 * abs(y))
                     else "old was right: remove not needed")
            res.append({**r, "yahoo_stock": y, "verdict": v})
    cols = PLAN_COLS + ["on_board", "yahoo_stock", "verdict"]
    with open(os.path.join(a.out, "yahoo_check.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(res)
    c = Counter((r["action"], r["verdict"]) for r in res)
    cb = Counter((r["action"], r["verdict"]) for r in res if r["on_board"] == "1")
    lines = [f"alpha13w_split_fix yahoo {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} (tool-run, no database)",
             f"  plan sha {plan_sha(path)}; rows checked {len(res)}",
             f"  all: {sorted(c.items())}", f"  board rows: {sorted(cb.items())}"]
    bad = [r for r in res if r["verdict"] in ("old right", "both off", "old was right: remove not needed")]
    for r in bad[:25]:
        lines.append(f"    {r['prediction_id']} {r['ticker']} {r['action']} {r['entry_date']}..{r['exit_date']}: "
                     f"old {r['old_stock']} new {r['new_stock']} yahoo {r['yahoo_stock']} -> {r['verdict']}")
    txt = "\n".join(lines) + "\n"
    open(os.path.join(a.out, "yahoo_summary.txt"), "w").write(txt)
    print(txt)


# ---------------------------------------------------------------- apply / undo

def _row_dicts(db, pids):
    from sqlalchemy import text
    from services.alpha_rank import ALPHA_TABLE
    rows = db.execute(text(f"SELECT * FROM {ALPHA_TABLE} WHERE prediction_id = ANY(:p)"),
                      {"p": pids}).mappings().fetchall()
    return [{k: (v.isoformat() if isinstance(v, (date, datetime)) else
                 (float(v) if v is not None and not isinstance(v, (int, str, bool)) else v))
             for k, v in r.items()} for r in rows]


def cmd_apply(a):
    from sqlalchemy import text
    from services.alpha_rank import ALPHA_TABLE
    want = a.plan_sha.strip().lower()
    disk = plan_sha(os.path.join(a.out, "plan.csv"))
    if disk != want:
        sys.exit(f"STOP: plan.csv on disk has sha {disk}, not {want}")
    db = session(read_only=False)
    rows = build_plan(db)
    tmp = os.path.join(a.out, "replan")
    os.makedirs(tmp, exist_ok=True)
    replan = write_plan(rows, tmp)
    got = plan_sha(replan)
    if got != want:
        if change_rows(replan) != change_rows(os.path.join(a.out, "plan.csv")):
            db.rollback()
            sys.exit(f"STOP: the rows to change differ from the plan (now {got}); nothing written")
        with open(replan, newline="") as f:
            n_now = sum(1 for _ in csv.DictReader(f))
        with open(os.path.join(a.out, "plan.csv"), newline="") as f:
            n_then = sum(1 for _ in csv.DictReader(f))
        print(f"plan file now {got}: plan rows {n_then} -> {n_now}; "
              f"the rows to change are identical, going on", flush=True)
    ups = [r for r in rows if r["action"] == "update"]
    rms = [r for r in rows if r["action"] == "remove"]
    if len(ups) + len(rms) > a.max_rows:
        db.rollback()
        sys.exit(f"STOP: {len(ups) + len(rms)} rows to change, above --max-rows {a.max_rows}")
    pids = [r["prediction_id"] for r in ups + rms]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = os.path.join(a.out, f"backup_{stamp}.json.gz")
    with gzip.open(backup, "wt") as f:
        json.dump({"plan_sha": want, "approved_by": a.approved_by, "started": stamp,
                   "table": ALPHA_TABLE, "rows": _row_dicts(db, pids)}, f)
    print(f"backup {backup} sha256 {plan_sha(backup)} ({len(pids)} rows)", flush=True)
    for r in ups:
        db.execute(text(f"UPDATE {ALPHA_TABLE} SET alpha_13w = :a, stock_return = :s, spy_return = :y "
                        f"WHERE prediction_id = :p"), {"a": r["new_alpha"], "s": r["new_stock"],
                                                      "y": r["new_spy"], "p": r["prediction_id"]})
    if rms:
        db.execute(text(f"DELETE FROM {ALPHA_TABLE} WHERE prediction_id = ANY(:p)"),
                   {"p": [r["prediction_id"] for r in rms]})
    left = [r for r in build_plan(db) if r["action"] in ("update", "remove")]
    print(f"updated {len(ups)}, removed {len(rms)}; after-check in the transaction: {len(left)} left", flush=True)
    if left:
        db.rollback()
        sys.exit("STOP: after-check not empty; rolled back, nothing written")
    if not a.apply:
        db.rollback()
        print("dry run (no --apply): rolled back")
        return
    db.commit()
    print(f"COMMITTED {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} plan {want} approved_by {a.approved_by}")


def cmd_undo(a):
    from sqlalchemy import text
    data = json.load(gzip.open(a.backup, "rt"))
    rows = data["rows"]
    if not rows:
        sys.exit("STOP: backup holds no rows")
    t = data["table"]
    db = session(read_only=False)
    cols = list(rows[0].keys())
    sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c != "prediction_id")
    sql = text(f"INSERT INTO {t} ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)}) "
               f"ON CONFLICT (prediction_id) DO UPDATE SET {sets}")
    for r in rows:
        db.execute(sql, r)
    back = _row_dicts(db, [r["prediction_id"] for r in rows])
    same = {json.dumps(r, sort_keys=True) for r in back} == {json.dumps(r, sort_keys=True) for r in rows}
    print(f"restored {len(rows)} rows; identical to the backup: {same}")
    if not same:
        db.rollback()
        sys.exit("STOP: restored rows differ from the backup; rolled back")
    if not a.apply:
        db.rollback()
        print("dry run (no --apply): rolled back")
        return
    db.commit()
    print(f"UNDO COMMITTED {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} approved_by {a.approved_by}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan"); p.add_argument("out"); p.add_argument("--check-connection", action="store_true")
    y = sub.add_parser("yahoo"); y.add_argument("out"); y.add_argument("--pause", type=float, default=0.5)
    ap_ = sub.add_parser("apply"); ap_.add_argument("out"); ap_.add_argument("--plan-sha", required=True)
    ap_.add_argument("--approved-by", required=True); ap_.add_argument("--max-rows", type=int, required=True)
    ap_.add_argument("--apply", action="store_true")
    u = sub.add_parser("undo"); u.add_argument("backup"); u.add_argument("--approved-by", required=True)
    u.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    {"plan": cmd_plan, "yahoo": cmd_yahoo, "apply": cmd_apply, "undo": cmd_undo}[a.cmd](a)


if __name__ == "__main__":
    main()
