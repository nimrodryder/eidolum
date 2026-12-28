#!/usr/bin/env python3
"""Fix a short, named list of X calls found wrong on 2026-12-28.

The first free-tool X scan (28 Dec 05:30 UTC) stored 30 calls. A read of
the posts found five wrong ones, and the new currency rule in
services/x_instrument_gate.py found older calls with a target written in
another currency. Each row below says what is wrong and what changes.

  currency      target written in DKK / EUR / GBX: hidden like a coin call
                (is_ambiguous_symbol, evaluation_deferred, reason
                'other_instrument'; a scored row becomes 'unresolved')
  conditional   a buy plan that only holds if a price is reached, stored as
                a call made now: conviction_level 'hypothetical' (hidden by
                the site's hedged rule, kept with its label)
  unclear       direction cannot be read from the post: is_no_gradeable_claim

DRY RUN BY DEFAULT (read-only session, SELECT only, writes a plan file).
--apply needs Nimrod's typed approval, the plan's sha256 and its row count.

  railway run --service Postgres -- python3 scripts/x_rows_fix_2026_12_28.py --out ~/x-currency-fix/fix1
  railway run --service Postgres -- python3 scripts/x_rows_fix_2026_12_28.py --apply ~/x-currency-fix/fix1 \
      --confirm <plan sha256> --max <rows> --approved-by <id of his message>
  railway run --service Postgres -- python3 scripts/x_rows_fix_2026_12_28.py --after-check ~/x-currency-fix/fix1
  railway run --service Postgres -- python3 scripts/x_rows_fix_2026_12_28.py --undo ~/x-currency-fix/fix1/backup_<ts>.json.gz \
      [--confirm-undo --approved-by <id>]

A row whose ticker is not the expected one, or that is no longer an X row,
is refused (listed, never changed). Nothing else is touched.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
import sys

FIX = "x-rows-fix-2026-12-28"
SCRIPT_VERSION = "2026-12-28.1"
HARD_MAX = 40
SCORED = ("hit", "near", "miss", "correct", "incorrect")
FIELDS = ("is_ambiguous_symbol", "evaluation_deferred", "evaluation_deferred_reason", "outcome",
          "conviction_level", "is_no_gradeable_claim")

CURRENCY = {"is_ambiguous_symbol": True, "evaluation_deferred": True,
            "evaluation_deferred_reason": "other_instrument"}
CONDITIONAL = {"conviction_level": "hypothetical"}
UNCLEAR = {"is_no_gradeable_claim": True}

# id -> (expected ticker, kind, change, why)
ROWS = {
    786378: ("NVO", "currency", CURRENCY, "target 409 written in DKK (Copenhagen), priced as the US share"),
    786384: ("HAG", "currency", CURRENCY, "target 117 written in euros (Frankfurt listing)"),
    786365: ("CLBT", "conditional", CONDITIONAL, "buy only if a price level is reached; stored as bullish now"),
    786370: ("ASTS", "conditional", CONDITIONAL, "buy only if a price condition is met; stored as bullish now"),
    786390: ("NFLX", "unclear", UNCLEAR, "'$46 worst case' and 'pt $46' in one post: direction unclear"),
}
# Older X calls the currency rule holds (12-23 export; the live dry run decides).
OLD_CURRENCY = {
    632374: ("NVO", "my pt is at 409 DKK"),
    632320: ("NVO", "pt 1033 DKK"),
    783803: ("NVO", "409 DKK"),
    781652: ("NOK", "pt 24 EUR (Nokia, euro listing)"),
    632309: ("HAG", "pt 117 EUR"),
    632383: ("HAG", "EUR target"),
    630563: ("WOSG", "levels in GBX (pence)"),
    632100: ("WOSG", "levels in GBX (pence)"),
}
for _id, (_t, _why) in OLD_CURRENCY.items():
    ROWS[_id] = (_t, "currency", CURRENCY, f"target written in another currency: {_why}")

X_SQL = "(p.source_type IN ('x', 'twitter') OR p.verified_by = 'x_scraper')"


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg):
    print(f"[{now()}] {msg}", flush=True)


def sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def connect(readonly):
    import psycopg2
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_PUBLIC_URL / DATABASE_URL not set")
    conn = psycopg2.connect(url)
    conn.set_session(readonly=readonly, autocommit=False)
    conn.cursor().execute("SET statement_timeout = '120s'")
    return conn


def _read(cur, ids, lock=False):
    cur.execute(f"""
        SELECT p.id, p.ticker, {X_SQL} AS is_x,
               COALESCE(p.is_ambiguous_symbol, FALSE), COALESCE(p.evaluation_deferred, FALSE),
               p.evaluation_deferred_reason, p.outcome, p.conviction_level,
               COALESCE(p.is_no_gradeable_claim, FALSE)
        FROM predictions p WHERE p.id = ANY(%s) {'FOR UPDATE' if lock else ''}""", (ids,))
    out = {}
    for r in cur.fetchall():
        out[r[0]] = {"ticker": r[1], "is_x": bool(r[2]), "vals": dict(zip(FIELDS, r[3:]))}
    return out


def after_of(before, change):
    a = dict(before)
    a.update(change)
    if change.get("is_ambiguous_symbol") and before["outcome"] in SCORED:
        a["outcome"] = "unresolved"     # off every accuracy count, as the 12-26 fix did
    return a


def dry_run(out_dir, cur):
    ids = sorted(ROWS)
    got = _read(cur, ids)
    changes, refused, already = [], [], []
    for i in ids:
        tkr, kind, change, why = ROWS[i]
        g = got.get(i)
        if g is None:
            refused.append({"id": i, "why": "row not found"}); continue
        if not g["is_x"] or (g["ticker"] or "").upper() != tkr:
            refused.append({"id": i, "why": f"not the expected X row (ticker {g['ticker']}, x={g['is_x']})"}); continue
        before = g["vals"]
        after = after_of(before, change)
        if after == before:
            already.append(i); continue
        changes.append({"id": i, "ticker": tkr, "kind": kind, "why": why, "before": before, "after": after})
    if len(changes) > HARD_MAX:
        sys.exit(f"REFUSED: {len(changes)} rows > hard maximum {HARD_MAX}")
    os.makedirs(out_dir, exist_ok=True)
    plan = {"fix": FIX, "version": SCRIPT_VERSION, "made": now(), "changes": changes,
            "refused": refused, "already_done": already}
    pp = os.path.join(out_dir, "plan.json.gz")
    with gzip.open(pp, "wt") as fh:
        json.dump(plan, fh, default=str, sort_keys=True)
    sha = sha256_file(pp)
    scored = [c["id"] for c in changes if c["before"]["outcome"] in SCORED]
    print(json.dumps({"rows_to_change": len(changes),
                      "by_kind": {k: sum(1 for c in changes if c["kind"] == k) for k in ("currency", "conditional", "unclear")},
                      "scored_rows_that_lose_their_score": scored,
                      "refused": refused, "already_done": already,
                      "rows": [{"id": c["id"], "ticker": c["ticker"], "kind": c["kind"],
                                "outcome": c["before"]["outcome"],
                                "changed": {f: [c["before"][f], c["after"][f]] for f in FIELDS
                                            if c["before"][f] != c["after"][f]}} for c in changes]},
                     indent=1, default=str))
    print(f"APPLY needs: --confirm {sha} --max {len(changes)}")
    return sha, len(changes)


def _write(cur, rows):
    for i, v in rows:
        cur.execute("""UPDATE predictions SET is_ambiguous_symbol = %s, evaluation_deferred = %s,
                              evaluation_deferred_reason = %s, outcome = %s, conviction_level = %s,
                              is_no_gradeable_claim = %s WHERE id = %s""",
                    (v["is_ambiguous_symbol"], v["evaluation_deferred"], v["evaluation_deferred_reason"],
                     v["outcome"], v["conviction_level"], v["is_no_gradeable_claim"], i))


def _changelog(run_dir, header, lines):
    os.makedirs(os.path.join(run_dir, "change-log"), exist_ok=True)
    p = os.path.join(run_dir, "change-log", f"2026-12-28_{FIX}.jsonl")
    with open(p, "a") as fh:
        for x in [header] + lines:
            fh.write(json.dumps(x, default=str) + "\n")
    return p


def apply(run_dir, confirm, max_rows, approved_by, conn):
    if not approved_by:
        sys.exit("--approved-by <id of Nimrod's typed approval> is required.")
    pp = os.path.join(run_dir, "plan.json.gz")
    sha = sha256_file(pp)
    if confirm != sha:
        sys.exit(f"--confirm must be the plan's sha256 ({sha}).")
    with gzip.open(pp, "rt") as fh:
        changes = json.load(fh)["changes"]
    if max_rows is None or int(max_rows) != len(changes) or len(changes) > HARD_MAX:
        sys.exit(f"--max must equal the plan's {len(changes)} rows.")
    ids = [c["id"] for c in changes]
    cur = conn.cursor()
    now_vals = {i: g["vals"] for i, g in _read(cur, ids, lock=True).items()}
    bad = [c["id"] for c in changes if now_vals.get(c["id"]) != c["before"]]
    if bad:
        conn.rollback()
        sys.exit(f"REFUSED: {len(bad)} rows changed since the dry run ({bad[:10]}). Nothing written.")
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bp = os.path.join(run_dir, f"backup_{ts}.json.gz")
    with gzip.open(bp, "wt") as fh:
        json.dump({"fix": FIX, "plan_sha256": sha, "made": now(), "approved_by": approved_by,
                   "changes": [{"id": c["id"], "before": now_vals[c["id"]], "after": c["after"]} for c in changes]},
                  fh, default=str)
    _write(cur, [(c["id"], c["after"]) for c in changes])
    after = {i: g["vals"] for i, g in _read(cur, ids).items()}
    wrong = [c["id"] for c in changes if after.get(c["id"]) != c["after"]]
    if wrong:
        conn.rollback()
        sys.exit(f"ROLLED BACK: {wrong} not in the planned state. Nothing written.")
    conn.commit()
    at = now()
    lines = [{"at": at, "fix": FIX, "table": "predictions", "id": c["id"], "field": f,
              "old": c["before"][f], "new": c["after"][f], "reason": c["why"],
              "script": f"backend/scripts/x_rows_fix_2026_12_28.py {SCRIPT_VERSION}", "approved_by": approved_by}
             for c in changes for f in FIELDS if c["before"][f] != c["after"][f]]
    clp = _changelog(run_dir, {"header": True, "fix": FIX, "stage": "applied", "at": at, "plan_sha": sha,
                               "backup_file": os.path.basename(bp), "rows": len(ids),
                               "approved_by": approved_by}, lines)
    log(f"applied {len(ids)} rows; backup {bp} (sha256 {sha256_file(bp)}); change log {clp}")
    log(f"undo: python3 scripts/x_rows_fix_2026_12_28.py --undo {bp} --confirm-undo --approved-by <id>")
    return bp


def after_check(run_dir, cur):
    with gzip.open(os.path.join(run_dir, "plan.json.gz"), "rt") as fh:
        changes = json.load(fh)["changes"]
    vals = {i: g["vals"] for i, g in _read(cur, [c["id"] for c in changes]).items()}
    ok = sum(1 for c in changes if vals.get(c["id"]) == c["after"])
    print(json.dumps({"plan_rows": len(changes), "in_new_state": ok}))
    return ok == len(changes)


def undo(backup, really, approved_by, conn):
    with gzip.open(backup, "rt") as fh:
        b = json.load(fh)
    ch = b["changes"]
    cur = conn.cursor()
    vals = {i: g["vals"] for i, g in _read(cur, [c["id"] for c in ch], lock=really).items()}
    back = [c for c in ch if vals.get(c["id"]) == c["after"]]
    moved = [c["id"] for c in ch if vals.get(c["id"]) != c["after"]]
    if not really:
        conn.rollback()
        log(f"undo dry run: {len(back)} of {len(ch)} rows would be put back; {len(moved)} changed since: {moved}")
        return len(back)
    if not approved_by:
        conn.rollback()
        sys.exit("--confirm-undo needs --approved-by <id>.")
    _write(cur, [(c["id"], c["before"]) for c in back])
    conn.commit()
    _changelog(os.path.dirname(os.path.abspath(backup)),
               {"header": True, "fix": FIX, "stage": "undone", "at": now(), "rows": len(back),
                "approved_by": approved_by}, [])
    log(f"undone: {len(back)} rows put back; {len(moved)} left alone: {moved}")
    return len(back)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--apply", metavar="RUN_DIR")
    ap.add_argument("--confirm")
    ap.add_argument("--max", type=int)
    ap.add_argument("--approved-by")
    ap.add_argument("--after-check", metavar="RUN_DIR")
    ap.add_argument("--undo", metavar="BACKUP")
    ap.add_argument("--confirm-undo", action="store_true")
    a = ap.parse_args(argv)
    if a.apply:
        conn = connect(readonly=False)
        apply(a.apply, a.confirm, a.max, a.approved_by, conn)
        conn.close()
    elif a.after_check:
        conn = connect(readonly=True)
        ok = after_check(a.after_check, conn.cursor())
        conn.rollback(); conn.close()
        return 0 if ok else 1
    elif a.undo:
        conn = connect(readonly=not a.confirm_undo)
        undo(a.undo, a.confirm_undo, a.approved_by, conn)
        conn.close()
    elif a.out:
        conn = connect(readonly=True)
        dry_run(a.out, conn.cursor())
        conn.rollback(); conn.close()
    else:
        ap.print_help()
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
