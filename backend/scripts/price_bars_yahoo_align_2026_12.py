"""Put one ticker's stored bars back on Yahoo's own-day scale where they are off.

    files-only  python3 scripts/price_bars_yahoo_align_2026_12.py files-only --ticker XAIR --yahoo-dir YDIR
    plan        python3 scripts/price_bars_yahoo_align_2026_12.py plan OUT --ticker XAIR --from 2025-01-01 --to 2026-12-26 \
                    --yahoo-dir YDIR --must-agree 135983
    apply       ... apply OUT <same inputs> --confirm PLAN_SHA --approved-by MSG_ID --max-bars N
    undo        ... undo BACKUP.json --approved-by MSG_ID [--apply]

Why (12-27 re-check): XAIR 135983 shows +72% while Yahoo and its stored
verdict say -91%. The stored bars carry a x2.5 step on 2026-01-13 and no x20
step at the listed 1:20 split of 2026-07-13: part of the window is stored on
another scale, so entry and exit are compared across scales.

Plan (read only): every stored bar of the ticker in [from, to] whose close is
more than 3% away from Yahoo's close on the same day (at that day's own share
scale) is planned to take Yahoo's close. Days Yahoo lacks are left as they are.
The plan sha covers plan.csv (PC only: it holds prices).

Apply re-plans in one transaction and stops unless the sha matches, then:
copies each old row to price_bars_excluded (reason yahoo_align_1227, plan
sha), sets close to Yahoo's and scales open/high/low/adj_close by the same
factor (new close / old close), source yahoo_align_1227; and before commit:
  * gate over EVERY visible scored call on the ticker: STOP and roll back if
    any call that agreed with Yahoo before does not agree after;
  * every --must-agree call agrees with Yahoo after, else STOP;
  * bumps price_data_epoch.
Undo puts the old rows back from price_bars_excluded (the aligned rows are
copied there first: nothing is deleted).
"""
import argparse
import csv
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import price_bars_fill_holes_2026_12 as fh  # noqa: E402

SOURCE = "yahoo_align_1227"
TOL = 0.03


def plan_rows(stored, ys, lo, hi):
    """[(day, old_close, new_close, ratio)] for stored bars more than 3% off Yahoo."""
    out = []
    for d in sorted(stored):
        if d < lo or d > hi:
            continue
        y = fh.traded(ys, d)
        if not y:
            continue
        r = stored[d] / y
        if abs(r - 1) > TOL:
            out.append((d, stored[d], round(y, 4), round(r, 4)))
    return out


def build(db, a):
    from sqlalchemy import text
    ys = fh.load_yahoo(a.yahoo_dir, a.ticker)
    if not ys:
        sys.exit(f"STOP: no Yahoo chart for {a.ticker}")
    lo, hi = fh.as_d(a.date_from), fh.as_d(a.date_to)
    stored = {fh.as_d(d): float(c) for d, c in db.execute(text(
        "SELECT bar_date, close FROM price_bars WHERE ticker = :t AND bar_date BETWEEN :a AND :b AND close > 0"),
        {"t": a.ticker, "a": lo, "b": hi}).fetchall()}
    rows = plan_rows(stored, ys, lo, hi)
    os.makedirs(a.out, exist_ok=True)
    p = os.path.join(a.out, "plan.csv")
    with open(p, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["ticker", "bar_date", "old_close", "new_close", "ratio"])
        for d, o, n, r in rows:
            w.writerow([a.ticker, d.isoformat(), f"{o:.4f}", f"{n:.4f}", f"{r:.4f}"])
    sha = fh.sha256(p)
    runs, prev = [], None
    for d, _o, _n, r in rows:
        if prev and (d - prev).days <= 5:
            runs[-1][1], runs[-1][2] = d, runs[-1][2] + 1
        else:
            runs.append([d, d, 1])
        prev = d
    print(f"plan sha {sha}: {a.ticker} {len(stored)} stored bars in range, {len(rows)} more than 3% off Yahoo, "
          f"in {len(runs)} runs:")
    for s, e, n in runs:
        rs = [r for d, _o, _n, r in rows if s <= d <= e]
        print(f"  {s}..{e}: {n} bars, stored/Yahoo {min(rs):.3f}..{max(rs):.3f}")
    return rows, sha, ys


