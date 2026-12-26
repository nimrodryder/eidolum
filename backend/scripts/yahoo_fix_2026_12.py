"""Write the scores that Yahoo, as a second price source, shows to be wrong.

Follows bad_bar_yahoo_check.py (read only). Two kinds of rows:
  yahoo    a scored call whose stored verdict or return Yahoo contradicts. New
           values: re-scored on price_bars when that agrees with Yahoo (same
           verdict, return within 1 point), else on Yahoo when Yahoo and
           price_bars agree on the normal days around the call (>= 90%).
  restore  a call the 26 Dec early-score fix changed although Yahoo shows the
           OLD value was right (e.g. SITM, a split missing from fmp_splits).
           Values come back from that write's backup, only if Yahoo confirms
           them (same verdict, return within 1 point; entry within 3% for an
           unscored call).
Everything else is left as it is and listed with its reason.

    plan  OUT --ids IDS.txt --bad-bars BAD.csv --yahoo-dir DIR [--restore-ids R.txt
          --esf-backup BACKUP.json.gz] [--skip-ids S.txt] [--db-cache FILE] [--files-only]
    apply OUT <same inputs> --confirm SHA --max-calls N --max-flips N
          [--apply --approved-by <message id>]
    undo  BACKUP --confirm-undo --approved-by <message id> --apply

Yahoo answers come only from --yahoo-dir (the cache of the read-only run):
no network. apply re-plans, refuses if anything changed, writes a backup,
updates predictions (outcome, actual_return, alpha, entry_price,
evaluation_summary) in one transaction and checks every row before commit.
Prices are never printed.
"""
import argparse
import csv
import gzip
import hashlib
import json
import os
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

import scored_before_close_readonly as sbc  # noqa: E402
import bad_bar_yahoo_check as ybc  # noqa: E402

TOL_RET = 1.0
AGREE_FOR_YAHOO = 0.90
ENTRY_TOL = 0.03
ANCHOR_TOL = 0.02
DEFER_REASON = "rechecking_price"   # "Being re-checked" badge; counts nowhere (prediction_visibility.not_rechecking_sql)
DEFER_WHEN = {"no Yahoo data", "Yahoo and table disagree", "table differs and agreement under 90%",
              "no Yahoo price near the dates"}
PLAN_COLS = ["id", "ticker", "action", "source", "old_outcome", "old_return", "old_alpha", "old_entry",
             "new_outcome", "new_return", "new_alpha", "new_entry", "new_summary", "yahoo_outcome",
             "yahoo_return", "agree_share", "old_deferred", "old_deferred_reason", "new_deferred",
             "new_deferred_reason"]
LEFT_COLS = ["id", "ticker", "action", "reason"]


def read_ids(path):
    if not path:
        return []
    out = []
    for line in open(path):
        s = line.split("#")[0].strip()
        if s:
            out.append(int(s))
    if len(out) != len(set(out)):
        raise SystemExit(f"STOP: {path} lists an id twice")
    return out


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


def fmt(x, nd=4):
    if x is None or x == "":
        return ""
    return f"{float(x):.{nd}f}"


def same_score(a_out, a_ret, b_out, b_ret):
    return a_out == b_out and a_ret is not None and b_ret is not None and abs(a_ret - b_ret) <= TOL_RET


def fns():
    from services.verdict_rule import verdict
    from services.eval_caps import bounded_return
    from services.call_alpha import call_alpha
    from jobs.historical_evaluator import _build_summary
    return verdict, bounded_return, call_alpha, _build_summary


def score(p, series, f):
    verdict, bounded_return, call_alpha, build_summary = f
    pdt, edt = sbc._d(p["prediction_date"]), sbc._d(p["evaluation_date"])
    s = sbc.S(series)
    x_d, x = s.closest(edt)
    e_d, e = s.closest(pdt)
    if x is None:
        return None
    ref = sbc._f(p["entry_price"])
    if e and e > 0 and (not ref or ref <= 0 or abs(ref - e) / e > 0.02):
        ref = e
    if not ref or ref <= 0:
        return None
    out, raw, tused = verdict(p["direction"], ref, x, sbc._f(p["target_price"]), p["window_days"])
    ret = bounded_return(-raw if p["direction"] == "bearish" else raw, p["window_days"])
    spy = sbc._f(p["sp500_return"])
    alpha = call_alpha(p["direction"], ret, spy) if spy is not None else sbc._f(p["alpha"])
    return {"outcome": out, "ret": ret, "alpha": alpha, "entry": ref, "exit": x,
            "summary": build_summary(p["tk"], p["direction"], out, ref, x, tused, ret)}


