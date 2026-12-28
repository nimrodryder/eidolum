"""Old YouTube calls stated as an index level: move them to the fund and
convert the level to the fund's price (his decision 2026-12-27, card
"Convert to the fund's price"; services/index_level.py does the math).

Modes:
  candidates --db-cache CACHE --out OUT          (files only, no DB)
      From the 12-27 read's part2 rows (YouTube rows on index funds and index
      symbols), lists every row the rule touches, with the level numbers its
      quote holds, so each level can be confirmed by hand.
  plan --db-cache CACHE --levels LEVELS.json --out OUT   (files only)
      LEVELS.json = {"<id>": <level number> | null | "clear"}; null = move
      an index-symbol row to the fund with no target; "clear" = a fund row
      whose stored target is an index level the speaker never stated (e.g.
      612842: 3800 from an EPS sentence) gets no target. Rows not listed are
      left out. A QQQ level is converted only when the quote names the
      Nasdaq-100, NDX or QQQ (services/index_level._fund_for).
      A row marked 'delisted' (index symbols have no prices, so the price job
      marked them) is moved to unresolved + deferred
      'rechecking:index_level_moved', so it is neither shown as a dead stock
      nor scored before a separate decision.
      Side check (v3): a converted target must sit on the call's side of the
      fund's close on the call date (last price_bars close within 7 days
      before it): above for bullish, below for bearish. Otherwise, or when no
      close is found, the row is skipped and listed, never written (found by
      606886: bullish, but 3,850 was below the S&P at the time). Scored rows (hit / near / miss) are left out and listed: changing
      their target is a re-score, a separate decision.
  apply --out OUT --confirm PLAN_SHA --max-rows N --approved-by MSG_ID
      One transaction: re-reads the rows FOR UPDATE, refuses if any planned
      column changed, converts each level with the ratio of the row's own
      prediction_date, writes a backup first, then updates ticker and
      target_price and adds a note to evaluation_summary.
  undo BACKUP --confirm-undo --approved-by MSG_ID

The address is taken from DATABASE_URL in the environment only.
"""
import argparse
import csv
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from services import index_level as il  # noqa: E402

SCRIPT_VERSION = "youtube_index_level_fix_2026_12_27 v3"
PLAN_COLS = ("ticker", "target_price", "outcome", "evaluation_deferred", "evaluation_deferred_reason")
WRITE_COLS = ("ticker", "target_price", "evaluation_summary", "outcome", "evaluation_deferred",
              "evaluation_deferred_reason")
MOVED_REASON = "rechecking:index_level_moved"
SCORED = ("hit", "near", "miss", "correct", "incorrect")
_NUM = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d{3,6})(?:\.\d+)?(?!\d|,\d)")
_YEAR = re.compile(r"^(?:19|20)\d{2}$")
_RANGE = re.compile(r"\b(\d{2})\s*(?:to|-)\s*(\d{4,5})\b")


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _jsonable(v):
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if hasattr(v, "is_finite"):
        return float(v)
    return v


def _rows(db_cache):
    op = gzip.open if db_cache.endswith(".gz") else open
    with op(db_cache, "rt") as fh:
        c = json.load(fh)
    return {int(r["id"]): r for r in (c.get("part2") or [])}


def level_numbers(quote, fund):
    """Numbers in the quote that can be the fund's index level (not years)."""
    q = (quote or "").replace("&amp;", "&")
    floor = il.INDEX_LEVEL_FLOOR.get(fund, 1200.0)
    out = []
    for m in _RANGE.finditer(q):                      # "75 to 7600" -> 7600
        out.append(float(m.group(2)))
    for m in _NUM.finditer(q):
        tok = m.group(1)
        if "," not in tok and _YEAR.match(tok):
            continue
        n = float(tok.replace(",", ""))
        if n >= floor and n not in out:
            out.append(n)
    return out


def _fund(r):
    tk = (r.get("ticker") or "").upper().lstrip("$")
    return il.INDEX_FUND.get(tk) or (tk if tk in il.FUND_INDEX else None), tk


def candidates(db_cache, out):
    os.makedirs(out, exist_ok=True)
    rows = _rows(db_cache)
    path = os.path.join(out, "candidates.csv")
    n = {"rows": 0, "touched": 0, "shown": 0, "scored": 0, "plain_nasdaq": 0, "one_level": 0, "several": 0,
         "none": 0}
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "ticker", "fund", "shown", "outcome", "deferred_reason", "target_price", "created_at",
                    "levels_in_quote", "suggested_level", "plain_nasdaq", "quote"])
        for rid, r in sorted(rows.items()):
            n["rows"] += 1
            fund, tk = _fund(r)
            if not fund:
                continue
            q = r.get("source_verbatim_quote") or r.get("exact_quote") or ""
            tgt = r.get("target_price")
            floor = il.INDEX_LEVEL_FLOOR[fund]
            on_symbol = tk in il.INDEX_FUND
            lv = level_numbers(q, fund)
            if not on_symbol and not (tgt is not None and float(tgt) >= floor) and not (tgt is None and lv):
                continue
            n["touched"] += 1
            n["shown"] += int(bool(r.get("shown")))
            n["scored"] += int((r.get("outcome") or "") in SCORED)
            nas = fund == "QQQ" and bool(il._NASDAQ_RE.search(q)) and not il._NDX_RE.search(q)
            n["plain_nasdaq"] += int(nas)
            sug = float(tgt) if tgt is not None and float(tgt) >= floor else (lv[0] if len(lv) == 1 else None)
            n["one_level" if len(lv) == 1 else ("several" if lv else "none")] += 1
            w.writerow([rid, tk, fund, bool(r.get("shown")), r.get("outcome"), r.get("evaluation_deferred_reason"),
                        tgt, r.get("created_at"), " ".join(f"{x:g}" for x in lv), sug, nas, q[:300]])
    res = {"script": SCRIPT_VERSION, "candidates": path, "sha256": _sha(path), "counts": n}
    json.dump(res, open(os.path.join(out, "candidates.json"), "w"), indent=1)
    return res