def gate(db, a, ys, ids_must):
    items = [(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7]) for r in fh.ticker_calls(db, {a.ticker})]
    return items


def cmd_apply(a):
    if not a.approved_by.startswith("cmsg_"):
        sys.exit("STOP: --approved-by must be the id of his typed message (cmsg_...)")
    from sqlalchemy import text
    from services.price_bars_holes import refuse_holes
    from services.price_data_epoch import bump
    db = fh.session(read_only=False)
    rows, sha, ys = build(db, a)
    if sha != a.confirm:
        db.rollback()
        sys.exit(f"STOP: re-made plan sha {sha} differs from --confirm {a.confirm}; nothing written")
    if not rows:
        db.rollback()
        sys.exit("STOP: nothing to align")
    if len(rows) > a.max_bars:
        db.rollback()
        sys.exit(f"STOP: {len(rows)} bars planned, above --max-bars {a.max_bars}; nothing written")
    items = gate(db, a, ys, a.must_agree)
    before = fh.shown(db, items)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    print(f"apply {stamp} plan {sha} approved-by {a.approved_by}", flush=True)
    for d, o, n, _r in rows:
        db.execute(text(
            "INSERT INTO price_bars_excluded (ticker, bar_date, open, high, low, close, volume, adj_close, source, "
            "fetched_at, reason, plan_sha) SELECT ticker, bar_date, open, high, low, close, volume, adj_close, source, "
            "fetched_at, :r, :s FROM price_bars WHERE ticker = :t AND bar_date = :d"),
            {"t": a.ticker, "d": d, "r": SOURCE, "s": sha})
        db.execute(text(
            "UPDATE price_bars SET open = open * :k, high = high * :k, low = low * :k, adj_close = adj_close * :k, "
            "close = :c, source = :src WHERE ticker = :t AND bar_date = :d"),
            {"t": a.ticker, "d": d, "c": n, "k": n / o, "src": SOURCE})
    refuse_holes(db, [(a.ticker, d) for d, *_ in rows])
    after = fh.shown(db, items)
    worse, must_bad, res = [], [], []
    for it in items:
        d0 = fh.as_d(it[4])
        d1 = fh.as_d(it[5]) if it[5] else d0 + timedelta(days=it[6] or 90)
        y = fh.yahoo_return(ys, it[2], d0, d1)
        b, n = before.get(it[0]), after.get(it[0])
        res.append({"id": it[0], "before": b, "after": n, "yahoo": y})
        if fh.agree(b, y) is True and fh.agree(n, y) is not True:
            worse.append(it[0])
        if it[0] in a.must_agree and fh.agree(n, y) is not True:
            must_bad.append(it[0])
    missing = [i for i in a.must_agree if i not in {it[0] for it in items}]
    moved = [r for r in res if (r["before"] is None) != (r["after"] is None)
             or (r["before"] is not None and abs(r["before"] - r["after"]) > 0.005)]
    print(f"gate over every visible scored call on {a.ticker}: {len(res)} calls; agree with Yahoo before "
          f"{sum(1 for r in res if fh.agree(r['before'], r['yahoo']) is True)}, after "
          f"{sum(1 for r in res if fh.agree(r['after'], r['yahoo']) is True)}; Yahoo undecided "
          f"{sum(1 for r in res if r['yahoo'] is None)}; shown changed {len(moved)}; agreed before and not after {len(worse)}")
    for r in moved:
        print(f"  call {r['id']}: shown {r['before']} -> {r['after']} | Yahoo {r['yahoo']}")
    if worse or must_bad or missing:
        db.rollback()
        sys.exit(f"STOP: made worse {worse}; must-agree not agreeing {must_bad}; must-agree not found {missing}; rolled back")
    backup = os.path.join(a.out, f"backup_{stamp}.json")
    with open(backup, "w") as f:
        json.dump({"plan_sha": sha, "approved_by": a.approved_by, "ticker": a.ticker,
                   "rows": [[d.isoformat(), o, n] for d, o, n, _r in rows], "calls": res}, f, default=str)
    bump(db, f"price_bars_yahoo_align_2026_12 apply {sha[:12]}")
    db.commit()
    print(f"COMMITTED {len(rows)} bars; backup {backup} sha256 {fh.sha256(backup)}")
    print(f"undo: python3 scripts/price_bars_yahoo_align_2026_12.py undo {backup} --approved-by <his id> --apply")
    return 0


