"""READ ONLY. What PR 248 (split-aware returns) changes on the site, and how
far the same split fault reaches the 13-week table behind the alpha boards.

    python3 scripts/split_return_impact_readonly.py OUT --cross split_cross_calls.csv \
        [--files-only] [--check-connection] [--extra-id 781043]

--cross       split_cross_calls.csv from split_cross_count_files.py (id, ticker,
              break_date, factor, view, ...). Rows whose view is "yahoo no split"
              are left out.
--files-only  check the file, then stop (no database).
--check-connection  connect, run SELECT 1 in a read-only session, then stop.

Parts (one read-only session, 60 s per statement):
 A  each --extra-id: its source, direction, outcome and every hide flag, and
    whether the site's visibility rule (with and without alt sources) passes.
 B  of the split-crossing calls: how many exist, are scored, are visible on
    profiles (alt sources kept) and on boards (alt sources out).
 C  PR 248: for every forecaster with a visible directional scored call in
    the list, avg return and alpha computed the way the stats refresh does
    it, with the old display rule and with the new one; the live alpha
    board's top 100 (routers.leaderboard._build_alpha_leaderboard) and which
    of them show a different avg return. The board order and the "proven"
    verdict do not read these numbers (code: they read prediction_alpha_13w
    and outcomes), so they cannot move from PR 248.
 D  13-week table: rows of listed calls whose 13-week window holds the
    split-sized jump; the alpha board rebuilt in Python from the same rows
    the live board uses, before and after leaving those rows out (enter and
    leave top 20 / top 100); proven records holding such rows.

Prints counts, forecaster names and ids only; no prices. Files go to OUT.
"""
import argparse
import csv
import os
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

SCORED = ("hit", "near", "miss", "correct", "incorrect")
FLAG_COLS = ("source_type", "direction", "outcome", "verified_by", "conviction_level",
             "is_reported_speech", "is_ambiguous_symbol", "is_weak_basket_call",
             "is_holding_disclosure", "is_no_claim", "is_no_gradeable_claim",
             "is_duplicate_copy", "duplicate_of_id", "source_timestamp_seconds",
             "source_timestamp_method", "evaluation_deferred", "evaluation_deferred_reason",
             "forecaster_id", "deleted_at", "is_hidden", "hidden_reason", "judge_verdict")


def read_cross(path):
    need = {"id", "ticker", "break_date", "factor", "view"}
    rd = csv.DictReader(open(path))
    miss = need - set(rd.fieldnames or [])
    if miss:
        sys.exit(f"STOP: {path} lacks columns {sorted(miss)}")
    rows = {}
    for r in rd:
        if r["view"] == "yahoo no split":
            continue
        try:
            i = int(r["id"])
            bd = date.fromisoformat(r["break_date"])
        except ValueError:
            sys.exit(f"STOP: bad row {r}")
        rows.setdefault(i, []).append(bd)
    if not rows:
        sys.exit("STOP: no usable rows in the cross file")
    return rows


def session():
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("no DATABASE_PUBLIC_URL / DATABASE_URL in the environment")
    if ".railway.internal" in url:
        sys.exit("this is Railway's internal address; run with the public one (service Postgres)")
    os.environ["DATABASE_URL"] = url  # modules that read it at import see the public one
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    eng = create_engine(url, connect_args={
        "options": "-c default_transaction_read_only=on -c statement_timeout=60000"})
    db = Session(eng)
    db.execute(text("SELECT 1"))
    ro = db.execute(text("SHOW transaction_read_only")).scalar()
    if ro != "on":
        sys.exit("STOP: session is not read only")
    return db