def plan(db_cache, levels_path, out):
    os.makedirs(out, exist_ok=True)
    rows = _rows(db_cache)
    levels = {int(k): v for k, v in json.load(open(levels_path)).items()}
    changes, left_out = [], []
    for rid, level in sorted(levels.items()):
        r = rows.get(rid)
        if r is None:
            left_out.append(f"{rid}: not in the cache")
            continue
        fund, tk = _fund(r)
        if not fund:
            left_out.append(f"{rid}: {tk} is not an index or index fund")
            continue
        if (r.get("outcome") or "") in SCORED:
            left_out.append(f"{rid}: already scored ({r.get('outcome')}); a re-score is a separate decision")
            continue
        q = r.get("source_verbatim_quote") or ""
        _f, why = il._fund_for(tk, q)
        if why and level is not None:
            left_out.append(f"{rid}: held ({why})")
            continue
        if level == "clear":
            tgt = r.get("target_price")
            if tk != fund or tgt is None or float(tgt) < il.INDEX_LEVEL_FLOOR[fund]:
                left_out.append(f"{rid}: 'clear' only for a fund row holding an index-level target")
                continue
        elif level is not None and float(level) < il.INDEX_LEVEL_FLOOR[fund]:
            left_out.append(f"{rid}: level {level} below the {fund} index floor")
            continue
        if level is None and tk == fund:
            left_out.append(f"{rid}: no level and already on the fund; nothing to do")
            continue
        before = {c: _jsonable(r.get(c)) for c in PLAN_COLS}
        changes.append({"id": rid, "ticker_before": tk, "fund": fund, "level": level,
                        "shown": bool(r.get("shown")), "before": before, "quote": q[:200]})
    p = os.path.join(out, "plan.json")
    with open(p, "w") as fh:
        json.dump({"script": SCRIPT_VERSION, "changes": changes}, fh, indent=1, sort_keys=True)
    res = {"script": SCRIPT_VERSION, "plan": p, "plan_sha256": _sha(p), "changes": len(changes),
           "with_level": sum(1 for c in changes if c["level"] is not None),
           "shown": sum(1 for c in changes if c["shown"]), "left_out": left_out}
    json.dump(res, open(os.path.join(out, "plan_result.json"), "w"), indent=1)
    return res


def _connect():
    import psycopg2
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set in the environment")
    return psycopg2.connect(url)