def cmd_undo(a):
    from sqlalchemy import text
    from services.price_bars_holes import refuse_holes
    from services.price_data_epoch import bump
    with open(a.backup) as f:
        data = json.load(f)
    tk, sha = data["ticker"], data["plan_sha"]
    days = [fh.as_d(r[0]) for r in data["rows"]]
    db = fh.session(read_only=not a.apply)
    n = db.execute(text("SELECT COUNT(*) FROM price_bars_excluded WHERE ticker = :t AND plan_sha = :s AND reason = :r"),
                   {"t": tk, "s": sha, "r": SOURCE}).scalar()
    print(f"undo: {n} old rows of plan {sha[:12]} kept in price_bars_excluded for {len(days)} days")
    if not a.apply:
        db.rollback()
        print("dry run; add --apply to put them back")
        return 0
    if not a.approved_by.startswith("cmsg_"):
        sys.exit("STOP: --approved-by must be the id of his typed message (cmsg_...)")
    for d in days:
        db.execute(text(
            "INSERT INTO price_bars_excluded (ticker, bar_date, open, high, low, close, volume, adj_close, source, "
            "fetched_at, reason, plan_sha) SELECT ticker, bar_date, open, high, low, close, volume, adj_close, source, "
            "fetched_at, :r, :s FROM price_bars WHERE ticker = :t AND bar_date = :d AND source = :src"),
            {"t": tk, "d": d, "r": f"undo {SOURCE} ({a.approved_by})", "s": sha, "src": SOURCE})
        db.execute(text("""
            UPDATE price_bars b SET open = e.open, high = e.high, low = e.low, close = e.close, volume = e.volume,
                   adj_close = e.adj_close, source = e.source
              FROM (SELECT * FROM price_bars_excluded WHERE ticker = :t AND bar_date = :d AND plan_sha = :s
                       AND reason = :r ORDER BY excluded_at DESC LIMIT 1) e
             WHERE b.ticker = e.ticker AND b.bar_date = e.bar_date AND b.source = :src"""),
            {"t": tk, "d": d, "s": sha, "r": SOURCE, "src": SOURCE})
    refuse_holes(db, [(tk, d) for d in days])
    bump(db, "price_bars_yahoo_align_2026_12 undo")
    db.commit()
    print(f"undone: {len(days)} bars put back")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("files-only", "plan", "apply"):
        p = sub.add_parser(name)
        if name != "files-only":
            p.add_argument("out")
            p.add_argument("--from", dest="date_from", required=True)
            p.add_argument("--to", dest="date_to", required=True)
            p.add_argument("--must-agree", type=lambda s: [int(x) for x in s.split(",") if x], default=[])
        p.add_argument("--ticker", required=True)
        p.add_argument("--yahoo-dir", required=True)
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
    if a.cmd == "files-only":
        ys = fh.load_yahoo(a.yahoo_dir, a.ticker)
        print(f"files-only: {a.ticker} Yahoo chart {'with ' + str(len(ys[0])) + ' days, splits ' + str(ys[1]) if ys else 'MISSING'}")
        return 0
    if a.cmd == "plan":
        db = fh.session(read_only=True)
        build(db, a)
        db.rollback()
        print("(plan only, nothing written)")
        return 0
    return cmd_apply(a)


if __name__ == "__main__":
    try:
        rc = main()
    except SystemExit:
        raise
    except Exception as e:  # a driver message can hold the host: type and place only
        import traceback
        tb = traceback.extract_tb(e.__traceback__)
        where = next((f"{os.path.basename(f.filename)}:{f.lineno}" for f in reversed(tb)
                      if f.filename.endswith("_2026_12.py")), "?")
        sys.exit(f"STOP: {type(e).__name__} at {where} (message not printed)")
    sys.exit(rc)
