#!/usr/bin/env python3
"""Why do some shown calls carry a verdict their own return contradicts? (12-27)

READ ONLY. Found by the 27 Dec "how much shown data is still wrong" sample:
TSLA 785514 bullish, return -7.4%, shown HIT; CPB 785496 bearish, price +9.9%,
shown HIT; APT 633984 bearish, its return reaches the target, shown NEAR.

The outcome is stored when the call is scored, while the return a visitor sees
is recomputed from today's price_bars on every request
(services.return_display). A later change of bars, entry, dates or direction
can therefore leave the two disagreeing without anything scoring the row again.

Part A, for the named ids: every stored scoring field, the evaluation_summary
the scorer wrote (it carries the prices it used), and the stored closes of the
ticker around the call date and the exit date.
Part B, over shown scored rows (v2, after the PC pre-check of v1):
  B1 every shown scored row: the verdict rebuilt by the live rule from the
     row's OWN stored entry, return, target and window
     (services.verdict_rule.replay_from_stored; covers neutral bands, near and
     target rows) against the stored outcome.
  B2 a fixed sample per source (first rows by md5 of the id) plus every B1
     mismatch: the return a VISITOR sees (services.return_display.
     verified_true_returns_batch, the detail page's own function), and the
     verdict rebuilt from that shown return, against the stored outcome.
Counts by source and by stored->rebuilt outcome, up to 25 ids each. A failed
visibility-filter import stops the run (v1 only warned).

Usage (from backend/):
  railway run --service Postgres -- bash -c 'export DATABASE_URL="$DATABASE_PUBLIC_URL"; exec python3 \\
      scripts/stale_verdict_read_2026_12_27.py read --ids 785514,785496,633984 --out OUT [--max-minutes 15]'
The address is taken from DATABASE_URL in the environment only, never printed.
Every statement runs inside a READ ONLY transaction.
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

SCRIPT_VERSION = "stale_verdict_read_2026_12_27 v2"
FIELDS = ("id", "ticker", "direction", "outcome", "entry_price", "target_price", "prediction_date",
          "evaluation_date", "evaluated_at", "window_days", "actual_return", "alpha", "source_type",
          "evaluation_deferred", "evaluation_deferred_reason", "created_at", "evaluation_summary")
SAMPLE = 25
PER_SOURCE = 2000       # B2 rows per source
MISMATCH_CAP = 5000     # B1 mismatches added to B2
BATCH = 500


def _j(v):
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if hasattr(v, "is_finite"):
        return float(v)
    return v


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


def _connect(max_minutes):
    import psycopg2
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set in the environment")
    conn = psycopg2.connect(url)
    conn.set_session(readonly=True, autocommit=False)
    cur = conn.cursor()
    cur.execute("SET statement_timeout = %s", (int(max_minutes * 60 * 1000 / 3),))
    cur.execute("SHOW transaction_read_only")
    if cur.fetchone()[0] != "on":
        sys.exit("session is not read-only; stopping")
    return conn, cur


def _shown_sql():
    try:
        from routers._prediction_filters import hedged_filter_sql
    except Exception as e:
        sys.exit(f"visibility filter not loaded ({e}); stopping")
    return "TRUE" + hedged_filter_sql("p", include_alt_sources=True)


def _session(max_minutes):
    """SQLAlchemy session for services.return_display, read-only from the
    first statement (default_transaction_read_only)."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    url = os.environ["DATABASE_URL"]
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]   # same driver as the first session
    ms = int(max_minutes * 60 * 1000 / 3)
    eng = create_engine(url, connect_args={"options": f"-c default_transaction_read_only=on -c statement_timeout={ms}"})
    db = Session(eng)
    if db.execute(text("SHOW transaction_read_only")).scalar() != "on":
        sys.exit("second session is not read-only; stopping")
    return db, eng


def _replay(direction, entry, ret, target, window):
    from services.verdict_rule import replay_from_stored
    try:
        if entry is None or float(entry) <= 0 or ret is None:
            return None
        return replay_from_stored(direction, float(entry), float(ret),
                                  float(target) if target is not None else None, window)
    except Exception:
        return None