def apply(out, confirm, max_rows, approved_by):
    p = os.path.join(out, "plan.json")
    if _sha(p) != confirm:
        sys.exit("plan sha does not match --confirm; stopping")
    changes = json.load(open(p))["changes"]
    if not changes or len(changes) > max_rows:
        sys.exit(f"{len(changes)} changes, --max-rows {max_rows}; stopping")
    ids = [c["id"] for c in changes]
    conn = _connect()
    conn.autocommit = False
    cur = conn.cursor()
    cur.execute(f"SELECT id, {', '.join(PLAN_COLS)}, evaluation_summary, prediction_date, direction "
                f"FROM predictions WHERE id = ANY(%s) FOR UPDATE", (ids,))
    now, extra = {}, {}
    for row in cur.fetchall():
        now[row[0]] = {c: _jsonable(v) for c, v in zip(PLAN_COLS, row[1:1 + len(PLAN_COLS)])}
        extra[row[0]] = {"evaluation_summary": row[-3], "prediction_date": row[-2], "direction": row[-1]}
    drift = [c["id"] for c in changes if now.get(c["id"]) != c["before"]]
    if drift or len(now) != len(ids):
        conn.rollback()
        sys.exit(f"rows changed since the plan or missing: {drift or sorted(set(ids) - set(now))}; nothing written")
    writes, skipped = [], []
    for c in changes:
        e = extra[c["id"]]
        if c["level"] == "clear":
            tgt, note = None, (f"[index_level] target {c['before']['target_price']} was an index level not "
                               f"stated in the quote; cleared")
        elif c["level"] is None:
            tgt, note = None, f"[index_level] index {c['ticker_before']} stored on its fund {c['fund']}"
        else:
            r, month = il.ratio(c["fund"], e["prediction_date"])
            if r is None:
                skipped.append(f"{c['id']}: no ratio ({month})")
                continue
            tgt = round(float(c["level"]) * r, 2)
            cur.execute("SELECT close::float FROM price_bars WHERE ticker = %s AND bar_date <= %s::date "
                        "AND bar_date >= %s::date - 7 ORDER BY bar_date DESC LIMIT 1",
                        (c["fund"], e["prediction_date"], e["prediction_date"]))
            got = cur.fetchone()
            d = (e["direction"] or "").lower()
            if got is None:
                skipped.append(f"{c['id']}: no {c['fund']} close within 7 days before the call date")
                continue
            if (d == "bullish" and tgt <= got[0]) or (d == "bearish" and tgt >= got[0]):
                skipped.append(f"{c['id']}: {d} call, target {tgt:g} is on the wrong side of the {c['fund']} "
                               f"close {got[0]:g} on the call date")
                continue
            note = (f"[index_level] stated {float(c['level']):g} on the index = {c['fund']} {tgt:g} "
                    f"(fund/index ratio {r:.6f}, {month}; {c['fund']} close then {got[0]:g})")
        b = c["before"]
        if b["outcome"] == "delisted":
            state = {"outcome": "unresolved", "evaluation_deferred": True, "evaluation_deferred_reason": MOVED_REASON}
            note += "; was marked delisted only because the index symbol has no prices"
        else:
            state = {k: b[k] for k in ("outcome", "evaluation_deferred", "evaluation_deferred_reason")}
        summ = ((e["evaluation_summary"] + " ") if e["evaluation_summary"] else "") + note
        writes.append({"id": c["id"], "before": {"ticker": b["ticker"], "target_price": b["target_price"],
                                                 "evaluation_summary": e["evaluation_summary"],
                                                 "outcome": b["outcome"],
                                                 "evaluation_deferred": b["evaluation_deferred"],
                                                 "evaluation_deferred_reason": b["evaluation_deferred_reason"]},
                       "after": {"ticker": c["fund"], "target_price": tgt, "evaluation_summary": summ, **state}})
    stamp = dt.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    backup = os.path.join(out, f"backup_{stamp}.json.gz")
    with gzip.open(backup, "wt") as fh:
        json.dump({"script": SCRIPT_VERSION, "plan_sha256": confirm, "approved_by": approved_by,
                   "rows": writes}, fh)
    sets = ", ".join(f"{k} = %s" for k in WRITE_COLS)
    for w_ in writes:
        cur.execute(f"UPDATE predictions SET {sets} WHERE id = %s",
                    tuple(w_["after"][k] for k in WRITE_COLS) + (w_["id"],))
        if cur.rowcount != 1:
            conn.rollback()
            sys.exit(f"update of {w_['id']} touched {cur.rowcount} rows; nothing written")
    conn.commit()
    conn.close()
    res = {"written": len(writes), "skipped": skipped, "backup": backup, "backup_sha256": _sha(backup),
           "at": stamp, "approved_by": approved_by,
           "targets": {w_["id"]: [w_["after"]["ticker"], w_["after"]["target_price"]] for w_ in writes}}
    json.dump(res, open(os.path.join(out, f"apply_{stamp}.json"), "w"), indent=1)
    return res


def undo(backup, approved_by):
    data = json.load(gzip.open(backup, "rt"))
    conn = _connect()
    conn.autocommit = False
    cur = conn.cursor()
    ids = [r["id"] for r in data["rows"]]
    cur.execute(f"SELECT id, {', '.join(WRITE_COLS)} FROM predictions WHERE id = ANY(%s) FOR UPDATE", (ids,))
    now = {row[0]: {k: _jsonable(v) for k, v in zip(WRITE_COLS, row[1:])} for row in cur.fetchall()}
    sets = ", ".join(f"{k} = %s" for k in WRITE_COLS)
    restored, skipped = 0, []
    for r in data["rows"]:
        if now.get(r["id"]) != r["after"]:
            skipped.append(r["id"])
            continue
        b = r["before"]
        cur.execute(f"UPDATE predictions SET {sets} WHERE id = %s", tuple(b[k] for k in WRITE_COLS) + (r["id"],))
        restored += 1
    conn.commit()
    conn.close()
    return {"restored": restored, "skipped_changed_since": skipped, "approved_by": approved_by}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("candidates")
    c.add_argument("--db-cache", required=True)
    c.add_argument("--out", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--db-cache", required=True)
    p.add_argument("--levels", required=True)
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
    if a.cmd == "candidates":
        r = candidates(x(a.db_cache), x(a.out))
    elif a.cmd == "plan":
        r = plan(x(a.db_cache), x(a.levels), x(a.out))
    elif a.cmd == "apply":
        r = apply(x(a.out), a.confirm, a.max_rows, a.approved_by)
    else:
        r = undo(x(a.backup), a.approved_by)
    print(json.dumps(r, indent=1, default=str))


if __name__ == "__main__":
    main()
