#!/usr/bin/env python3
"""Row labels of the 23 index-level calls moved to the fund on 12-27 (14:15Z).

The index write (youtube_index_level_fix_2026_12_27, plan 2bc1617b) changed
ticker and target_price, but the generated row label in ``context`` and, where
the reader gave no quote, ``exact_quote`` still read e.g.
"Gareth Soloway: Bullish on SPX. target $7600" (found by the live re-check,
785826 / 785804). This rewrites only that label, with
services.index_level.relabel:

    "<name>: Bullish on SPY. target $753.23 (S&P 500 at 7,500 to 7,600)"

The bracket holds the speaker's own wording of the level when --said gives it
(a range: the stored level is its middle, which he never said), else the
level. A label that had no target gains one (the converted fund price).
Everything after the label (the quote) is kept. A conditional label
"... THEN Bearish SPX" gets the fund. Text that is not such a label (spoken
words) is never touched. A row whose target was cleared or that has no level
gets the label without a target.

Modes:
  plan --db-cache CACHE --index-plan PLAN2/plan.json --index-backup BACKUP [--said SAID.json] --out OUT
      (files only; SAID.json = {"<id>": "7,500 to 7,600"})
      CACHE = the 12-27 read's db_cache (part2 rows: exact_quote, shown);
      BACKUP = the index write's backup (its "after" ticker and target are
      what the rows hold now). Lists exact_quote before/after for each row.
  apply --out OUT --confirm PLAN_SHA --max-rows N --approved-by MSG_ID
      One transaction: re-reads ticker, target_price, exact_quote, context
      FOR UPDATE; refuses if ticker or target differ from the index write's
      result or exact_quote differs from the plan; rewrites the label in
      exact_quote and context by the same rule; backup first.
  undo BACKUP --confirm-undo --approved-by MSG_ID
      Restores both columns on rows still as written.

The address is taken from DATABASE_URL in the environment only; a
connection error prints only its type.
"""
import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from services.index_level import relabel  # noqa: E402

SCRIPT_VERSION = "youtube_index_label_fix_2026_12_27 v2"
COLS = ("exact_quote", "context")


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _load(path):
    op = gzip.open if path.endswith(".gz") else open
    with op(path, "rt") as fh:
        return json.load(fh)


def _same_target(a, b):
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) < 0.005


def plan(db_cache, index_plan, index_backup, out, said_path=None):
    os.makedirs(out, exist_ok=True)
    cache = {int(r["id"]): r for r in (_load(db_cache).get("part2") or [])}
    levels = {int(c["id"]): c for c in _load(index_plan)["changes"]}
    written = _load(index_backup)["rows"]
    said = {int(k): v for k, v in (_load(said_path).items() if said_path else [])}
    changes, problems = [], []
    for w in sorted(written, key=lambda x: x["id"]):
        rid = int(w["id"])
        ip, r = levels.get(rid), cache.get(rid)
        if ip is None or r is None:
            problems.append(f"{rid}: not in the index plan or the cache")
            continue
        fund, tgt = w["after"]["ticker"], w["after"]["target_price"]
        old = sorted({ip["ticker_before"], fund})
        eq = r.get("exact_quote") or ""
        new_eq = relabel(eq, old, fund, tgt, ip["level"], said.get(rid))
        changes.append({"id": rid, "fund": fund, "target": tgt, "level": ip["level"], "said": said.get(rid),
                        "old_tickers": old,
                        "shown": bool(r.get("shown")), "exact_quote_before": eq,
                        "exact_quote_after": new_eq if new_eq != eq else None})
    p = os.path.join(out, "label_plan.json")
    with open(p, "w") as fh:
        json.dump({"script": SCRIPT_VERSION, "changes": changes}, fh, indent=1, sort_keys=True)
    res = {"script": SCRIPT_VERSION, "plan": p, "plan_sha256": _sha(p), "rows": len(changes),
           "exact_quote_relabelled": sum(1 for c in changes if c["exact_quote_after"]),
           "said_given": sorted(said), "said_unused": sorted(set(said) - {c["id"] for c in changes}),
           "shown": sum(1 for c in changes if c["shown"]),
           "not_shown_ids": [c["id"] for c in changes if not c["shown"]], "problems": problems}
    json.dump(res, open(os.path.join(out, "label_plan_result.json"), "w"), indent=1)
    if problems or res["said_unused"]:
        sys.exit(f"plan problems: {problems}; said for ids not in the plan: {res['said_unused']}")
    return res


def _connect():
    import psycopg2
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set in the environment")
    try:
        return psycopg2.connect(url)
    except Exception as e:
        sys.exit(f"database connection failed ({type(e).__name__})")