def anchored(p, cs):
    """True when the call's own stored entry is within 2% of Yahoo's call-scale close
    nearest the call date: same instrument, same scale, whatever price_bars holds."""
    e = sbc._f(p["entry_price"])
    d, c = sbc.S(cs).closest(sbc._d(p["prediction_date"]))
    return bool(e and c and abs(e / c - 1) <= ANCHOR_TOL)


def load_inputs(a):
    ids = read_ids(a.ids)
    rids = read_ids(a.restore_ids)
    skip = set(read_ids(a.skip_ids))
    both = set(ids) & set(rids)
    if both:
        raise SystemExit(f"STOP: ids in both --ids and --restore-ids: {sorted(both)[:10]}")
    bk = {}
    if rids:
        if not a.esf_backup:
            raise SystemExit("STOP: --restore-ids needs --esf-backup")
        with gzip.open(a.esf_backup, "rt") as fh:
            js = json.load(fh)
        bk = {int(r["id"]): r for r in js["predictions"]}
        miss = [i for i in rids if i not in bk]
        if miss:
            raise SystemExit(f"STOP: restore ids not in the backup: {miss[:10]}")
        print(f"esf backup {a.esf_backup} sha256 {sha256(a.esf_backup)} plan {js.get('plan_sha', '')[:12]}")
    bad = ybc.read_csv(a.bad_bars, ybc.BAD_COLS)
    print(f"ids {len(ids)} (sha256 {sha256(a.ids)}), restore {len(rids)}, skip {len(skip)}, "
          f"bad-bars {len(bad)} rows (sha256 {sha256(a.bad_bars)})", flush=True)
    return ids, rids, skip, bk, bad


