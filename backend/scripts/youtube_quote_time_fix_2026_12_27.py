"""Fix the 17 YouTube calls whose stored quote is not at the stored second
(read of 2026-12-27: quote swapped by the representativeness guard after the
second was set). Decided row by row from the caption text (manual read):

  restore  the second points at the call; the quote is a host question, a
           thank-you line or a vague line. Put back the call sentence said at
           the stored second (verbatim from the captions) and store the time
           the matcher gives for it (must be within 20 s of the old second).
  retime   the stored quote is itself a clear call on the ticker; keep it and
           store the time where it is said (must be within 3 s of the time
           the 12-27 read found).
  recheck  unclear which name the call is about: label "being re-checked"
           (evaluation_deferred, reason rechecking:quote_time, outcome
           unresolved), not scored. A row already deferred for another
           reason is left as is (its reason is never overwritten).

Modes:
  plan  --db-cache CACHE --evidence-dir DIR --out OUT      (files only, no DB)
        Checks every new quote is in the captions and placed as required,
        and records each row's current values from the 12-27 read.
  apply --out OUT --confirm PLAN_SHA --max-rows 17 --approved-by MSG_ID
        One transaction: re-reads the rows FOR UPDATE, refuses if any row
        differs from the plan's "before", writes a backup first, then updates.
  undo  BACKUP --confirm-undo --approved-by MSG_ID
        Restores the backed-up columns, only where the row still holds what
        apply wrote.

The address is taken from DATABASE_URL in the environment only.
"""
import argparse
import datetime as dt
import gzip
import hashlib
import html
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

SCRIPT_VERSION = "youtube_quote_time_fix_2026_12_27 v1"
COLS = ("source_verbatim_quote", "source_timestamp_seconds", "source_timestamp_method",
        "source_timestamp_confidence", "outcome", "evaluation_deferred", "evaluation_deferred_reason")
MAX_RESTORE_SHIFT = 20
MAX_RETIME_DIFF = 3

_AI = ("They're the winners for the AI infrastructure build out and they're the ones that are "
       "transitioning into monetization now and acceleration now. It includes NVIDIA and AMD, but "
       "also Crito, Astera Labs, Oracle, Marvel looks pretty well positioned.")

DECISIONS = {
    785826: ("restore", "eventually on the S&P, we should see that next move up. And if we extend this out, "
                        "that brings us up to about 75 to 7600."),
    785842: ("restore", "Look at this beautiful level on City Group. Actually hitting the level or kissing "
                        "the level today just above 100 right here, guys."),
    785918: ("restore", "Conagra has recently cut its dividend, but that dividend cut was kind of a reset as "
                        "part of its repositioning. It's still yielding about 5%, still trading at a good "
                        "value with a turnaround in place."),
    785987: ("restore", _AI),
    785989: ("restore", _AI),
    785990: ("restore", _AI),
    786021: ("restore", "I think that it's going to be a leader on this next wave of of of AI based rallies "
                        "and I would be very surprised if it does not move up to set a fresh high. Not this "
                        "year, but before mid-year next year."),
    786129: ("restore", "Newmont's a stock you want to own because they're going to be profitable even if "
                        "gold goes down to significantly lower levels than it is now."),
    786240: ("restore", "The fundamentals are still there, Bridget. This is a sentiment-driven drop."),
    785841: ("retime", 466),
    785925: ("retime", 8974),
    785934: ("retime", 815),
    785984: ("retime", 3188),
    786007: ("retime", 255),
    786206: ("retime", 1657),
    786228: ("retime", 999),
    785896: ("recheck", None),
}


def _norm(s):
    return " ".join(re.sub(r"[^\w\s]", " ", html.unescape(s or "").lower()).split())


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _jsonable(v):
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if hasattr(v, "is_finite"):          # Decimal
        return float(v)
    return v


def _load_cache(path):
    op = gzip.open if path.endswith(".gz") else open
    with op(path, "rt") as fh:
        return json.load(fh)


def _cache_rows(cache):
    rows = cache.get("rows") or cache.get("part1") or []
    if isinstance(rows, dict):
        rows = list(rows.values())
    return {int(r["id"]): r for r in rows if "id" in r}