def _shown(db, rows):
    """{id: shown return or None} with the detail page's own function."""
    from services.return_display import verified_true_returns_batch

    def d(v):
        return dt.date.fromisoformat(v[:10]) if isinstance(v, str) else v
    out = {}
    for i in range(0, len(rows), BATCH):
        chunk = rows[i:i + BATCH]
        out.update(verified_true_returns_batch(db, [
            (r["id"], r["ticker"], r["direction"], r["entry_price"], d(r["prediction_date"]),
             d(r["evaluation_date"]), r["window_days"], r["outcome"]) for r in chunk]))
        db.rollback()
    return out


def part_a(cur, ids):
    cur.execute(f"SELECT {', '.join(FIELDS)} FROM predictions WHERE id = ANY(%s) ORDER BY id", (ids,))
    rows = [{k: _j(v) for k, v in zip(FIELDS, r)} for r in cur.fetchall()]
    for r in rows:
        bars = {}
        for label, day in (("call", r["prediction_date"]), ("exit", r["evaluation_date"])):
            if not day:
                bars[label] = []
                continue
            cur.execute("SELECT bar_date, close FROM price_bars WHERE UPPER(ticker) = UPPER(%s) "
                        "AND bar_date BETWEEN %s::date - 5 AND %s::date + 5 ORDER BY bar_date",
                        (r["ticker"], day, day))
            bars[label] = [[_j(a), _j(b)] for a, b in cur.fetchall()]
        r["closes"] = bars
        r["stored_replay"] = _replay(r["direction"], r["entry_price"], r["actual_return"],
                                     r["target_price"], r["window_days"])
    missing = sorted(set(ids) - {r["id"] for r in rows})
    return rows, missing


B_COLS = ("id", "src", "outcome", "direction", "entry_price", "actual_return", "target_price",
          "window_days", "ticker", "prediction_date", "evaluation_date")


def _bump(counts, samples, key, item):
    counts[key] = counts.get(key, 0) + 1
    lst = samples.setdefault(key, [])
    if len(lst) < SAMPLE:
        lst.append(item)


def part_b(cur, db, deadline):
    vis = _shown_sql()
    cur.execute(f"""
        SELECT p.id, COALESCE(p.source_type, '?'), p.outcome, p.direction, p.entry_price, p.actual_return,
               p.target_price, p.window_days, p.ticker, p.prediction_date, p.evaluation_date
        FROM predictions p
        WHERE p.outcome IN ('hit', 'near', 'miss')
          AND COALESCE(p.evaluation_deferred, FALSE) = FALSE AND ({vis})
        ORDER BY p.id""")
    rows = [dict(zip(B_COLS, r)) for r in cur.fetchall()]
    scored = {}
    b1, b1s, no_replay = {}, {}, {}
    mism = []
    for r in rows:
        scored[r["src"]] = scored.get(r["src"], 0) + 1
        rep = _replay(r["direction"], r["entry_price"], r["actual_return"], r["target_price"], r["window_days"])
        if rep is None:
            no_replay[r["src"]] = no_replay.get(r["src"], 0) + 1
        elif rep != r["outcome"]:
            _bump(b1, b1s, f"{r['src']}|{r['outcome']}->{rep}",
                  [r["id"], r["direction"], _j(r["actual_return"]), _j(r["target_price"])])
            mism.append(r)
    by_src = {}
    for r in sorted(rows, key=lambda x: hashlib.md5(str(x["id"]).encode()).hexdigest()):
        lst = by_src.setdefault(r["src"], [])
        if len(lst) < PER_SOURCE:
            lst.append(r)
    pick = {r["id"]: r for lst in by_src.values() for r in lst}
    for r in mism[:MISMATCH_CAP]:
        pick[r["id"]] = r
    todo = sorted(pick.values(), key=lambda x: x["id"])
    shown, partial = {}, False
    for i in range(0, len(todo), BATCH * 4):
        if dt.datetime.utcnow() > deadline:
            partial = True
            break
        shown.update(_shown(db, todo[i:i + BATCH * 4]))
    sampled_ids = {r["id"] for lst in by_src.values() for r in lst}
    b2, b2s, b2_n, b2_none, moved = {}, {}, {}, {}, {}
    for r in todo:
        if r["id"] not in shown:
            continue
        in_sample = r["id"] in sampled_ids
        if in_sample:
            b2_n[r["src"]] = b2_n.get(r["src"], 0) + 1
        sv = shown[r["id"]]
        if sv is None:
            if in_sample:
                b2_none[r["src"]] = b2_none.get(r["src"], 0) + 1
            continue
        if in_sample and r["actual_return"] is not None and abs(float(sv) - float(r["actual_return"])) > 1.0:
            moved[r["src"]] = moved.get(r["src"], 0) + 1
        rep = _replay(r["direction"], r["entry_price"], sv, r["target_price"], r["window_days"])
        if rep is not None and rep != r["outcome"]:
            tag = "sample" if in_sample else "b1_only"
            _bump(b2, b2s, f"{tag}|{r['src']}|{r['outcome']}->{rep}",
                  [r["id"], r["direction"], _j(r["actual_return"]), float(sv), _j(r["target_price"])])
    return {"scored_shown_by_source": scored,
            "b1_stored_replay_mismatch": b1, "b1_samples": b1s, "b1_no_replay": no_replay,
            "b2_sample_size_by_source": b2_n, "b2_no_shown_return": b2_none,
            "b2_shown_vs_stored_return_over_1pt": moved,
            "b2_shown_replay_mismatch": b2, "b2_samples": b2s,
            "b2_rows_checked": len(shown), "b2_partial": partial}