def apply(out, confirm, max_rows, approved_by):
    p = os.path.join(out, "label_plan.json")
    if _sha(p) != confirm:
        sys.exit("plan sha does not match --confirm; stopping")
    changes = json.load(open(p))["changes"]
    if not changes or len(changes) > max_rows:
        sys.exit(f"{len(changes)} rows, --max-rows {max_rows}; stopping")
    ids = [c["id"] for c in changes]
    conn = _connect()
    conn.autocommit = False
    cur = conn.cursor()
    cur.execute("SELECT id, ticker, target_price, exact_quote, context FROM predictions "
                "WHERE id = ANY(%s) FOR UPDATE", (ids,))
    now = {r[0]: r[1:] for r in cur.fetchall()}
    drift = []
    for c in changes:
        n = now.get(c["id"])
        if n is None or n[0] != c["fund"] or not _same_target(n[1], c["target"]) \
                or (n[2] or "") != c["exact_quote_before"]:
            drift.append(c["id"])
    if drift:
        conn.rollback()
        sys.exit(f"rows changed since the plan or missing: {drift}; nothing written")
    writes, context_not_label = [], []
    for c in changes:
        _t, _g, eq, ctx = now[c["id"]]
        new_eq = c["exact_quote_after"] or eq
        new_ctx = relabel(ctx or "", c["old_tickers"], c["fund"], c["target"], c["level"], c.get("said"))
        if new_ctx is None:
            context_not_label.append(c["id"])
            new_ctx = ctx
        if new_eq == eq and new_ctx == ctx:
            continue
        writes.append({"id": c["id"], "before": {"exact_quote": eq, "context": ctx},
                       "after": {"exact_quote": new_eq, "context": new_ctx}})
    stamp = dt.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    backup = os.path.join(out, f"label_backup_{stamp}.json.gz")
    with gzip.open(backup, "wt") as fh:
        json.dump({"script": SCRIPT_VERSION, "plan_sha256": confirm, "approved_by": approved_by,
                   "rows": writes}, fh)
    for w in writes:
        cur.execute("UPDATE predictions SET exact_quote = %s, context = %s WHERE id = %s",
                    (w["after"]["exact_quote"], w["after"]["context"], w["id"]))
        if cur.rowcount != 1:
            conn.rollback()
            sys.exit(f"update of {w['id']} touched {cur.rowcount} rows; nothing written")
    conn.commit()
    conn.close()
    res = {"written": len(writes), "unchanged": len(changes) - len(writes),
           "context_not_a_label": context_not_label, "backup": backup, "backup_sha256": _sha(backup),
           "at": stamp, "approved_by": approved_by,
           "labels": {w["id"]: (w["after"]["context"] or "")[:120] for w in writes}}
    json.dump(res, open(os.path.join(out, f"label_apply_{stamp}.json"), "w"), indent=1)
    return res


def undo(backup, approved_by):
    data = _load(backup)
    conn = _connect()
    conn.autocommit = False
    cur = conn.cursor()
    ids = [r["id"] for r in data["rows"]]
    cur.execute("SELECT id, exact_quote, context FROM predictions WHERE id = ANY(%s) FOR UPDATE", (ids,))
    now = {r[0]: {"exact_quote": r[1], "context": r[2]} for r in cur.fetchall()}
    restored, skipped = 0, []
    for r in data["rows"]:
        if now.get(r["id"]) != r["after"]:
            skipped.append(r["id"])
            continue
        cur.execute("UPDATE predictions SET exact_quote = %s, context = %s WHERE id = %s",
                    (r["before"]["exact_quote"], r["before"]["context"], r["id"]))
        restored += 1
    conn.commit()
    conn.close()
    return {"restored": restored, "skipped_changed_since": skipped, "approved_by": approved_by}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--db-cache", required=True)
    p.add_argument("--index-plan", required=True)
    p.add_argument("--index-backup", required=True)
    p.add_argument("--said")
    p.add_argument("--out", required=True)
    a_ = sub.add_parser("apply")
    a_.add_argument("--out", required=True)
    a_.add_argument("--confirm", required=True)
    a_.add_argument("--max-rows", type=int, required=True)
    a_.add_argument("--approved-by", required=True)
    u = sub.add_parser("undo")
    u.add_argument("backup")
    u.add_argument("--confirm-undo", action="store_true", required=True)
    u.add_argument("--approved-by", required=True)
    a = ap.parse_args()
    x = os.path.expanduser
    if a.cmd == "plan":
        r = plan(x(a.db_cache), x(a.index_plan), x(a.index_backup), x(a.out), a.said and x(a.said))
    elif a.cmd == "apply":
        r = apply(x(a.out), a.confirm, a.max_rows, a.approved_by)
    else:
        r = undo(x(a.backup), a.approved_by)
    print(json.dumps(r, indent=1, default=str))


if __name__ == "__main__":
    main()
