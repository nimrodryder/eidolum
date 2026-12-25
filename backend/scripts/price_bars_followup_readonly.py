"""READ-ONLY follow-up to the 25 Dec 2026 price_bars repair (#215).

Two open groups the repair left alone on purpose:

A. Scored calls the old (shifted) bars did not reproduce
   (rescore_plan.csv kind held_not_reproduced, plus held_hand_check and
   held_ticker). For each: which price could have produced the stored return
   (a stored close on another day or source, or none, which points to a quote
   taken from outside our table), whether it was scored before that day's close,
   and what the corrected table would give.

B. Tickers held because the feed's scale differs from ours (splits since the
   bar date). For each, a DATE-ONLY relabel plan: keep our own stored close (our
   scale), move it from the day it was filed to the trading day it belongs to,
   found by the ticker's constant feed/stored ratio. Weekend rows that went to
   price_bars_excluded are matched the same way.

Writes nothing to the database: one READ ONLY transaction, 60 s per statement.
Output: OUT/a_calls.csv, OUT/b_relabel.csv, OUT/b_calls.csv, OUT/summary.txt.

    python3 scripts/price_bars_followup_readonly.py PLAN_DIR --grouped GDIR --out OUT
        [--stage-a ~/wallst-fix/run5/backup_20261223T120003Z.json.gz] [--files-only]

Every input file is read and checked before the first database query;
--files-only stops there and never connects.
"""
import argparse
import csv
import gzip
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

import psycopg2
import psycopg2.extras

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from services.price_bars_check import is_trading_day  # noqa: E402

PAGE_TICKERS = {"NVDA", "MU", "GOOGL", "AVGO", "AMD", "MSFT", "TSLA", "ORCL", "META", "AMZN", "PLTR"}
WIN0, WIN1 = date(2026, 11, 17), date(2026, 12, 24)
MATCH_TOL = 0.001  # 0.1 %


def _d(x):
    if x is None:
        return None
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    return date.fromisoformat(str(x)[:10])


def _f(x):
    try:
        return None if x in (None, "") else float(x)
    except (TypeError, ValueError):
        return None


def load_grouped(gdir):
    out = {}
    closed = []
    for name in sorted(os.listdir(gdir)):
        if not (name.startswith("grouped_") and name.endswith(".json.gz")):
            continue
        day = date.fromisoformat(name[len("grouped_"):-len(".json.gz")])
        with gzip.open(os.path.join(gdir, name), "rt") as f:
            payload = json.load(f)
        if "results" not in payload:
            # A market holiday (e.g. Thanksgiving) comes back as a valid empty
            # answer: status OK, resultsCount 0, no "results" key. Skip it as a
            # closed day; anything else is still an unknown format.
            if payload.get("status") == "OK" and payload.get("resultsCount") == 0:
                closed.append(day)
                continue
            raise SystemExit(f"unknown grouped format in {name}: keys {sorted(payload)[:5]}")
        out[day] = {r["T"]: float(r["c"]) for r in (payload.get("results") or []) if r.get("c") is not None}
    if not out:
        raise SystemExit(f"no grouped_*.json.gz files in {gdir}")
    print(f"grouped: {len(out)} trading days loaded, {len(closed)} closed days skipped: "
          f"{', '.join(d.isoformat() for d in closed) or 'none'}", flush=True)
    return out


def stage_a_ids(path):
    """ids in the Wall St stage A backup; tolerant of its layout, but loud."""
    if not path:
        return None
    with gzip.open(path, "rt") as f:
        data = json.load(f)
    rows = data.get("predictions") if isinstance(data, dict) else data
    if rows is None and isinstance(data, dict):
        rows = next((v for v in data.values() if isinstance(v, list) and v and isinstance(v[0], dict)), None)
    if not rows or not isinstance(rows[0], dict) or "id" not in rows[0]:
        raise SystemExit(f"stage A backup layout not understood: {path}")
    return {int(r["id"]) for r in rows}


def implied_exit(entry, ret, direction):
    if not entry or ret is None:
        return None
    sgn = -1 if direction == "bearish" else 1
    x = entry * (1 + sgn * ret / 100.0)
    return x if x > 0 else None


def _need_cols(path, rows_iter_header, cols):
    missing = [c for c in cols if c not in (rows_iter_header or [])]
    if missing:
        raise SystemExit(f"{path}: missing columns {missing} (has {rows_iter_header})")