def part_a(db, ids, out):
    from sqlalchemy import text
    from services.prediction_visibility import visible_where_sql
    lines = []
    have = {r[0] for r in db.execute(text(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'predictions'"))}
    cols = [c for c in FLAG_COLS if c in have]
    for i in ids:
        row = db.execute(text(f"SELECT {', '.join(cols)} FROM predictions p WHERE p.id = :i"),
                         {"i": i}).mappings().first()
        if not row:
            lines.append(f"A id {i}: no such row")
            continue
        vis_alt = db.execute(text(f"SELECT {visible_where_sql('p', True)} FROM predictions p WHERE p.id = :i"),
                             {"i": i}).scalar()
        vis = db.execute(text(f"SELECT {visible_where_sql('p', False)} FROM predictions p WHERE p.id = :i"),
                         {"i": i}).scalar()
        flags = {k: v for k, v in row.items() if v not in (None, False, "")}
        lines.append(f"A id {i}: visible (alt kept) {vis_alt}, visible (boards) {vis}; set fields {flags}")
        lines.append(f"  columns not in the table: {[c for c in FLAG_COLS if c not in have]}")
    return lines


def part_b(db, cross):
    from sqlalchemy import text
    from services.prediction_visibility import visible_where_sql
    ids = sorted(cross)
    r = db.execute(text(f"""
        SELECT COUNT(*),
               COUNT(*) FILTER (WHERE p.outcome IN {SCORED}),
               COUNT(*) FILTER (WHERE p.outcome IN {SCORED} AND {visible_where_sql('p', True)}),
               COUNT(*) FILTER (WHERE p.outcome IN {SCORED} AND {visible_where_sql('p', False)}),
               COUNT(*) FILTER (WHERE p.outcome IN {SCORED} AND {visible_where_sql('p', True)}
                                AND p.direction IN ('bullish','bearish'))
        FROM predictions p WHERE p.id = ANY(:ids)"""), {"ids": ids}).first()
    src = db.execute(text(f"""
        SELECT p.source_type, COUNT(*) FROM predictions p
        WHERE p.id = ANY(:ids) AND p.outcome IN {SCORED} AND {visible_where_sql('p', True)}
        GROUP BY 1 ORDER BY 2 DESC"""), {"ids": ids}).fetchall()
    return [f"B listed calls {len(ids)}; in table {r[0]}; scored {r[1]}; visible on profiles {r[2]}; "
            f"visible on boards {r[3]}; visible directional {r[4]}",
            f"  visible by source: {dict(src)}"]


def _iso(d):
    return d.isoformat()[:10] if hasattr(d, "isoformat") else (str(d) if d else "")


def part_c(db, cross, out):
    from sqlalchemy import text
    from services import return_display as rd
    from services.call_alpha import call_alpha
    from services.prediction_visibility import visible_where_sql
    # Scope (2026-12-26 rule): every scored, directional call shown on a
    # profile whose ticker has a lasting split-sized jump inside its window,
    # site-wide (not only the files' cross list). Its forecasters are then
    # recomputed in full for the averages.
    tks = [r[0] for r in db.execute(text(f"""
        SELECT DISTINCT UPPER(p.ticker) FROM predictions p
        WHERE p.outcome IN {SCORED} AND p.direction IN ('bullish','bearish')
          AND p.actual_return IS NOT NULL AND p.ticker IS NOT NULL
          AND {visible_where_sql('p', True)}"""))]
    jumps_all = rd._split_jumps(db, tks)
    jt = sorted(t for t in tks if jumps_all.get(t))
    print(f"  C tickers {len(tks)}, with jumps {len(jt)}", flush=True)
    fids = set()
    for i in range(0, len(jt), 500):
        for pid, fid, tk, pd, ed, wd in db.execute(text(f"""
            SELECT p.id, p.forecaster_id, UPPER(p.ticker), p.prediction_date, p.evaluation_date, p.window_days
            FROM predictions p
            WHERE UPPER(p.ticker) = ANY(:t) AND p.outcome IN {SCORED}
              AND p.direction IN ('bullish','bearish') AND p.actual_return IS NOT NULL
              AND {visible_where_sql('p', True)}"""), {"t": jt[i:i + 500]}):
            d0 = rd._as_date(pd)
            d1 = rd._as_date(ed) if ed else (d0 + timedelta(days=wd or 90) if d0 else None)
            if d0 and d1 and any(d0 < d <= d1 for d, _r in jumps_all.get(tk, [])):
                fids.add(fid)
    fids = sorted(f for f in fids if f is not None)
    print(f"  C forecasters with a call across a jump: {len(fids)}", flush=True)
    real_jumps = rd._split_jumps
    moves = []
    changed_calls = []
    t0 = time.time()
    for n, fid in enumerate(fids):
        rows = db.execute(text(f"""
            SELECT p.id, p.ticker, p.direction, p.prediction_date, p.evaluation_date,
                   p.entry_price, p.window_days, p.sp500_return, p.outcome
            FROM predictions p
            WHERE p.forecaster_id = :f AND p.outcome IN {SCORED}
              AND p.direction IN ('bullish','bearish') AND p.actual_return IS NOT NULL
              AND {visible_where_sql('p', False)}"""), {"f": fid}).fetchall()
        items = []
        for r in rows:
            ed = r[4] or (r[3] + timedelta(days=r[6] or 90) if r[3] else None)
            items.append((r[0], r[1], r[2], r[5], r[3], ed, r[6] or 90, r[8]))
        rd._split_jumps = lambda db_, tks: {}
        old = rd.verified_true_returns_batch(db, [i[:7] for i in items])
        rd._split_jumps = real_jumps
        new = rd.verified_true_returns_batch(db, items)

        def agg(vals):
            rets, alphas = [], []
            for r in rows:
                v = vals.get(r[0])
                if v is None:
                    continue
                rets.append(v)
                if r[7] is not None:
                    a = call_alpha(r[2], v, r[7])
                    if a is not None:
                        alphas.append(a)
            return (round(sum(rets) / len(rets), 2) if rets else None,
                    round(sum(alphas) / len(alphas), 2) if alphas else None, len(rets))
        o, w = agg(old), agg(new)
        changed = sum(1 for r in rows if old.get(r[0]) != new.get(r[0]))
        for r, it in zip(rows, items):
            if old.get(r[0]) != new.get(r[0]):
                changed_calls.append((r[0], fid, r[1], r[2], r[8], r[3], it[5], old.get(r[0]), new.get(r[0])))
        moves.append({"fid": fid, "calls": len(rows), "changed_calls": changed,
                      "old_avg_return": o[0], "new_avg_return": w[0],
                      "old_alpha": o[1], "new_alpha": w[1], "old_n": o[2], "new_n": w[2]})
        if n % 200 == 0:
            print(f"  C {n}/{len(fids)} forecasters, {time.time() - t0:.0f}s", flush=True)
    names = dict(db.execute(text("SELECT id, name FROM forecasters WHERE id = ANY(:f)"), {"f": fids}).fetchall())
    for m in moves:
        m["name"] = names.get(m["fid"], "")
        m["d_alpha"] = (None if m["old_alpha"] is None or m["new_alpha"] is None
                        else round(m["new_alpha"] - m["old_alpha"], 2))
        m["d_return"] = (None if m["old_avg_return"] is None or m["new_avg_return"] is None
                         else round(m["new_avg_return"] - m["old_avg_return"], 2))
    with open(os.path.join(out, "c_forecaster_moves.csv"), "w", newline="") as f:
        cols = ["fid", "name", "calls", "changed_calls", "old_n", "new_n", "old_avg_return",
                "new_avg_return", "d_return", "old_alpha", "new_alpha", "d_alpha"]
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(moves, key=lambda m: -abs(m["d_alpha"] or 0)))

    with open(os.path.join(out, "c_changed_calls.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["id", "fid", "ticker", "direction", "outcome", "prediction_date", "evaluation_date",
                    "old_shown", "new_shown"])
        for c in sorted(changed_calls):
            w.writerow([c[0], c[1], c[2], c[3], c[4], _iso(c[5]), _iso(c[6]),
                        "" if c[7] is None else c[7], "" if c[8] is None else c[8]])
    lines = [f"C changed calls {len(changed_calls)} (to dash {sum(1 for c in changed_calls if c[8] is None)}, "
             f"from dash {sum(1 for c in changed_calls if c[7] is None)})",
             f"C failed jump queries (old rule used, numbers NOT valid if > 0): {rd._JUMP_FAILURES}; "
             f"tickers with jumps loaded {len(rd._JUMP_CACHE)}",
             f"C forecasters with a scored call across a jump (site-wide): {len(fids)}; "
             f"with any call whose shown return changes: {sum(1 for m in moves if m['changed_calls'])}"]
    big = sorted([m for m in moves if m["d_alpha"] is not None], key=lambda m: -abs(m["d_alpha"]))[:15]
    lines.append("  largest alpha moves (name, id, calls, old -> new alpha, old -> new avg return):")
    for m in big:
        lines.append(f"    {m['name']} ({m['fid']}), {m['calls']}: {m['old_alpha']} -> {m['new_alpha']}, "
                     f"{m['old_avg_return']} -> {m['new_avg_return']}")
    lines.append(f"  |alpha move| >= 1 pt: {sum(1 for m in moves if abs(m['d_alpha'] or 0) >= 1)}; "
                 f">= 5 pt: {sum(1 for m in moves if abs(m['d_alpha'] or 0) >= 5)}")
    try:
        from routers import leaderboard as lb
        board = lb._build_alpha_leaderboard(db, limit=100) or []
        mv = {m["fid"]: m for m in moves}
        hit = []
        for pos, row in enumerate(board, 1):
            fid = row.get("id") or row.get("forecaster_id")
            m = mv.get(fid)
            if m and m["d_return"]:
                hit.append(f"#{pos} {m['name']} avg return {m['old_avg_return']} -> {m['new_avg_return']}")
        lines.append(f"  live alpha board top {len(board)}: order unchanged by PR 248; rows whose avg return "
                     f"changes: {len(hit)}")
        lines += ["    " + h for h in hit[:25]]
        db.rollback()
    except Exception as e:  # report, don't stop: parts A, B, D still count
        lines.append(f"  live alpha board: could not build ({type(e).__name__}: {str(e)[:120]})")
        db.rollback()
    return lines


def part_d(db, cross, out):
    from sqlalchemy import text
    from routers import leaderboard as lb
    from services.alpha_rank import ALPHA_TABLE, ALPHA_WINDOW_DAYS, ALPHA_MIN_CALLS, shrunk_alpha_score
    built = lb._leaderboard_filter_clauses(db, scored_only=False)
    where, params, _ = built
    where = list(where) + ["p.direction = 'bullish'", "a.window_close <= CURRENT_DATE",
                           f"a.window_close > CURRENT_DATE - {int(ALPHA_WINDOW_DAYS)}"]
    rows = db.execute(text(f"""
        SELECT p.forecaster_id, a.prediction_id, a.alpha_13w, a.entry_date, a.window_close
        FROM {ALPHA_TABLE} a JOIN predictions p ON p.id = a.prediction_id
        WHERE {" AND ".join(where)}"""), params).fetchall()
    all_listed = db.execute(text(f"""
        SELECT a.prediction_id, a.entry_date, a.window_close, p.forecaster_id
        FROM {ALPHA_TABLE} a JOIN predictions p ON p.id = a.prediction_id
        WHERE a.prediction_id = ANY(:ids)"""), {"ids": sorted(cross)}).fetchall()

    def inside(pid, e, w):
        return any(e and w and e < bd <= w for bd in cross.get(pid, []))
    bad_all = {r[0] for r in all_listed if inside(r[0], r[1], r[2])}
    bad_board = {r[1] for r in rows if r[1] in cross and inside(r[1], r[3], r[4])}

    def rank(skip):
        g = defaultdict(list)
        for fid, pid, a, _e, _w in rows:
            if pid in skip or a is None:
                continue
            g[fid].append(float(a))
        sc = [(shrunk_alpha_score(sum(v) / len(v), len(v)), len(v), -fid, fid)
              for fid, v in g.items() if len(v) >= ALPHA_MIN_CALLS]
        sc.sort(reverse=True)
        return [x[3] for x in sc]
    before, after = rank(set()), rank(bad_board)
    live = []
    try:
        live = [r.get("id") or r.get("forecaster_id") for r in (lb._build_alpha_leaderboard(db, limit=100) or [])]
    except Exception:
        pass
    db.rollback()  # the board code may have swallowed a failed statement
    fids = set(before[:100]) | set(after[:100])
    names = dict(db.execute(text("SELECT id, name FROM forecasters WHERE id = ANY(:f)"),
                            {"f": sorted(fids)}).fetchall()) if fids else {}
    lines = [f"D 13-week rows of listed calls with the jump inside their window: {len(bad_all)} "
             f"(of {len(all_listed)} listed rows in the table); in the alpha board's rows: {len(bad_board)} "
             f"of {len(rows)}; forecasters touched {len({r[0] for r in rows if r[1] in bad_board})}",
             f"  replica vs live top 100: same names {len(set(before[:100]) & set(live))} of {len(live)}; "
             f"same order in top 20: {before[:20] == live[:20]}"]
    for k in (20, 100):
        enter = [names.get(f, f) for f in after[:k] if f not in before[:k]]
        leave = [names.get(f, f) for f in before[:k] if f not in after[:k]]
        lines.append(f"  without those rows, top {k}: enter {enter}; leave {leave}")
    try:
        from services.whole_record import whole_records
        recs = whole_records(db)
        touched = Counter(r[3] for r in all_listed if r[0] in bad_all)
        proven = [(names.get(f) or f, n) for f, n in touched.items()
                  if (recs.get(f) or {}).get("record") == "proven"]
        lines.append(f"  proven records holding such 13-week rows: {len(proven)} {sorted(proven, key=lambda x: -x[1])[:15]}")
    except Exception as e:
        lines.append(f"  proven check: could not run ({type(e).__name__}: {str(e)[:120]})")
        db.rollback()
    with open(os.path.join(out, "d_13w_rows.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["prediction_id", "on_board_rows"])
        for pid in sorted(bad_all):
            w.writerow([pid, int(pid in bad_board)])
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--cross", required=True)
    ap.add_argument("--files-only", action="store_true")
    ap.add_argument("--check-connection", action="store_true")
    ap.add_argument("--extra-id", type=int, action="append", default=[])
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    cross = read_cross(a.cross)
    print(f"cross file: {len(cross)} calls", flush=True)
    if a.files_only:
        print("files only: stop")
        return
    db = session()
    print("connected, read only", flush=True)
    if a.check_connection:
        return
    started = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    lines = [f"split_return_impact_readonly {started} (tool-run, read only)"]
    for name, fn in (("A", lambda: part_a(db, a.extra_id, a.out)), ("B", lambda: part_b(db, cross)),
                     ("C", lambda: part_c(db, cross, a.out)), ("D", lambda: part_d(db, cross, a.out))):
        t = time.time()
        db.rollback()  # each part starts clean (read only: nothing to lose)
        try:
            got = fn()
        except Exception as e:
            db.rollback()
            got = [f"{name} FAILED: {type(e).__name__}: {str(e)[:200]}"]
        lines += got
        lines.append(f"  ({name} took {time.time() - t:.0f}s)")
        print("\n".join(got), flush=True)
    db.rollback()
    txt = "\n".join(lines) + "\n"
    open(os.path.join(a.out, "summary.txt"), "w").write(txt)
    print("done")


if __name__ == "__main__":
    main()