def vid_of(r):
    v = r.get("transcript_video_id")
    if v:
        return v
    m = re.search(r"(?:v=|youtu\.be/|/shorts/|/live/)([A-Za-z0-9_-]{11})", r.get("source_url") or "")
    return m.group(1) if m else None


def plan(db_cache, evidence_dir, out, decisions=DECISIONS):
    import importlib.util
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.util.spec_from_file_location("qtc", os.path.join(here, "youtube_quote_time_check_2026_12_27.py"))
    qtc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(qtc)
    from jobs.timestamp_matcher import match_quote_to_timestamp as matcher
    os.makedirs(out, exist_ok=True)
    rows = _cache_rows(_load_cache(db_cache))
    first, _ = qtc.index_evidence(evidence_dir)
    changes, problems, skipped = [], [], []
    for rid, (kind, arg) in sorted(decisions.items()):
        r = rows.get(rid)
        if r is None:
            problems.append(f"{rid}: not in the cache")
            continue
        vid = vid_of(r)
        if vid not in first:
            problems.append(f"{rid}: no evidence file for {vid}")
            continue
        td = qtc.load_transcript(first[vid])
        before = {c: _jsonable(r.get(c)) for c in COLS}
        after = dict(before)
        note = ""
        if kind == "restore":
            q = arg
            if _norm(q) not in _norm(td["text"]):
                problems.append(f"{rid}: new quote not verbatim in the captions")
                continue
            sec, method, conf = matcher(q, td, enable_two_pass=False)
            old = r.get("source_timestamp_seconds")
            if sec is None or old is None or abs(int(sec) - int(old)) > MAX_RESTORE_SHIFT:
                problems.append(f"{rid}: new quote placed at {sec}, old second {old} (limit {MAX_RESTORE_SHIFT} s)")
                continue
            after.update(source_verbatim_quote=q, source_timestamp_seconds=int(sec),
                         source_timestamp_method=method, source_timestamp_confidence=round(float(conf), 3))
            note = f"quote restored to the call said at the stored second ({old} -> {sec})"
        elif kind == "retime":
            q = r.get("source_verbatim_quote") or ""
            sec, method, conf = matcher(q, td, enable_two_pass=False)
            if sec is None or abs(int(sec) - int(arg)) > MAX_RETIME_DIFF:
                problems.append(f"{rid}: quote placed at {sec}, expected {arg} (limit {MAX_RETIME_DIFF} s)")
                continue
            after.update(source_timestamp_seconds=int(sec), source_timestamp_method=method,
                         source_timestamp_confidence=round(float(conf), 3))
            note = f"second moved to where the quote is said ({r.get('source_timestamp_seconds')} -> {sec})"
        elif kind == "recheck":
            if r.get("evaluation_deferred"):
                # Already kept out of scores for another reason (e.g. no_date): never
                # overwrite that reason; jobs select rows by it. Found on the 12-27 plan.
                skipped.append(f"{rid}: already not scored (reason {r.get('evaluation_deferred_reason')}); left as is")
                continue
            after.update(evaluation_deferred=True, evaluation_deferred_reason="rechecking:quote_time",
                         outcome="unresolved" if (r.get("outcome") or "pending") in ("pending", None) else r.get("outcome"))
            note = "unclear which name the call is about: being re-checked"
        else:
            problems.append(f"{rid}: unknown kind {kind}")
            continue
        if after == before:
            problems.append(f"{rid}: nothing would change")
            continue
        changes.append({"id": rid, "kind": kind, "ticker": r.get("ticker"), "video_id": vid,
                        "shown": bool(r.get("shown")), "before": before, "after": after, "note": note})
    plan_path = os.path.join(out, "plan.json")
    with open(plan_path, "w") as fh:
        json.dump({"script": SCRIPT_VERSION, "changes": changes}, fh, indent=1, sort_keys=True)
    res = {"script": SCRIPT_VERSION, "plan": plan_path, "plan_sha256": _sha(plan_path),
           "changes": len(changes), "by_kind": {k: sum(1 for c in changes if c["kind"] == k)
                                                for k in ("restore", "retime", "recheck")},
           "shown": sum(1 for c in changes if c["shown"]), "problems": problems, "skipped": skipped}
    with open(os.path.join(out, "plan_result.json"), "w") as fh:
        json.dump(res, fh, indent=1)
    return res


