"""READ ONLY. Tickers whose price_bars hold two scales because a stretch of
days was fetched split-adjusted after a later split (2026-12-27: SITM 3:1 on
12-07 stored at a third of its price from 2026-08-18; 154 tickers jump on
2026-06-01, the grouped-feed backfill start). Builds what a repair plan needs.

Inputs: seams.csv and seam_calls.csv from mixed_scale_seams_files.py (PC).
Keeps seams whose source pair is a switch into the late fetch
(--pairs, default fmp>massive_grouped, live_eval>massive_grouped,
massive_grouped>massive_fix_1225).

    railway run -s Postgres -- python3 scripts/mixed_scale_read_2026_12.py OUT \
        --seams seams1/seams.csv --calls seams1/seam_calls.csv [--files-only | --check-connection]

Writes OUT/ (stays on the PC: price data):
  splits.csv        split-table rows of the seam tickers
  seam_verdict.csv  per seam: the later listed split that explains it (or none)
  bars_around.csv   each seam ticker's bars, 40 days either side of its seam
  calls.csv         the calls spanning a seam: stored fields, visibility,
                    shown return now and with the stretch put back at the
                    true price (confirmed seams only), target check
  summary.txt       counts only
Read-only session, 60 s per statement; no write of any kind.
"""
import argparse
import csv
import os
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

PAIRS = ("fmp>massive_grouped", "live_eval>massive_grouped", "massive_grouped>massive_fix_1225")
TOL = 0.15
AROUND = 40


def read_inputs(seams_path, calls_path, pairs, fetched_by):
    seams = {}
    for r in csv.DictReader(open(seams_path)):
        if f"{r.get('prev_source')}>{r.get('source')}" not in pairs:
            continue
        try:
            d = date.fromisoformat(r["bar_date"][:10])
            ratio = float(r["ratio"])
        except (KeyError, ValueError):
            sys.exit(f"STOP: bad seams row {r}")
        if d > fetched_by or ratio <= 0:
            sys.exit(f"STOP: bad seams row {r}")
        seams[(r["ticker"].upper(), d)] = {"ticker": r["ticker"].upper(), "seam": d, "ratio": ratio,
                                          "pair": f"{r['prev_source']}>{r['source']}"}
    calls = defaultdict(list)
    for r in csv.DictReader(open(calls_path)):
        try:
            k = (r["ticker"].upper(), date.fromisoformat(r["seam_date"][:10]))
            pid = int(r["id"])
        except (KeyError, ValueError):
            sys.exit(f"STOP: bad seam_calls row {r}")
        if k in seams:
            calls[pid].append(k)
    if not seams:
        sys.exit("STOP: no seams of the chosen pairs in the file")
    return seams, calls


def explain(seam, splits, fetched_by):
    """The later listed split (date, factor) whose factor undoes the jump, else None."""
    for d, f in sorted(splits):
        if seam["seam"] <= d <= fetched_by and abs(seam["ratio"] * f - 1) <= TOL:
            return d, f
    return None


def true_price(close, bar_day, seam_day, split):
    """Close put back at the true price of its day: a bar on the late-fetched
    stretch [seam, split day) was divided by the split factor."""
    if split is None or close is None:
        return close
    sd, f = split
    return close * f if seam_day <= bar_day < sd else close


def session():
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("no DATABASE_PUBLIC_URL / DATABASE_URL in the environment")
    if ".railway.internal" in url:
        sys.exit("this is Railway's internal address; run with the public one (service Postgres)")
    os.environ["DATABASE_URL"] = url
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    eng = create_engine(url, connect_args={
        "options": "-c default_transaction_read_only=on -c statement_timeout=60000"})
    db = Session(eng)
    db.execute(text("SELECT 1"))
    if db.execute(text("SHOW transaction_read_only")).scalar() != "on":
        sys.exit("STOP: session is not read only")
    return db