def read(ids, out, max_minutes):
    os.makedirs(out, exist_ok=True)
    started = dt.datetime.utcnow()
    deadline = started + dt.timedelta(minutes=max_minutes * 0.8)
    conn, cur = _connect(max_minutes)
    db, eng = _session(max_minutes)
    try:
        rows, missing = part_a(cur, ids)
        sh = _shown(db, rows)
        for r in rows:
            r["shown_return"] = sh.get(r["id"])
            r["shown_replay"] = _replay(r["direction"], r["entry_price"], r["shown_return"],
                                        r["target_price"], r["window_days"])
        with open(os.path.join(out, "part_a.json"), "w") as fh:
            json.dump({"script": SCRIPT_VERSION, "rows": rows, "missing": missing}, fh, indent=1)
        b = part_b(cur, db, deadline)
        with open(os.path.join(out, "part_b.json"), "w") as fh:
            json.dump({"script": SCRIPT_VERSION, **b}, fh, indent=1)
        with open(os.path.join(out, "part_b_counts.csv"), "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["check", "key", "rows"])
            for name in ("scored_shown_by_source", "b1_stored_replay_mismatch", "b1_no_replay",
                         "b2_sample_size_by_source", "b2_no_shown_return",
                         "b2_shown_vs_stored_return_over_1pt", "b2_shown_replay_mismatch"):
                for k, n in sorted(b[name].items()):
                    w.writerow([name, k, n])
    finally:
        conn.rollback()
        conn.close()
        db.rollback()
        db.close()
        eng.dispose()
    res = {"script": SCRIPT_VERSION, "started": started.isoformat() + "Z",
           "seconds": round((dt.datetime.utcnow() - started).total_seconds(), 1),
           "part_a_rows": len(rows), "missing": missing,
           "part_a": {r["id"]: [r["outcome"], r["stored_replay"], r["shown_return"], r["shown_replay"]] for r in rows},
           "b1_stored_replay_mismatch": b["b1_stored_replay_mismatch"],
           "b2_sample_size_by_source": b["b2_sample_size_by_source"],
           "b2_shown_replay_mismatch": b["b2_shown_replay_mismatch"], "b2_partial": b["b2_partial"],
           "files": {f: _sha(os.path.join(out, f)) for f in ("part_a.json", "part_b.json", "part_b_counts.csv")}}
    json.dump(res, open(os.path.join(out, "result.json"), "w"), indent=1)
    return res


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="mode", required=True)
    r = sub.add_parser("read")
    r.add_argument("--ids", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--max-minutes", type=float, default=15)
    a = ap.parse_args()
    ids = [int(x) for x in a.ids.split(",") if x.strip()]
    if not ids or len(ids) > 50:
        sys.exit("give 1 to 50 ids")
    print(json.dumps(read(ids, os.path.expanduser(a.out), a.max_minutes), indent=1))


if __name__ == "__main__":
    main()