def _connect():
    import psycopg2
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set in the environment")
    return psycopg2.connect(url)


def apply(out, confirm, max_rows, approved_by):
    plan_path = os.path.join(out, "plan.json")
    if _sha(plan_path) != confirm:
        sys.exit("plan sha does not match --confirm; stopping")
    changes = json.load(open(plan_path))["changes"]
    if not changes or len(changes) > max_rows:
        sys.exit(f"{len(changes)} changes, --max-rows {max_rows}; stopping")
    ids = [c["id"] for c in changes]
    conn = _connect()
    conn.autocommit = False
    cur = conn.cursor()
    cols = ", ".join(COLS)
    cur.execute(f"SELECT id, {cols} FROM predictions WHERE id = ANY(%s) FOR UPDATE", (ids,))
    now = {row[0]: {c: _jsonable(v) for c, v in zip(COLS, row[1:])} for row in cur.fetchall()}
    drift = [c["id"] for c in changes if now.get(c["id"]) != c["before"]]
    if drift or len(now) != len(ids):
        conn.rollback()
        sys.exit(f"rows changed since the plan or missing: {drift or sorted(set(ids) - set(now))}; nothing written")
    stamp = dt.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    backup = os.path.join(out, f"backup_{stamp}.json.gz")
    with gzip.open(backup, "wt") as fh:
        json.dump({"script": SCRIPT_VERSION, "plan_sha256": confirm, "approved_by": approved_by,
                   "rows": [{"id": i, "before": now[i], "after": c["after"]} for i, c in
                            ((c["id"], c) for c in changes)]}, fh)
    sets = ", ".join(f"{c} = %s" for c in COLS)
    for c in changes:
        cur.execute(f"UPDATE predictions SET {sets} WHERE id = %s", [c["after"][k] for k in COLS] + [c["id"]])
        if cur.rowcount != 1:
            conn.rollback()
            sys.exit(f"update of {c['id']} touched {cur.rowcount} rows; nothing written")
    conn.commit()
    conn.close()
    res = {"written": len(changes), "backup": backup, "backup_sha256": _sha(backup), "at": stamp,
           "approved_by": approved_by}
    with open(os.path.join(out, f"apply_{stamp}.json"), "w") as fh:
        json.dump(res, fh, indent=1)
    return res


def undo(backup, approved_by):
    data = json.load(gzip.open(backup, "rt"))
    conn = _connect()
    conn.autocommit = False
    cur = conn.cursor()
    ids = [r["id"] for r in data["rows"]]
    cur.execute(f"SELECT id, {', '.join(COLS)} FROM predictions WHERE id = ANY(%s) FOR UPDATE", (ids,))
    now = {row[0]: {c: _jsonable(v) for c, v in zip(COLS, row[1:])} for row in cur.fetchall()}
    sets = ", ".join(f"{c} = %s" for c in COLS)
    restored, skipped = 0, []
    for r in data["rows"]:
        if now.get(r["id"]) != r["after"]:
            skipped.append(r["id"])
            continue
        cur.execute(f"UPDATE predictions SET {sets} WHERE id = %s", [r["before"][k] for k in COLS] + [r["id"]])
        restored += 1
    conn.commit()
    conn.close()
    return {"restored": restored, "skipped_changed_since": skipped, "approved_by": approved_by}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--db-cache", required=True)
    p.add_argument("--evidence-dir", required=True)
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
    if a.cmd == "plan":
        r = plan(os.path.expanduser(a.db_cache), os.path.expanduser(a.evidence_dir), os.path.expanduser(a.out))
    elif a.cmd == "apply":
        r = apply(os.path.expanduser(a.out), a.confirm, a.max_rows, a.approved_by)
    else:
        r = undo(os.path.expanduser(a.backup), a.approved_by)
    print(json.dumps(r, indent=1, default=str))


if __name__ == "__main__":
    main()
