"""Generated labels that say the opposite of the stored direction. plan | apply | undo.

Why (27 Dec 2026): read v9.1 (3e4c315b) phase D listed 15 shown YouTube/X
calls whose generated label ("Name: Bullish on X") says another direction
than the stored one. Hand reads of the quotes: 9 have a stale label, the
stored direction is right (606878: "retest ... the October lows", stored
bearish, label "Bullish on SPY"). Cause: the June flip audit
(flip_verdicts.jsonl, 100 flips) changed the direction and left the label.
6 more are unclear and are NOT in this list.

Only the direction word inside the generated label changes: in context
(label at its head, services.row_text_check.LABEL_HEAD) and in exact_quote /
source_verbatim_quote when the whole field is a label (row_text_check.LABEL).
Spoken words are never touched. Direction, ticker, target, dates and score
are not written.

  plan  --out OUT [--ids 605929,...]      READ ONLY. Writes OUT/plan.json (every
        planned field before/after) and OUT/read_me.txt (each call's quote, up
        to 2,000 characters, for the hand read of the stored direction before
        any approval). A call with no label that disagrees is reported and left.
  apply --out OUT --confirm PLAN_SHA --max-rows N --approved-by MSG_ID
        Locks the rows, refuses if direction or any planned field changed since
        the plan, writes a backup, then one transaction.
  undo  BACKUP --confirm-undo --approved-by MSG_ID
        Puts back each row whose fields still equal what apply wrote.

The database address is read from DATABASE_URL; it is never printed. A
connection error prints only its type.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from services import row_text_check as rtc  # noqa: E402

SCRIPT_VERSION = "stale_label_fix_2026_12_27 v1"
DEFAULT_IDS = (605929, 606858, 606878, 609783, 613816, 615685, 616796, 619075, 623828)
TEXT_COLS = ("context", "exact_quote", "source_verbatim_quote")
DIRECTIONS = ("bullish", "bearish", "neutral")
READ_CHARS = 2000


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()


def _connect(readonly):
    import psycopg2
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set in the environment")
    try:
        conn = psycopg2.connect(url, connect_timeout=20)
    except Exception as e:  # never print the address
        sys.exit(f"connection failed: {type(e).__name__}")
    conn.autocommit = False
    if readonly:
        conn.set_session(readonly=True)
    return conn


def _swap(word: str, new: str) -> str:
    """The new direction word in the case of the old one."""
    if word.isupper():
        return new.upper()
    if word[:1].isupper():
        return new.capitalize()
    return new


def fixed_text(col: str, text: str | None, direction: str) -> str | None:
    """``text`` with the label's direction word set to ``direction``, or None
    when the field holds no generated label or the label already agrees."""
    if not text:
        return None
    norm = rtc._norm(text)
    if norm != text:
        # html entities or curly quotes: the match offsets would not fit the
        # stored text; leave it for a hand fix.
        return None
    m = None
    if col == "context":
        m = rtc.LABEL_HEAD.match(text)
    if m is None:
        m = rtc.LABEL.match(text)
    if m is None:
        return None
    said = m.group(1).lower()
    if said == direction:
        return None
    s, e = m.span(1)
    return text[:s] + _swap(text[s:e], direction) + text[e:]


def build_changes(rows):
    """rows: dicts with id, ticker, direction and TEXT_COLS. Returns
    (changes, left) where left lists ids with nothing to fix and why."""
    changes, left = [], []
    for r in rows:
        d = (r.get("direction") or "").lower()
        if d not in DIRECTIONS:
            left.append({"id": r["id"], "why": f"stored direction {r.get('direction')!r}"})
            continue
        after = {}
        for col in TEXT_COLS:
            new = fixed_text(col, r.get(col), d)
            if new is not None:
                after[col] = new
        if not after:
            left.append({"id": r["id"], "why": "no generated label that disagrees"})
            continue
        changes.append({"id": r["id"], "ticker": r.get("ticker"), "direction": d,
                        "before": {c: r.get(c) for c in TEXT_COLS}, "after": after})
    return changes, left


def _spoken(r):
    for col in ("source_verbatim_quote", "exact_quote"):
        t = r.get(col)
        if t and not rtc.is_label(t):
            return t
    return rtc.LABEL_HEAD.sub("", r.get("context") or "", count=1).strip()


def plan(out, ids):
    if os.path.exists(os.path.join(out, "plan.json")):
        sys.exit("OUT already holds a plan.json; use a new folder")
    os.makedirs(out, exist_ok=True)
    conn = _connect(readonly=True)
    cur = conn.cursor()
    cur.execute(f"SELECT id, ticker, direction, {', '.join(TEXT_COLS)}, outcome, source_url "
                f"FROM predictions WHERE id = ANY(%s) ORDER BY id", (list(ids),))
    cols = ["id", "ticker", "direction", *TEXT_COLS, "outcome", "source_url"]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    conn.rollback()
    conn.close()
    missing = sorted(set(ids) - {r["id"] for r in rows})
    changes, left = build_changes(rows)
    left += [{"id": i, "why": "not found"} for i in missing]
    with open(os.path.join(out, "plan.json"), "w") as fh:
        json.dump({"script": SCRIPT_VERSION, "ids": list(ids), "changes": changes, "left": left}, fh, indent=1)
    with open(os.path.join(out, "read_me.txt"), "w") as fh:
        for r in rows:
            fh.write(f"=== {r['id']} {r['ticker']} stored {r['direction']} outcome {r['outcome']} {r['source_url'] or ''}\n")
            fh.write((_spoken(r) or "")[:READ_CHARS] + "\n\n")
    res = {"planned": len(changes), "fields": sum(len(c["after"]) for c in changes), "left": left,
           "plan_sha256": _sha(os.path.join(out, "plan.json"))}
    json.dump(res, open(os.path.join(out, "plan_summary.json"), "w"), indent=1)
    return res


def apply(out, confirm, max_rows, approved_by):
    p = os.path.join(out, "plan.json")
    if _sha(p) != confirm:
        sys.exit("plan sha does not match --confirm; stopping")
    changes = json.load(open(p))["changes"]
    if not changes or len(changes) > max_rows:
        sys.exit(f"{len(changes)} changes, --max-rows {max_rows}; stopping")
    ids = [c["id"] for c in changes]
    conn = _connect(readonly=False)
    cur = conn.cursor()
    cur.execute(f"SELECT id, direction, {', '.join(TEXT_COLS)} FROM predictions WHERE id = ANY(%s) FOR UPDATE",
                (ids,))
    now = {r[0]: {"direction": (r[1] or "").lower(), **dict(zip(TEXT_COLS, r[2:]))} for r in cur.fetchall()}
    drift = [c["id"] for c in changes
             if c["id"] not in now or now[c["id"]]["direction"] != c["direction"]
             or any(now[c["id"]][k] != c["before"][k] for k in TEXT_COLS)]
    if drift:
        conn.rollback()
        sys.exit(f"rows changed since the plan or missing: {drift}; nothing written")
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = os.path.join(out, f"backup_{stamp}.json.gz")
    rows = [{"id": c["id"], "before": {k: c["before"][k] for k in c["after"]}, "after": c["after"]} for c in changes]
    with gzip.open(backup, "wt") as fh:
        json.dump({"script": SCRIPT_VERSION, "plan_sha256": confirm, "approved_by": approved_by, "rows": rows}, fh)
    for r in rows:
        cols = list(r["after"])
        cur.execute(f"UPDATE predictions SET {', '.join(f'{k} = %s' for k in cols)} WHERE id = %s",
                    tuple(r["after"][k] for k in cols) + (r["id"],))
        if cur.rowcount != 1:
            conn.rollback()
            sys.exit(f"update of {r['id']} touched {cur.rowcount} rows; nothing written")
    conn.commit()
    conn.close()
    res = {"written": len(rows), "fields": sum(len(r["after"]) for r in rows), "backup": backup,
           "backup_sha256": _sha(backup), "at": stamp, "approved_by": approved_by}
    json.dump(res, open(os.path.join(out, f"apply_{stamp}.json"), "w"), indent=1)
    return res


def undo(backup, approved_by):
    data = json.load(gzip.open(backup, "rt"))
    conn = _connect(readonly=False)
    cur = conn.cursor()
    ids = [r["id"] for r in data["rows"]]
    cur.execute(f"SELECT id, {', '.join(TEXT_COLS)} FROM predictions WHERE id = ANY(%s) FOR UPDATE", (ids,))
    now = {r[0]: dict(zip(TEXT_COLS, r[1:])) for r in cur.fetchall()}
    restored, skipped = 0, []
    for r in data["rows"]:
        if any(now.get(r["id"], {}).get(k) != v for k, v in r["after"].items()):
            skipped.append(r["id"])
            continue
        cols = list(r["before"])
        cur.execute(f"UPDATE predictions SET {', '.join(f'{k} = %s' for k in cols)} WHERE id = %s",
                    tuple(r["before"][k] for k in cols) + (r["id"],))
        restored += 1
    conn.commit()
    conn.close()
    return {"restored": restored, "skipped_changed_since": skipped, "approved_by": approved_by}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--out", required=True)
    p.add_argument("--ids", default=",".join(map(str, DEFAULT_IDS)))
    a = sub.add_parser("apply")
    a.add_argument("--out", required=True)
    a.add_argument("--confirm", required=True)
    a.add_argument("--max-rows", type=int, required=True)
    a.add_argument("--approved-by", required=True)
    u = sub.add_parser("undo")
    u.add_argument("backup")
    u.add_argument("--confirm-undo", action="store_true", required=True)
    u.add_argument("--approved-by", required=True)
    args = ap.parse_args()
    x = os.path.expanduser
    if args.cmd == "plan":
        r = plan(x(args.out), [int(i) for i in args.ids.split(",") if i.strip()])
    elif args.cmd == "apply":
        r = apply(x(args.out), args.confirm, args.max_rows, args.approved_by)
    else:
        r = undo(x(args.backup), args.approved_by)
    print(json.dumps(r, indent=1, default=str))


if __name__ == "__main__":
    main()