def _close_near(bars, day):
    best = None
    for d, c, _s in bars:
        g = abs((d - day).days)
        if g <= 10 and (best is None or g < best[0]):
            best = (g, d, c)
    return (best[1], best[2]) if best else (None, None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--seams", required=True)
    ap.add_argument("--calls", required=True)
    ap.add_argument("--pairs", default=",".join(PAIRS))
    ap.add_argument("--fetched-by", default="2026-12-27")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--files-only", action="store_true")
    g.add_argument("--check-connection", action="store_true")
    a = ap.parse_args()
    fetched_by = date.fromisoformat(a.fetched_by)
    seams, calls = read_inputs(a.seams, a.calls, set(a.pairs.split(",")), fetched_by)
    tickers = sorted({s["ticker"] for s in seams.values()})
    print(f"inputs ok: {len(seams)} seams on {len(tickers)} tickers, {len(calls)} calls", flush=True)
    if a.files_only:
        print("files only: no database connection made")
        return
    db = session()
    print("connected, read only", flush=True)
    from sqlalchemy import text
    from services.prediction_visibility import visible_where_sql
    from services import return_display as rd
    if a.check_connection:
        db.rollback()
        print("check-connection: ok, no rows read")
        return
    os.makedirs(a.out, exist_ok=True)
    started = datetime.utcnow().isoformat(timespec="seconds") + "Z"

    splits = defaultdict(list)
    for t, d, n, dn in db.execute(text(
            "SELECT UPPER(symbol), date, numerator, denominator FROM fmp_splits "
            "WHERE UPPER(symbol) = ANY(:t)"), {"t": tickers}).fetchall():
        if n and dn and float(n) > 0 and float(dn) > 0:
            splits[t].append((d if isinstance(d, date) else date.fromisoformat(str(d)[:10]), float(n) / float(dn)))
    with open(os.path.join(a.out, "splits.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["ticker", "date", "factor"])
        for t in tickers:
            for d, fct in sorted(splits[t]):
                w.writerow([t, d, round(fct, 6)])

    verdict = {}
    with open(os.path.join(a.out, "seam_verdict.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["ticker", "seam", "ratio", "pair", "listed_split_date", "listed_factor", "status"])
        for k, s in sorted(seams.items()):
            ex = explain(s, splits[s["ticker"]], fetched_by)
            verdict[k] = ex
            w.writerow([s["ticker"], s["seam"], s["ratio"], s["pair"], ex[0] if ex else "",
                        ex[1] if ex else "", "explained by a later listed split" if ex else "not explained"])

    bars = defaultdict(list)
    n_bars = 0
    with open(os.path.join(a.out, "bars_around.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["ticker", "seam", "bar_date", "close", "source"])
        for k, s in sorted(seams.items()):
            rows = db.execute(text(
                "SELECT bar_date, close, source FROM price_bars WHERE ticker = :t "
                "AND bar_date BETWEEN :a AND :b ORDER BY bar_date"),
                {"t": s["ticker"], "a": s["seam"] - timedelta(days=AROUND),
                 "b": s["seam"] + timedelta(days=AROUND)}).fetchall()
            for d, c, src in rows:
                w.writerow([s["ticker"], s["seam"], d, float(c), src])
                n_bars += 1
    db.rollback()

    ids = sorted(calls)
    crow = db.execute(text(f"""
        SELECT p.id, UPPER(p.ticker), p.direction, p.entry_price, p.target_price, p.outcome,
               p.actual_return, p.prediction_date::date, p.evaluation_date::date, p.window_days,
               COALESCE(p.source_type, ''), {visible_where_sql('p', True)}, {visible_where_sql('p', False)}
          FROM predictions p WHERE p.id = ANY(:i)"""), {"i": ids}).fetchall()
    shown = rd.verified_true_returns_batch(db, [(r[0], r[1], r[2], r[3], r[7], r[8], r[9], r[5]) for r in crow])
    out_rows = []
    for (pid, tk, di, en, tg, oc, ar, pd, ed, wd, src, vis_p, vis_b) in crow:
        eval_day = ed or (pd + timedelta(days=wd or 90))
        pbars = db.execute(text(
            "SELECT bar_date, close, source FROM price_bars WHERE ticker = :t AND bar_date BETWEEN :a AND :b"),
            {"t": tk, "a": pd - timedelta(days=10), "b": pd + timedelta(days=10)}).fetchall()
        ebars = db.execute(text(
            "SELECT bar_date, close, source FROM price_bars WHERE ticker = :t AND bar_date BETWEEN :a AND :b"),
            {"t": tk, "a": eval_day - timedelta(days=10), "b": eval_day + timedelta(days=10)}).fetchall()
        rd_, rc = _close_near([(b[0], float(b[1]), b[2]) for b in pbars], pd)
        xd, xc = _close_near([(b[0], float(b[1]), b[2]) for b in ebars], eval_day)
        ks = calls[pid]
        ex = [verdict[k] for k in ks if verdict.get(k)]
        seam_k = next((k for k in ks if verdict.get(k)), ks[0])
        rc_t = true_price(rc, rd_, seam_k[1], verdict.get(seam_k)) if rd_ else None
        xc_t = true_price(xc, xd, seam_k[1], verdict.get(seam_k)) if xd else None
        fixed = None
        if ex and rc_t and xc_t and rc_t > 0:
            mv = (xc_t - rc_t) / rc_t * 100
            fixed = round(-mv if (di or "").lower() == "bearish" else mv, 2)
        tgt = None
        if ex and tg and xc_t:
            tgt = ("reached" if ((di or "").lower() == "bullish" and xc_t >= float(tg)) or
                   ((di or "").lower() == "bearish" and xc_t <= float(tg)) else "not reached")
        out_rows.append({"id": pid, "ticker": tk, "direction": di, "entry": en, "target": tg, "outcome": oc,
                         "stored_return": ar, "prediction_date": pd, "evaluation_date": eval_day,
                         "source": src, "visible_profile": vis_p, "visible_board": vis_b,
                         "shown_now": shown.get(pid), "seam": seam_k[1], "seam_explained": bool(ex),
                         "ref_close": rc, "exit_close": xc, "exit_close_true": xc_t,
                         "return_true_price": fixed, "target_at_true_exit": tgt})
    db.rollback()
    with open(os.path.join(a.out, "calls.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()) if out_rows else ["id"], lineterminator="\n")
        w.writeheader()
        w.writerows(out_rows)

    exp = [k for k, v in verdict.items() if v]
    chg = [r for r in out_rows if r["return_true_price"] is not None and
           (r["shown_now"] is None or abs(r["return_true_price"] - r["shown_now"]) > 3)]
    vmis = [r for r in out_rows if r["target_at_true_exit"] and
            ((r["target_at_true_exit"] == "reached") != (r["outcome"] in ("hit", "correct")))]
    lines = [f"mixed_scale_read_2026_12 {started} (tool-run, read only)",
             f"seams {len(seams)} on {len(tickers)} tickers; explained by a later listed split {len(exp)} "
             f"on {len({k[0] for k in exp})} tickers; by pair {dict(Counter(s['pair'] for s in seams.values()))}",
             f"  explained by pair {dict(Counter(seams[k]['pair'] for k in exp))}",
             f"split-table rows read {sum(len(v) for v in splits.values())}; bars around seams {n_bars}",
             f"calls spanning a seam {len(out_rows)} (of {len(ids)} ids); visible on profiles "
             f"{sum(1 for r in out_rows if r['visible_profile'])}, on boards {sum(1 for r in out_rows if r['visible_board'])}",
             f"  over an explained seam {sum(1 for r in out_rows if r['seam_explained'])}; shown return off by >3 pts "
             f"from the true-price return {len(chg)}; stored verdict vs target at true exit disagree {len(vmis)} "
             f"(simple target check, hit/near rules not applied)"]
    for r in sorted(chg + [x for x in vmis if x not in chg], key=lambda r: r["id"])[:40]:
        lines.append(f"    {r['id']} {r['ticker']} {r['direction']} {r['outcome']} shown {r['shown_now']} true-price "
                     f"{r['return_true_price']} target {r['target']} true exit {r['exit_close_true']} "
                     f"({r['target_at_true_exit']}) seam {r['seam']} vis {r['visible_profile']}/{r['visible_board']}")
    txt = "\n".join(lines) + "\n"
    open(os.path.join(a.out, "summary.txt"), "w").write(txt)
    print(txt)


if __name__ == "__main__":
    main()