def load_files(a):
    """Read and check every input file before any database contact."""
    p = os.path.join(a.plan_dir, "rescore_plan.csv")
    rd = csv.DictReader(open(p))
    _need_cols(p, rd.fieldnames, ["id", "ticker", "kind", "old_outcome", "old_return", "new_outcome", "new_return"])
    resc = [r for r in rd if r["kind"] in ("held_not_reproduced", "held_hand_check", "held_ticker")]
    for r in resc:
        int(r["id"])
    p = os.path.join(a.plan_dir, "held_bars.csv")
    rd = csv.DictReader(open(p))
    _need_cols(p, rd.fieldnames, ["ticker"])
    held_t = sorted({r["ticker"] for r in rd})
    grouped = load_grouped(a.grouped)
    sa = stage_a_ids(a.stage_a)

    # the old (pre-fix) values of rows the repair changed. Inserts carry
    # old = null (there was no row before): nothing to compare, skip them.
    tks = {r["ticker"].upper() for r in resc}
    p = os.path.join(a.plan_dir, "bars_plan.csv")
    rd = csv.DictReader(open(p))
    _need_cols(p, rd.fieldnames, ["action", "ticker", "bar_date", "old", "new"])
    old_bars = defaultdict(list)
    n_by_action = Counter()
    for row in rd:
        n_by_action[row["action"]] += 1
        o = json.loads(row["old"]) if row.get("old") else None
        if row["action"] == "insert":
            if o is not None:
                raise SystemExit(f"{p}: insert row with old values: {row}")
            continue
        if not (isinstance(o, list) and len(o) >= 6 and o[3] is not None):
            raise SystemExit(f"{p}: {row['action']} row without old values: {row}")
        if row["ticker"].upper() in tks:
            old_bars[row["ticker"].upper()].append((date.fromisoformat(row["bar_date"]), float(o[3]), f"old:{o[5]}"))
    print(f"files: rescore held {len(resc)} ({dict(Counter(r['kind'] for r in resc))}), held tickers {len(held_t)}, "
          f"bars_plan {dict(n_by_action)}, old bars on held-call tickers {sum(map(len, old_bars.values()))}, "
          f"stage A ids {len(sa) if sa is not None else 'not given'}", flush=True)
    return resc, held_t, grouped, sa, old_bars


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan_dir")
    ap.add_argument("--grouped", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--stage-a")
    ap.add_argument("--files-only", action="store_true",
                    help="read and check every input file, then stop before connecting to the database")
    a = ap.parse_args()

    resc, held_t, grouped, sa, old_bars = load_files(a)
    if a.files_only:
        print("files-only: all input files read and checked; no database connection made.", flush=True)
        return
    os.makedirs(a.out, exist_ok=True)

    con = psycopg2.connect(os.environ["DATABASE_URL"])
    con.set_session(readonly=True)
    cur = con.cursor(cursor_factory=psycopg2.extras.DictCursor)
    cur.execute("SET statement_timeout = '60s'")

    # ---------------------------------------------------------------- A
    ids = [int(r["id"]) for r in resc]
    cur.execute("""SELECT id, UPPER(ticker) tk, direction, outcome, actual_return, entry_price,
                          prediction_date, evaluation_date, evaluated_at, source_type, forecaster_id
                     FROM predictions WHERE id = ANY(%s)""", (ids,))
    live = {r["id"]: r for r in cur.fetchall()}
    tks = sorted({r["ticker"] for r in resc})
    cur.execute("""SELECT UPPER(ticker) tk, bar_date, close, source, 'price_bars' tbl FROM price_bars
                    WHERE UPPER(ticker) = ANY(%s) AND bar_date BETWEEN %s AND %s
                   UNION ALL
                   SELECT UPPER(ticker), bar_date, close, source, 'excluded' FROM price_bars_excluded
                    WHERE UPPER(ticker) = ANY(%s) AND bar_date BETWEEN %s AND %s""",
                (tks, WIN0 - timedelta(days=15), WIN1 + timedelta(days=5),
                 tks, WIN0 - timedelta(days=15), WIN1 + timedelta(days=5)))
    closes = defaultdict(list)
    for r in cur.fetchall():
        closes[r["tk"]].append((r["bar_date"], float(r["close"]), f"{r['tbl']}:{r['source']}"))

    a_rows = []
    for r in resc:
        p = live.get(int(r["id"]))
        if p is None:
            a_rows.append({"id": r["id"], "ticker": r["ticker"], "kind": r["kind"], "class": "row gone"})
            continue
        ed = _d(p["evaluation_date"])
        ret, entry = _f(p["actual_return"]), _f(p["entry_price"])
        ix = implied_exit(entry, ret, p["direction"])
        match = None
        if ix and ed:
            cands = [c for c in closes[p["tk"]] + old_bars[p["tk"]] if abs((c[0] - ed).days) <= 10]
            hits = [c for c in cands if abs(c[1] - ix) / ix <= MATCH_TOL]
            if hits:
                match = min(hits, key=lambda c: (abs((c[0] - ed).days), c[2]))
        ev = p["evaluated_at"]
        if ev is not None and getattr(ev, "tzinfo", None) is not None:
            ev = ev.astimezone(timezone.utc).replace(tzinfo=None)
        before_close = bool(ev and ed and ev < datetime(ed.year, ed.month, ed.day, 21, 0))
        if r["kind"] != "held_not_reproduced":
            cls = r["kind"]
        elif ix is None:
            cls = "no implied exit (capped or missing)"
        elif match is None:
            cls = "no stored close matches (quote from outside the table?)"
        elif match[0] == ed:
            cls = f"matches {match[2]} on the exit day"
        else:
            cls = f"matches {match[2]} on another day"
        a_rows.append({
            "id": p["id"], "ticker": p["tk"], "source_type": p["source_type"], "forecaster_id": p["forecaster_id"],
            "kind": r["kind"], "class": cls, "outcome_now": p["outcome"], "return_now": ret,
            "outcome_fixed_table": r.get("new_outcome"), "return_fixed_table": r.get("new_return"),
            "entry": entry, "implied_exit": round(ix, 4) if ix else None,
            "match_date": match[0] if match else None, "match_close": match[1] if match else None,
            "evaluation_date": ed, "evaluated_at": ev, "scored_before_close": before_close,
            "in_stage_a": (p["id"] in sa) if sa is not None else None,
            "page_ticker": p["tk"] in PAGE_TICKERS,
            "changed_since_plan": (p["outcome"] != r.get("old_outcome")) or
                                  (r.get("old_return") not in (None, "") and ret is not None and abs(ret - float(r["old_return"])) > 0.01),
        })
    with open(os.path.join(a.out, "a_calls.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=sorted({k for x in a_rows for k in x}))
        w.writeheader()
        w.writerows(a_rows)

    # ---------------------------------------------------------------- B
    cur.execute("""SELECT UPPER(ticker) tk, bar_date, close, 'price_bars' tbl FROM price_bars
                    WHERE UPPER(ticker) = ANY(%s) AND bar_date BETWEEN %s AND %s
                   UNION ALL
                   SELECT UPPER(ticker), bar_date, close, 'excluded' FROM price_bars_excluded
                    WHERE UPPER(ticker) = ANY(%s) AND bar_date BETWEEN %s AND %s""",
                (held_t, WIN0, WIN1 + timedelta(days=1), held_t, WIN0, WIN1 + timedelta(days=1)))
    st = defaultdict(list)
    for r in cur.fetchall():
        st[r["tk"]].append((r["bar_date"], float(r["close"]), r["tbl"]))

    days = sorted(grouped)
    b_rows, b_stats = [], Counter()
    for t in held_t:
        feed = {d: grouped[d][t] for d in days if t in grouped[d]}
        rows = sorted(st.get(t, []))
        # candidate pairs: stored row on D vs feed on the trading day it can hold (D or 1-3 days back)
        ratios = []
        for d, c, _ in rows:
            for k in range(0, 4):
                f = d - timedelta(days=k)
                if f in feed and feed[f] > 0:
                    ratios.append(round(c / feed[f], 4))
        if not ratios:
            b_stats["no feed pairs"] += 1
            continue
        # a split inside the window gives two scales: accept the two most
        # common ratios, each seen at least 3 times
        modes = [k for k, n in Counter(ratios).most_common(2) if n >= 3] or [Counter(ratios).most_common(1)[0][0]]
        k_mode = modes[0]
        taken = {}
        for d, c, tbl in rows:
            to = None
            for k in range(0, 4):
                f = d - timedelta(days=k)
                if f in feed and feed[f] > 0 and any(abs(c / feed[f] - km) <= max(0.0005, km * MATCH_TOL) for km in modes):
                    to = f
                    break
            if to is None:
                b_rows.append({"ticker": t, "from": d, "to": None, "close": c, "table": tbl, "ratio": "/".join(str(m) for m in modes),
                               "action": "no match: leave"})
                b_stats["rows no match"] += 1
                continue
            if to in taken and taken[to] != d:
                b_rows.append({"ticker": t, "from": d, "to": to, "close": c, "table": tbl, "ratio": "/".join(str(m) for m in modes),
                               "action": "conflict: leave"})
                b_stats["rows conflict"] += 1
                continue
            taken[to] = d
            act = "keep" if to == d and tbl == "price_bars" else ("restore from excluded" if tbl == "excluded" else "move date")
            b_rows.append({"ticker": t, "from": d, "to": to, "close": c, "table": tbl, "ratio": "/".join(str(m) for m in modes), "action": act})
            b_stats[f"rows {act}"] += 1
        b_stats["tickers"] += 1
    with open(os.path.join(a.out, "b_relabel.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["ticker", "from", "to", "close", "table", "ratio", "action"])
        w.writeheader()
        w.writerows(b_rows)

    cur.execute("""SELECT id, UPPER(ticker) tk, outcome, actual_return, prediction_date, evaluation_date, source_type
                     FROM predictions
                    WHERE UPPER(ticker) = ANY(%s)
                      AND ((evaluation_date::date BETWEEN %s AND %s) OR (prediction_date::date BETWEEN %s AND %s))""",
                (held_t, WIN0 - timedelta(days=6), WIN1 + timedelta(days=6), WIN0 - timedelta(days=6), WIN1 + timedelta(days=6)))
    b_calls = [dict(r) for r in cur.fetchall()]
    with open(os.path.join(a.out, "b_calls.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "tk", "outcome", "actual_return", "prediction_date", "evaluation_date", "source_type"])
        w.writeheader()
        w.writerows(b_calls)
    con.rollback()
    con.close()

    # ---------------------------------------------------------------- summary
    gone = [x for x in a_rows if x["class"] == "row gone"]
    A = [x for x in a_rows if x.get("kind") == "held_not_reproduced" and x["class"] != "row gone"]
    lines = [f"READ-ONLY follow-up, {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}, plan dir {a.plan_dir}", "",
             f"A. calls held by the repair: {len(a_rows)} ({dict(Counter(x.get('kind') for x in a_rows))})",
             f" rows no longer in predictions: {len(gone)} {[x['id'] for x in gone][:20]}",
             f" not reproduced: {len(A)} by class {dict(Counter(x['class'] for x in A))}",
             f" by source_type {dict(Counter(x['source_type'] for x in A))}",
             f" scored before that day's close: {sum(1 for x in A if x['scored_before_close'])}",
             f" in Wall St stage A backup: {sum(1 for x in A if x['in_stage_a']) if sa is not None else 'not checked'}",
             f" on the 11 company-page tickers: {sum(1 for x in A if x['page_ticker'])} "
             f"{dict(Counter(x['ticker'] for x in A if x['page_ticker']))}",
             f" changed since the plan: {sum(1 for x in A if x['changed_since_plan'])}",
             f" verdict would change on the fixed table: {sum(1 for x in A if x['outcome_fixed_table'] and x['outcome_fixed_table'] != x['outcome_now'])} "
             f"{dict(Counter(str(x['outcome_now']) + '->' + str(x['outcome_fixed_table']) for x in A if x['outcome_fixed_table'] and x['outcome_fixed_table'] != x['outcome_now']))}",
             f" top tickers {Counter(x['ticker'] for x in A).most_common(20)}", "",
             f"B. held tickers: {len(held_t)}; relabel plan {dict(b_stats)}",
             f" calls on held tickers in the window: {len(b_calls)} by outcome {dict(Counter(str(c['outcome']) for c in b_calls))}",
             f" by source_type {dict(Counter(str(c['source_type']) for c in b_calls))}"]
    rq = [r for r in b_rows if r["action"] in ("no match: leave", "conflict: leave")]
    lines.append(f" tickers with any row left: {len({r['ticker'] for r in rq})}")
    if b_rows:
        lines.append(f" two-scale tickers: {len({r['ticker'] for r in b_rows if '/' in str(r['ratio'])})}")
    open(os.path.join(a.out, "summary.txt"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
