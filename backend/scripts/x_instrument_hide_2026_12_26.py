#!/usr/bin/env python3
"""Hide and take off the scores old X calls on a coin, token, future or
commodity that were priced as the stock with the same letters (FET, $H as
Hyatt, $ES as Eversource, GOLD as Barrick).

New X calls are held at insert by services/x_instrument_gate.py (PR 241,
on the PC since 2026-12-26 13:23 UTC). This script applies the SAME rule to
the rows stored before that, so old and new rows end in the same state.

DRY RUN BY DEFAULT: a read-only session, SELECT only, writes files. Nothing
changes without ``--apply``, and ``--apply`` needs Nimrod's typed approval
for this exact plan (skill eidolum-db-change-safely, step 6).

Which rows (decided again from the database on every dry run):
  X rows (source_type x/twitter or verified_by x_scraper), not hidden by
  symbol already, with a stock price stored (entry_price), where
  check_x_instrument(ticker, quote, target, entry_price) says hold.
  Rows with no stored price are only listed (held_no_price.csv), not changed.
  Rows already deferred for another reason are only listed (skipped.csv).

What changes, per row (four columns, nothing else):
  is_ambiguous_symbol        -> TRUE              (hidden everywhere: hedged_filter_sql)
  evaluation_deferred        -> TRUE              (no job scores it again)
  evaluation_deferred_reason -> 'other_instrument' (same label the insert gate writes)
  outcome                    -> 'unresolved'      ONLY for scored rows (off every accuracy count);
                                                  pending/unresolved rows keep their outcome.
Not touched: prices, returns, dates, targets, text, prediction_alpha_13w (its
readers all filter hidden rows), the seal fingerprint columns (record_lock).

HARD MAXIMUM: the plan refuses more than HARD_MAX rows, and --apply needs
--max equal to the plan's row count (the number Nimrod typed).

Usage (on the PC, WSL, from backend/ of a checkout that has
services/x_instrument_gate.py; DATABASE_PUBLIC_URL comes from Railway at run
time and is never printed or saved):

  # 1. dry run (read-only): plan + lists + numbers that move
  railway run --service Postgres -- python3 scripts/x_instrument_hide_2026_12_26.py --out ~/x-instrument-fix/run1
  # 2. apply (his typed approval with the number)
  railway run --service Postgres -- python3 scripts/x_instrument_hide_2026_12_26.py --apply ~/x-instrument-fix/run1 \
      --confirm <plan sha256> --max <rows> --approved-by <id of his message>
  # 3. after-check (read-only): every plan row in its new state, 0 candidates left
  railway run --service Postgres -- python3 scripts/x_instrument_hide_2026_12_26.py --after-check ~/x-instrument-fix/run1
  # 4. undo (dry run first; puts back the old values where a row still holds the applied ones)
  railway run --service Postgres -- python3 scripts/x_instrument_hide_2026_12_26.py --undo ~/x-instrument-fix/run1/backup_<ts>.json.gz \
      [--confirm-undo --approved-by <id>]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import json
import os
import random
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.x_instrument_gate import check_x_instrument, REASON   # noqa: E402
from services import x_instrument_gate as _gate                       # noqa: E402

# The gate passes coin-list tickers (BTC, ETH...) by reading crypto_prices.
# If that import fails the list is silently empty and coin calls would be
# held too (found 2026-12-26 in a test of the PC pack: 213 rows instead of 136).
if len(_gate._COIN_LIST) < 20:
    sys.exit(f"REFUSED: the coin list loaded {len(_gate._COIN_LIST)} symbols; crypto_prices did not import. "
             "Run from a backend/ folder that has crypto_prices.py and its packages (httpx).")

SCRIPT_VERSION = "2026-12-26.1"
FIX = "x-instrument-old-rows"
HARD_MAX = 300
SCORED = ("hit", "near", "miss", "correct", "incorrect")
SEED = 20261226
X_SQL = "(p.source_type IN ('x', 'twitter') OR p.verified_by = 'x_scraper')"
FIELDS = ("is_ambiguous_symbol", "evaluation_deferred", "evaluation_deferred_reason", "outcome")


# ----------------------------------------------------------------- helpers

def connect(readonly: bool):
    import psycopg2
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_PUBLIC_URL / DATABASE_URL not set")
    conn = psycopg2.connect(url)
    conn.set_session(readonly=readonly, autocommit=False)
    conn.cursor().execute("SET statement_timeout = '10min'")
    return conn


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def log(msg):
    print(f"[{now()}] {msg}", flush=True)


def fnum(x):
    return None if x is None else float(x)


def acc(counter):
    """Hit = 1, near = 0.5, miss = 0 (same as the combined Wall St fix)."""
    n = sum(counter[o] for o in SCORED)
    if not n:
        return None, 0
    s = counter["hit"] + counter["correct"] + 0.5 * counter["near"]
    return round(s / n * 100, 1), n


def visible_sql():
    """The site's own visibility rule (every hide flag); no fallback, so a
    checkout without it fails loudly instead of counting hidden rows."""
    from services.prediction_visibility import visible_where_sql
    return visible_where_sql("p")


def candidate_rows(cur):
    cur.execute(f"""
        SELECT p.id, p.ticker, p.forecaster_id, COALESCE(f.name, '') AS forecaster,
               p.prediction_date, p.created_at, p.target_price, p.entry_price, p.outcome,
               COALESCE(p.is_ambiguous_symbol, FALSE) AS is_ambiguous_symbol,
               COALESCE(p.evaluation_deferred, FALSE) AS evaluation_deferred,
               p.evaluation_deferred_reason, p.source_url,
               COALESCE(p.source_verbatim_quote, p.exact_quote, '') AS quote,
               {visible_sql()} AS visible
        FROM predictions p LEFT JOIN forecasters f ON f.id = p.forecaster_id
        WHERE {X_SQL} AND COALESCE(p.is_ambiguous_symbol, FALSE) = FALSE
          AND p.ticker IS NOT NULL
        ORDER BY p.id
    """)
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def classify(rows):
    """-> (plan changes, held without price, skipped, all held)."""
    changes, no_price, skipped = [], [], []
    for r in rows:
        g = check_x_instrument(r["ticker"], r["quote"], fnum(r["target_price"]), fnum(r["entry_price"]))
        if not g.hold:
            continue
        r = dict(r, signals="+".join(g.signals), detail=g.detail)
        if not r["entry_price"]:
            no_price.append(r)
            continue
        if r["evaluation_deferred"] and (r["evaluation_deferred_reason"] or "") not in ("", REASON):
            skipped.append(r)
            continue
        before = {"is_ambiguous_symbol": bool(r["is_ambiguous_symbol"]),
                  "evaluation_deferred": bool(r["evaluation_deferred"]),
                  "evaluation_deferred_reason": r["evaluation_deferred_reason"],
                  "outcome": r["outcome"]}
        after = {"is_ambiguous_symbol": True, "evaluation_deferred": True,
                 "evaluation_deferred_reason": REASON,
                 "outcome": "unresolved" if r["outcome"] in SCORED else r["outcome"]}
        changes.append({"id": r["id"], "ticker": r["ticker"], "forecaster_id": r["forecaster_id"],
                        "visible": bool(r["visible"]), "before": before, "after": after,
                        "signals": r["signals"]})
    return changes, no_price, skipped


CSV_COLS = ["id", "ticker", "forecaster", "prediction_date", "created_at", "entry_price", "target_price",
            "outcome", "visible", "evaluation_deferred_reason", "signals", "detail", "source_url", "quote"]


def write_csv(path, rows):
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_COLS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "quote": (r.get("quote") or "").replace("\n", " ")[:600]})


# ----------------------------------------------------------------- dry run

def dry_run(out):
    os.makedirs(out, exist_ok=True)
    conn = connect(readonly=True)
    cur = conn.cursor()
    rows = candidate_rows(cur)
    by_id = {r["id"]: r for r in rows}
    changes, no_price, skipped = classify(rows)
    if len(changes) > HARD_MAX:
        conn.rollback()
        sys.exit(f"REFUSED: {len(changes)} rows would change, more than the hard maximum {HARD_MAX}. "
                 "Something is off; nothing written.")

    # Numbers that move: visible scored counts of every forecaster touched.
    fids = sorted({c["forecaster_id"] for c in changes if c["forecaster_id"] is not None})
    before_f = defaultdict(Counter)
    if fids:
        cur.execute(f"""SELECT p.forecaster_id, p.outcome, COUNT(*) FROM predictions p
                        WHERE p.forecaster_id = ANY(%s) AND p.outcome IN %s AND {visible_sql()}
                        GROUP BY 1, 2""", (fids, SCORED))
        for fid, o, n in cur.fetchall():
            before_f[fid][o] = n
    cur.execute(f"SELECT COUNT(*) FROM predictions p WHERE p.outcome IN %s AND {visible_sql()}", (SCORED,))
    site_checked_before = cur.fetchone()[0]
    cur.execute(f"SELECT COUNT(*) FROM predictions p WHERE {visible_sql()}")
    site_calls_before = cur.fetchone()[0]
    conn.rollback()
    conn.close()

    after_f = defaultdict(Counter, {fid: Counter(c) for fid, c in before_f.items()})
    for c in changes:
        if c["visible"] and c["before"]["outcome"] in SCORED and c["forecaster_id"] in after_f:
            after_f[c["forecaster_id"]][c["before"]["outcome"]] -= 1
    names = {r["forecaster_id"]: r["forecaster"] for r in rows}
    fx = []
    for fid in fids:
        a0, n0 = acc(before_f[fid])
        a1, n1 = acc(after_f[fid])
        if n0 != n1:
            fx.append({"forecaster_id": fid, "name": names.get(fid, ""), "scored_before": n0,
                       "scored_after": n1, "acc_before": a0, "acc_after": a1})
    fx.sort(key=lambda d: d["scored_after"] - d["scored_before"])

    scored = [c for c in changes if c["before"]["outcome"] in SCORED]
    vis_scored = [c for c in scored if c["visible"]]
    summary = {
        "fix": FIX, "script_version": SCRIPT_VERSION, "made": now(),
        "x_rows_not_hidden_with_ticker": len(rows),
        "rows_to_change": len(changes),
        "scored_rows_to_unscore": len(scored),
        "scored_by_outcome": dict(Counter(c["before"]["outcome"] for c in scored)),
        "other_rows_by_outcome": dict(Counter(c["before"]["outcome"] for c in changes
                                              if c["before"]["outcome"] not in SCORED)),
        "visible_now": sum(1 for c in changes if c["visible"]),
        "visible_scored_now": len(vis_scored),
        "already_deferred_other_instrument": sum(1 for c in changes if c["before"]["evaluation_deferred"]),
        "held_no_price_listed_only": len(no_price),
        "skipped_other_deferral_listed_only": len(skipped),
        "top_tickers": Counter(c["ticker"] for c in changes).most_common(15),
        "site_calls_visible": [site_calls_before, site_calls_before - sum(1 for c in changes if c["visible"])],
        "site_checked_visible": [site_checked_before, site_checked_before - len(vis_scored)],
        "forecasters_moved": fx,
        "hard_max": HARD_MAX,
    }
    plan = {"summary": summary, "changes": changes}
    pp = os.path.join(out, "plan.json.gz")
    with gzip.open(pp, "wt") as fh:
        json.dump(plan, fh, default=str, sort_keys=True)
    sha = sha256_file(pp)
    write_csv(os.path.join(out, "plan_rows.csv"), [by_id[c["id"]] | {"signals": c["signals"]} for c in changes])
    write_csv(os.path.join(out, "held_no_price.csv"), no_price)
    write_csv(os.path.join(out, "skipped.csv"), skipped)
    rnd = random.Random(SEED)
    sample = rnd.sample(changes, min(40, len(changes)))
    write_csv(os.path.join(out, "sample_40.csv"), [by_id[c["id"]] for c in sample])
    with open(os.path.join(out, "summary.json"), "w") as fh:
        json.dump({**summary, "plan_sha256": sha}, fh, indent=1, default=str)
    log(f"plan {pp} sha256 {sha}")
    print(json.dumps({k: v for k, v in summary.items() if k != "forecasters_moved"}, indent=1, default=str))
    print("forecasters whose visible scored count moves:", len(fx))
    for d in fx[:15]:
        print(f"  {d['name'] or d['forecaster_id']}: {d['scored_before']} -> {d['scored_after']} scored, "
              f"accuracy {d['acc_before']} -> {d['acc_after']}")
    print(f"APPLY needs: --confirm {sha} --max {len(changes)}")
    return sha


# ----------------------------------------------------------------- apply / undo

def _update(cur, items):
    """items: [(id, ambiguous, deferred, reason, outcome)]"""
    from psycopg2.extras import execute_values
    execute_values(cur, """
        UPDATE predictions p SET is_ambiguous_symbol = v.amb, evaluation_deferred = v.dfr,
               evaluation_deferred_reason = v.rsn, outcome = v.oc
        FROM (VALUES %s) AS v(id, amb, dfr, rsn, oc) WHERE p.id = v.id
    """, items, template="(%s::int, %s::boolean, %s::boolean, %s::text, %s::text)", page_size=500)


def _current(cur, ids):
    cur.execute("""SELECT id, COALESCE(is_ambiguous_symbol, FALSE), COALESCE(evaluation_deferred, FALSE),
                          evaluation_deferred_reason, outcome
                   FROM predictions WHERE id = ANY(%s) FOR UPDATE""", (ids,))
    return {r[0]: dict(zip(FIELDS, r[1:])) for r in cur.fetchall()}


def _changelog(run_dir, header, lines):
    d = os.path.join(run_dir, "change-log")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f"2026-12-26_{FIX}.jsonl")
    with open(p, "a") as fh:
        fh.write(json.dumps(header, default=str) + "\n")
        for x in lines:
            fh.write(json.dumps(x, default=str) + "\n")
    return p


def apply(run_dir, confirm, max_rows, approved_by):
    if not approved_by:
        sys.exit("--approved-by <id of Nimrod's typed approval> is required.")
    pp = os.path.join(run_dir, "plan.json.gz")
    sha = sha256_file(pp)
    if confirm != sha:
        sys.exit(f"--confirm must be the plan's sha256 ({sha}); that is what he approved.")
    with gzip.open(pp, "rt") as fh:
        plan = json.load(fh)
    changes = plan["changes"]
    if max_rows is None or int(max_rows) != len(changes) or len(changes) > HARD_MAX:
        sys.exit(f"--max must equal the plan's {len(changes)} rows (hard maximum {HARD_MAX}).")
    ids = [c["id"] for c in changes]
    conn = connect(readonly=False)
    cur = conn.cursor()
    cur_vals = _current(cur, ids)
    bad = [c["id"] for c in changes if cur_vals.get(c["id"]) != c["before"]]
    if bad:
        conn.rollback()
        sys.exit(f"REFUSED: {len(bad)} rows changed since the dry run (first: {bad[:10]}). Nothing written; "
                 "run the dry run again.")
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bp = os.path.join(run_dir, f"backup_{ts}.json.gz")
    with gzip.open(bp, "wt") as fh:      # backup BEFORE the write, read from the locked rows
        json.dump({"fix": FIX, "plan_sha256": sha, "made": now(), "approved_by": approved_by,
                   "changes": [{"id": i, "before": cur_vals[i],
                                "after": next(c["after"] for c in changes if c["id"] == i)} for i in ids]},
                  fh, default=str)
    _update(cur, [(c["id"], True, True, c["after"]["evaluation_deferred_reason"], c["after"]["outcome"])
                  for c in changes])
    after = _current(cur, ids)
    wrong = [c["id"] for c in changes if after.get(c["id"]) != c["after"]]
    if wrong:
        conn.rollback()
        sys.exit(f"ROLLED BACK: {len(wrong)} rows not in the planned state after the update. Nothing written.")
    conn.commit()
    conn.close()
    at = now()
    lines = [{"at": at, "fix": FIX, "table": "predictions", "id": c["id"], "field": f,
              "old": c["before"][f], "new": c["after"][f],
              "reason": "X call on a coin, token, future or commodity priced as the same-letter stock; "
                        "hidden and taken off the scores (" + c["signals"] + ")",
              "script": f"backend/scripts/x_instrument_hide_2026_12_26.py {SCRIPT_VERSION}",
              "approved_by": approved_by}
             for c in changes for f in FIELDS if c["before"][f] != c["after"][f]]
    clp = _changelog(run_dir, {"header": True, "fix": FIX, "stage": "applied", "at": at, "plan_sha": sha,
                               "backup_file": os.path.basename(bp), "rows": len(ids), "lines": len(lines),
                               "approved_by": approved_by}, lines)
    log(f"applied {len(ids)} rows from plan {sha[:12]}; backup {bp} (sha256 {sha256_file(bp)}); change log {clp}")
    log(f"undo: python3 scripts/x_instrument_hide_2026_12_26.py --undo {bp} --confirm-undo --approved-by <id>")


def after_check(run_dir):
    with gzip.open(os.path.join(run_dir, "plan.json.gz"), "rt") as fh:
        plan = json.load(fh)
    ids = [c["id"] for c in plan["changes"]]
    conn = connect(readonly=True)
    cur = conn.cursor()
    cur.execute("""SELECT id, COALESCE(is_ambiguous_symbol, FALSE), COALESCE(evaluation_deferred, FALSE),
                          evaluation_deferred_reason, outcome FROM predictions WHERE id = ANY(%s)""", (ids,))
    now_vals = {r[0]: dict(zip(FIELDS, r[1:])) for r in cur.fetchall()}
    ok = sum(1 for c in plan["changes"] if now_vals.get(c["id"]) == c["after"])
    left, _, _ = classify(candidate_rows(cur))
    conn.rollback()
    conn.close()
    print(json.dumps({"plan_rows": len(ids), "in_new_state": ok, "candidates_left": len(left),
                      "candidates_left_ids": [c["id"] for c in left][:50]}, indent=1))
    return ok == len(ids) and not left


def undo(backup, really, approved_by):
    with gzip.open(backup, "rt") as fh:
        b = json.load(fh)
    ch = b["changes"]
    ids = [c["id"] for c in ch]
    conn = connect(readonly=not really)
    cur = conn.cursor()
    if really:
        cur_vals = _current(cur, ids)
    else:
        cur.execute("""SELECT id, COALESCE(is_ambiguous_symbol, FALSE), COALESCE(evaluation_deferred, FALSE),
                              evaluation_deferred_reason, outcome FROM predictions WHERE id = ANY(%s)""", (ids,))
        cur_vals = {r[0]: dict(zip(FIELDS, r[1:])) for r in cur.fetchall()}
    back = [c for c in ch if cur_vals.get(c["id"]) == c["after"]]
    moved = [c["id"] for c in ch if cur_vals.get(c["id"]) != c["after"]]
    if not really:
        conn.rollback()
        log(f"undo dry run: {len(back)} of {len(ch)} rows hold the applied values and would be put back; "
            f"{len(moved)} changed since (left alone): {moved[:20]}. Add --confirm-undo --approved-by <id>.")
        return len(back)
    if not approved_by:
        conn.rollback()
        sys.exit("--confirm-undo needs --approved-by <id of his typed approval>.")
    _update(cur, [(c["id"], c["before"]["is_ambiguous_symbol"], c["before"]["evaluation_deferred"],
                   c["before"]["evaluation_deferred_reason"], c["before"]["outcome"]) for c in back])
    conn.commit()
    conn.close()
    at = now()
    _changelog(os.path.dirname(os.path.abspath(backup)),
               {"header": True, "fix": FIX, "stage": "undone", "at": at, "plan_sha": b["plan_sha256"],
                "backup_file": os.path.basename(backup), "rows": len(back), "approved_by": approved_by},
               [{"at": at, "fix": FIX + "-undo", "table": "predictions", "id": c["id"], "field": f,
                 "old": c["after"][f], "new": c["before"][f], "approved_by": approved_by}
                for c in back for f in FIELDS if c["before"][f] != c["after"][f]])
    log(f"undone: {len(back)} rows put back; {len(moved)} left alone (changed since): {moved[:20]}")
    return len(back)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", help="dry run: folder for the plan and lists")
    ap.add_argument("--apply", metavar="RUN_DIR")
    ap.add_argument("--confirm", help="sha256 of plan.json.gz")
    ap.add_argument("--max", type=int, help="the plan's row count, as approved")
    ap.add_argument("--approved-by")
    ap.add_argument("--after-check", metavar="RUN_DIR")
    ap.add_argument("--undo", metavar="BACKUP")
    ap.add_argument("--confirm-undo", action="store_true")
    a = ap.parse_args(argv)
    if a.apply:
        apply(a.apply, a.confirm, a.max, a.approved_by)
    elif a.after_check:
        sys.exit(0 if after_check(a.after_check) else 1)
    elif a.undo:
        undo(a.undo, a.confirm_undo, a.approved_by)
    elif a.out:
        dry_run(a.out)
    else:
        ap.error("give --out (dry run), --apply, --after-check or --undo")


if __name__ == "__main__":
    main()