def build_plan(a):
    ids, rids, skip, bk, bad = load_inputs(a)
    if a.files_only:
        return None
    f = fns()
    all_ids = sorted(set(ids) | set(rids))
    if a.db_cache and os.path.exists(a.db_cache):
        js = json.load(open(a.db_cache))
        if sorted(js["ids"]) != all_ids:
            raise SystemExit("STOP: --db-cache was written for other ids")
        preds = {int(k): v for k, v in js["preds"].items()}
        table = {tk: {date.fromisoformat(d): c for d, c in b.items()} for tk, b in js["table"].items()}
        print(f"db-cache {a.db_cache}: {len(preds)} calls, no database", flush=True)
    else:
        preds, table = ybc.read_db(all_ids)
        if a.db_cache:
            json.dump({"ids": all_ids, "preds": {str(k): v for k, v in preds.items()},
                       "table": {tk: {str(d): c for d, c in b.items()} for tk, b in table.items()}},
                      open(a.db_cache, "w"), default=str)
    if a.db_cache and os.path.exists(a.db_cache) and "deferred" in json.load(open(a.db_cache)):
        dfr = {int(k): tuple(v) for k, v in json.load(open(a.db_cache))["deferred"].items()}
    else:
        con = sbc.connect()
        cur = con.cursor()
        cur.execute("""SELECT id, COALESCE(evaluation_deferred, FALSE), evaluation_deferred_reason
                         FROM predictions WHERE id = ANY(%s)""", (all_ids,))
        dfr = {r[0]: (bool(r[1]), r[2]) for r in cur.fetchall()}
        con.rollback()
        con.close()
        if a.db_cache:
            js = json.load(open(a.db_cache))
            js["deferred"] = {str(k): list(v) for k, v in dfr.items()}
            json.dump(js, open(a.db_cache, "w"), default=str)
    cand = {}
    for r in bad:
        d0, d1 = date.fromisoformat(r["first_bad"]), date.fromisoformat(r["last_bad"])
        while d0 <= d1:
            cand.setdefault(r["ticker"].upper(), set()).add(d0)
            d0 += timedelta(days=1)
    ycache, stats = {}, Counter()
    plan, left = [], []

    def leave(cid, tk, action, why, p=None):
        od, odr = dfr.get(cid, (False, None))
        if a.defer_left and p is not None and why in DEFER_WHEN and action == "yahoo":
            if od:
                why = f"{why}; already deferred ({odr})"
            else:
                scored = p["outcome"] in sbc.SCORED
                stats[f"defer: planned ({why})"] += 1
                if scored:
                    stats[f"verdict {p['outcome']}->unresolved"] += 1
                plan.append({"id": cid, "ticker": tk, "action": "defer", "source": f"price review: {why}",
                             "old_outcome": p["outcome"], "old_return": fmt(sbc._f(p["actual_return"]), 2),
                             "old_alpha": fmt(sbc._f(p["alpha"])), "old_entry": fmt(sbc._f(p["entry_price"]), 6),
                             "new_outcome": "unresolved" if scored else p["outcome"],
                             "new_return": fmt(sbc._f(p["actual_return"]), 2), "new_alpha": fmt(sbc._f(p["alpha"])),
                             "new_entry": fmt(sbc._f(p["entry_price"]), 6), "new_summary": "",
                             "yahoo_outcome": "", "yahoo_return": "", "agree_share": "",
                             "old_deferred": od, "old_deferred_reason": odr or "",
                             "new_deferred": True, "new_deferred_reason": DEFER_REASON})
                return
        left.append({"id": cid, "ticker": tk, "action": action, "reason": why})
        stats[f"{action}: left ({why})"] += 1

    for cid in all_ids:
        action = "restore" if cid in rids else "yahoo"
        p = preds.get(cid)
        if p is None:
            leave(cid, "", action, "call not found")
            continue
        tk = p["tk"]
        if cid in skip:
            leave(cid, tk, action, "in another plan (--skip-ids)")
            continue
        if tk in ybc.COIN_LETTERS or (p.get("sector") or "") == "Crypto":
            leave(cid, tk, action, "coin letters")
            continue
        if tk not in ycache:
            ycache[tk] = ybc.fetch_yahoo(tk, date(1990, 1, 1), date.today(), a.out, a.yahoo_dir, stats)
        ys = ycache[tk]
        if not ys:
            leave(cid, tk, action, "no Yahoo data", p)
            continue
        pdt, edt = sbc._d(p["prediction_date"]), sbc._d(p["evaluation_date"])
        cs = ybc.call_scale(ys, pdt)
        n_days, share, _ = ybc.agreement(table.get(tk, {}), ys, (pdt, edt), cand.get(tk, set()))
        scored = p["outcome"] in sbc.SCORED
        old = {"outcome": p["outcome"], "ret": sbc._f(p["actual_return"]), "alpha": sbc._f(p["alpha"]),
               "entry": sbc._f(p["entry_price"])}
        y = score(p, cs, f) if scored else None
        row = None
        if action == "restore":
            b = bk[cid]
            b_ret, b_entry = sbc._f(b["actual_return"]), sbc._f(b["entry_price"])
            if b["outcome"] == old["outcome"] and b_ret == old["ret"] and b_entry == old["entry"] \
                    and (sbc._f(b["alpha"]) == old["alpha"]):
                leave(cid, tk, action, "already as in the backup")
                continue
            if scored or b["outcome"] in sbc.SCORED:
                pb = dict(p, entry_price=b_entry, outcome=b["outcome"])
                yb = score(pb, cs, f)
                if not yb or not same_score(yb["outcome"], yb["ret"], b["outcome"], b_ret):
                    if y and anchored(p, cs) and not same_score(y["outcome"], y["ret"], old["outcome"], old["ret"]):
                        row = dict(y, source="Yahoo, matches the stored entry (backup not reproduced)")
                    else:
                        leave(cid, tk, action, "Yahoo does not confirm the backup value")
                        continue
                else:
                    y = yb
            else:
                ye_d, ye = sbc.S(cs).closest(pdt)
                if not ye or not b_entry or abs(b_entry / ye - 1) > ENTRY_TOL:
                    leave(cid, tk, action, "Yahoo does not confirm the backup entry")
                    continue
            if row is None:
                row = {"source": "esf backup, Yahoo confirms", "outcome": b["outcome"], "ret": b_ret,
                       "alpha": sbc._f(b["alpha"]), "entry": b_entry, "summary": b["evaluation_summary"]}
        else:
            if not scored:
                leave(cid, tk, action, f"not scored ({p['outcome']})")
                continue
            if y is None:
                leave(cid, tk, action, "no Yahoo price near the dates", p)
                continue
            anchor = a.anchor and anchored(p, cs)
            if share is None or share < ybc.AGREE_SHARE:
                if not anchor:
                    leave(cid, tk, action, "Yahoo and table disagree", p)
                    continue
            if same_score(y["outcome"], y["ret"], old["outcome"], old["ret"]):
                leave(cid, tk, action, "stored right")
                continue
            t = score(p, table.get(tk, {}), f)
            if share is not None and share >= ybc.AGREE_SHARE and t \
                    and same_score(t["outcome"], t["ret"], y["outcome"], y["ret"]):
                row = dict(t, source="price_bars, Yahoo agrees")
            elif share is not None and share >= AGREE_FOR_YAHOO:
                row = dict(y, source="Yahoo (price_bars differs)")
            elif anchor:
                row = dict(y, source="Yahoo, matches the stored entry")
            else:
                leave(cid, tk, action, "table differs and agreement under 90%", p)
                continue
        stats[f"{action}: planned ({row['source']})"] += 1
        if row["outcome"] != old["outcome"]:
            stats[f"verdict {old['outcome']}->{row['outcome']}"] += 1
        plan.append({"id": cid, "ticker": tk, "action": action, "source": row["source"],
                     "old_outcome": old["outcome"], "old_return": fmt(old["ret"], 2),
                     "old_alpha": fmt(old["alpha"]), "old_entry": fmt(old["entry"], 6),
                     "new_outcome": row["outcome"], "new_return": fmt(row["ret"], 2),
                     "new_alpha": fmt(row["alpha"]), "new_entry": fmt(row["entry"], 6),
                     "new_summary": row.get("summary") or "",
                     "yahoo_outcome": y["outcome"] if y else "", "yahoo_return": fmt(y["ret"], 2) if y else "",
                     "agree_share": "" if share is None else share,
                     "old_deferred": dfr.get(cid, (False, None))[0], "old_deferred_reason": dfr.get(cid, (False, None))[1] or "",
                     "new_deferred": dfr.get(cid, (False, None))[0], "new_deferred_reason": dfr.get(cid, (False, None))[1] or ""})
    return plan, left, stats


def write_plan(out, plan, left, stats):
    os.makedirs(out, exist_ok=True)
    pp = os.path.join(out, "plan.csv")
    with open(pp, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=PLAN_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(plan, key=lambda r: r["id"]))
    with open(os.path.join(out, "left.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=LEFT_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(left, key=lambda r: r["id"]))
    sha = sha256(pp)
    flips = sum(1 for r in plan if r["new_outcome"] != r["old_outcome"] and r["action"] != "defer")
    nd = sum(1 for r in plan if r["action"] == "defer")
    lines = ["yahoo_fix_2026_12 plan (tool-run, read only)",
             f"planned rows {len(plan)} (verdict changes {flips}, put under price review {nd}), left {len(left)}"]
    lines += [f"  {k}: {v}" for k, v in sorted(stats.items())]
    lines.append(f"PLAN_SHA256 {sha}")
    txt = "\n".join(lines) + "\n"
    open(os.path.join(out, "summary.txt"), "w").write(txt)
    print(txt, flush=True)
    return sha


def read_plan(out):
    with open(os.path.join(out, "plan.csv"), newline="") as fh:
        return list(csv.DictReader(fh))


def _f(s):
    return float(s) if s not in ("", None) else None


def cmd_plan(a):
    got = build_plan(a)
    if got is None:
        print("files-only: stop before the database")
        return
    write_plan(a.out, *got)


def cmd_apply(a):
    import psycopg2
    import psycopg2.extras
    sha_file = sha256(os.path.join(a.out, "plan.csv"))
    if sha_file != a.confirm:
        raise SystemExit(f"REFUSED: plan.csv sha {sha_file} != --confirm {a.confirm}")
    out0, a.out = a.out, a.out.rstrip("/") + "_recheck"
    a.db_cache = None
    sha_now = write_plan(a.out, *build_plan(a))
    a.out = out0
    if sha_now != a.confirm:
        raise SystemExit(f"REFUSED: the database changed since the plan (now {sha_now})")
    plan = read_plan(a.out)
    flips = sum(1 for r in plan if r["new_outcome"] != r["old_outcome"] and r["action"] != "defer")
    nd = sum(1 for r in plan if r["action"] == "defer")
    for name, have, cap in (("rows", len(plan), a.max_calls), ("verdict changes", flips, a.max_flips),
                            ("rows put under price review", nd, a.max_defer)):
        if have > cap:
            raise SystemExit(f"REFUSED: plan has {have} {name}, above the approved limit {cap}; nothing written")
    print(f"re-plan matches ({sha_now}): rows {len(plan)}, verdict changes {flips}", flush=True)
    if not a.apply:
        print("DRY RUN: nothing written (add --apply --approved-by <id>)")
        return
    if not a.approved_by:
        raise SystemExit("REFUSED: --approved-by <message id of Nimrod's typed approval> is required")
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url or ".railway.internal" in url:
        raise SystemExit("need the public database address (railway run -s Postgres)")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    print(f"apply start {stamp}, plan {a.confirm}, approved by {a.approved_by}", flush=True)
    con = psycopg2.connect(url)
    con.set_session(readonly=False, autocommit=False)
    cur = con.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        cur.execute("SET statement_timeout = '120s'")
        ids = [int(r["id"]) for r in plan]
        cur.execute("""SELECT id, outcome, actual_return, alpha, entry_price, evaluation_summary,
                              evaluation_deferred, evaluation_deferred_reason
                         FROM predictions WHERE id = ANY(%s) ORDER BY id FOR UPDATE""", (ids,))
        bk = {"stamp": stamp, "plan_sha": a.confirm, "approved_by": a.approved_by,
              "predictions": [dict(r) for r in cur.fetchall()]}
        if len(bk["predictions"]) != len(ids):
            raise RuntimeError(f"found {len(bk['predictions'])} of {len(ids)} rows")
        bpath = os.path.join(a.out, f"backup_{stamp}.json.gz")
        with gzip.open(bpath, "wt") as fh:
            json.dump(bk, fh, default=str)
        print(f"backup written: {bpath} sha256 {sha256(bpath)} ({len(ids)} rows)", flush=True)
        vals = [(int(r["id"]), r["new_outcome"], _f(r["new_return"]), _f(r["new_alpha"]), _f(r["new_entry"]),
                 r["new_summary"] or None) for r in plan]
        sv = [v for v, r in zip(vals, plan) if r["action"] != "defer"]
        dv = [(int(r["id"]), r["new_outcome"], r["new_deferred_reason"]) for r in plan if r["action"] == "defer"]
        if sv:
            psycopg2.extras.execute_values(cur, """
                UPDATE predictions p SET outcome = v.o, actual_return = v.r::float, alpha = v.a::float,
                       entry_price = v.e::float, evaluation_summary = COALESCE(v.s, p.evaluation_summary)
                  FROM (VALUES %s) AS v(id, o, r, a, e, s) WHERE p.id = v.id""", sv, page_size=1000)
            if cur.rowcount != len(sv):
                raise RuntimeError(f"updated {cur.rowcount} rows, {len(sv)} expected")
        if dv:
            psycopg2.extras.execute_values(cur, """
                UPDATE predictions p SET outcome = v.o, evaluation_deferred = TRUE, evaluation_deferred_reason = v.rs
                  FROM (VALUES %s) AS v(id, o, rs) WHERE p.id = v.id""", dv, page_size=1000)
            if cur.rowcount != len(dv):
                raise RuntimeError(f"deferred {cur.rowcount} rows, {len(dv)} expected")
        cur.execute("""SELECT id, outcome, actual_return, alpha, entry_price, evaluation_deferred,
                              evaluation_deferred_reason FROM predictions WHERE id = ANY(%s)""", (ids,))
        now = {r["id"]: r for r in cur.fetchall()}
        bad = 0
        for i, o, r_, al, e, _ in vals:
            n = now[i]
            for have, want in ((n["actual_return"], r_), (n["alpha"], al), (n["entry_price"], e)):
                if (have is None) != (want is None) or (want is not None and abs(float(have) - want) > 1e-6):
                    bad += 1
            if n["outcome"] != o:
                bad += 1
        for i, o, rs in dv:
            if not now[i]["evaluation_deferred"] or now[i]["evaluation_deferred_reason"] != rs:
                bad += 1
        if bad:
            raise RuntimeError(f"after-check: {bad} values differ from the plan; rolled back")
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()
    print(f"APPLIED {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}: {len(plan)} rows, verdict changes {flips}; "
          f"after-check passed. Undo: undo {bpath} --confirm-undo --approved-by <id> --apply")


def cmd_undo(a):
    import psycopg2
    import psycopg2.extras
    with gzip.open(a.backup, "rt") as fh:
        bk = json.load(fh)
    print(f"backup {a.backup} (plan {bk['plan_sha'][:12]}): {len(bk['predictions'])} rows")
    if not (a.apply and a.confirm_undo and a.approved_by):
        print("DRY RUN: nothing written (needs --confirm-undo --approved-by <id> --apply)")
        return
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url or ".railway.internal" in url:
        raise SystemExit("need the public database address (railway run -s Postgres)")
    con = psycopg2.connect(url)
    con.set_session(readonly=False, autocommit=False)
    cur = con.cursor()
    try:
        psycopg2.extras.execute_values(cur, """
            UPDATE predictions p SET outcome = v.o, actual_return = v.r::float, alpha = v.a::float,
                   entry_price = v.e::float, evaluation_summary = v.s,
                   evaluation_deferred = CASE WHEN v.hd THEN v.d::boolean ELSE p.evaluation_deferred END,
                   evaluation_deferred_reason = CASE WHEN v.hd THEN v.dr ELSE p.evaluation_deferred_reason END
              FROM (VALUES %s) AS v(id, o, r, a, e, s, hd, d, dr) WHERE p.id = v.id""",
            [(r["id"], r["outcome"], r["actual_return"], r["alpha"], r["entry_price"], r["evaluation_summary"],
              "evaluation_deferred" in r, r.get("evaluation_deferred"), r.get("evaluation_deferred_reason"))
             for r in bk["predictions"]], page_size=1000)
        if cur.rowcount != len(bk["predictions"]):
            raise RuntimeError(f"undo: {cur.rowcount} rows, {len(bk['predictions'])} expected")
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()
    print(f"UNDONE {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}, approved by {a.approved_by}")


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "apply"):
        p = sp.add_parser(name)
        p.add_argument("out")
        p.add_argument("--ids", required=True)
        p.add_argument("--bad-bars", required=True)
        p.add_argument("--yahoo-dir", required=True)
        p.add_argument("--restore-ids")
        p.add_argument("--esf-backup")
        p.add_argument("--skip-ids")
        p.add_argument("--db-cache")
        p.add_argument("--files-only", action="store_true")
        p.add_argument("--anchor", action="store_true",
                       help="also trust Yahoo when the call's own stored entry matches it within 2%%")
        p.add_argument("--defer-left", action="store_true",
                       help="unverifiable scored rows: evaluation_deferred, reason rechecking_price, outcome unresolved")
        if name == "apply":
            p.add_argument("--confirm", required=True)
            p.add_argument("--max-calls", type=int, required=True)
            p.add_argument("--max-flips", type=int, required=True)
            p.add_argument("--max-defer", type=int, default=0)
            p.add_argument("--apply", action="store_true")
            p.add_argument("--approved-by")
    u = sp.add_parser("undo")
    u.add_argument("backup")
    u.add_argument("--confirm-undo", action="store_true")
    u.add_argument("--approved-by")
    u.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    if a.cmd == "plan":
        cmd_plan(a)
    elif a.cmd == "apply":
        cmd_apply(a)
    else:
        cmd_undo(a)


if __name__ == "__main__":
    main()
