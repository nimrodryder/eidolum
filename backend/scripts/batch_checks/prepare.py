"""Make the gate's input files from what the readers and judges already write.

    # 1. calls + verdict files from the typed files (no DB)
    python3 -m scripts.batch_checks.prepare from-typed \
        --typed new_calls_typed_v3.csv --details new_calls_passed_details.csv --out BATCH_IN

    # 2. text, prices, coin list and what is on the site (READ-ONLY DB session)
    DATABASE_URL=... python3 -m scripts.batch_checks.prepare db-context --calls BATCH_IN/calls.jsonl --out BATCH_IN

    # 3. the checks
    python3 -m scripts.batch_checks.gate run --calls BATCH_IN/calls.jsonl \
        --sources BATCH_IN/sources.csv --prices BATCH_IN/prices.csv --coins BATCH_IN/coins.txt \
        --on-site BATCH_IN/on_site.csv --stage-dir BATCH_IN --out BATCH_OUT

Verdicts made from these files carry context_scope "quote_window": the judges
read the quote and the text around it, not the whole video. Under the
whole-source rule they are held until a whole-video pass replaces them.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from scripts.batch_checks.gate import read_csv, read_jsonl, to_day, to_float  # noqa: E402

RESCUE_REASON = {"forecast": "forecast", "certain": "forecast", "valuation": "valuation",
                 "conditional": "conditional"}
TIER_REASON = {"certain": "certain", "conditional": "conditional",
               "valuation": "valuation", "needs_review": "needs_review"}


def from_typed(typed: str, details: str, out: str, scope: str = "quote_window") -> dict:
    os.makedirs(out, exist_ok=True)
    det = {r["key"]: r for r in read_csv(details)} if details else {}
    n = {"calls": 0, "judged": 0, "tiered": 0}
    os.makedirs(os.path.join(out, "judge_v32"), exist_ok=True)
    os.makedirs(os.path.join(out, "verify_v3"), exist_ok=True)
    os.makedirs(os.path.join(out, "rescue_v2"), exist_ok=True)
    fr = open(os.path.join(out, "rescue_v2", "verdicts.jsonl"), "w", encoding="utf-8")
    n["rescued"] = 0
    with open(os.path.join(out, "calls.jsonl"), "w", encoding="utf-8") as fc, \
            open(os.path.join(out, "judge_v32", "verdicts.jsonl"), "w", encoding="utf-8") as fj, \
            open(os.path.join(out, "verify_v3", "verdicts.jsonl"), "w", encoding="utf-8") as fv:
        for r in read_csv(typed):
            key = r.get("key") or r.get("prediction_id")
            d = det.get(key, {})
            target = to_float(r.get("target_fixed")) or to_float(d.get("target_fixed")) \
                or to_float(d.get("price_target")) or to_float(r.get("target_stored"))
            stated = to_float(d.get("stated_window_days"))
            days = stated if stated is not None else to_float(d.get("reader_default_window_days"))
            pub = d.get("publish_date") or r.get("publish_date") or ""
            call = {"key": key, "source": "youtube", "channel": r.get("channel", ""),
                    "prediction_id": r.get("prediction_id") or None,
                    "source_id": r.get("video_id") or key.split("#")[0],
                    "ticker": r.get("ticker", ""), "direction": r.get("stored_direction", ""),
                    "price_target": target, "timeframe_days": days,
                    # None = no window data (no details row), not "not stated".
                    "explicit_timeframe": (stated is not None) if d else None,
                    "verbatim_quote": r.get("quote", ""),
                    # The stored-transcript insert dates a call on the publish day.
                    "prediction_date": pub, "publish_date": pub}
            fc.write(json.dumps(call, ensure_ascii=False) + "\n")
            n["calls"] += 1
            status = (r.get("final_status") or "").strip()
            ftype = (r.get("final_type") or "").strip()
            tier = (r.get("verify_tier") or d.get("verify_tier") or "").strip()
            rescued = status.startswith("rescued") or ftype.startswith("rescued_")
            if rescued:
                # The "likely" group: passed the forecast filter, sat in review,
                # then the rescue read passed it. Its own group, never certain.
                why = ftype.replace("rescued_", "") if ftype.startswith("rescued_") else tier
                fr.write(json.dumps({"id": key, "reason": RESCUE_REASON.get(why, why),
                                     "context_scope": scope}) + "\n")
                n["rescued"] += 1
                tier = "needs_review"
            if status and status != "not_judged":
                fj.write(json.dumps({"id": key, "valid": rescued or status in ("passed", "needs_review"),
                                     "type": r.get("final_type") or "", "reason": r.get("reason", ""),
                                     "context_scope": scope}) + "\n")
                n["judged"] += 1
            if tier in TIER_REASON:
                fv.write(json.dumps({"id": key, "reason": TIER_REASON[tier],
                                     "context_scope": scope}) + "\n")
                n["tiered"] += 1
    fr.close()
    return n


def db_context(calls_path: str, out: str) -> dict:
    """Read-only DB export of what the gate needs for these calls."""
    from sqlalchemy import text as sql
    from scripts import read_stored_transcripts as rsr
    from crypto_prices import is_crypto
    calls = read_jsonl(calls_path)
    db = rsr._session(rsr._engine())
    vids = sorted({c["source_id"] for c in calls if c.get("source_id")})
    n = {"sources": 0, "prices": 0, "on_site": 0}
    with open(os.path.join(out, "sources.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source_id", "text", "title", "publish_date"])
        for i in range(0, len(vids), 500):
            for vid, title, pub, text in db.execute(sql(
                    "SELECT v.youtube_video_id, v.title, v.publish_date, t.transcript_text "
                    "FROM youtube_videos v JOIN video_transcripts t "
                    "ON t.video_id = v.youtube_video_id WHERE v.youtube_video_id = ANY(:v)"),
                    {"v": vids[i:i + 500]}).fetchall():
                w.writerow([vid, text or "", title or "", str(to_day(pub) or "")])
                n["sources"] += 1
    # Prices: one query per ticker for all its days (one lookup per call was
    # 32 minutes for ~9.8k calls). Same rule as preinsert_checks.close_on:
    # last close on or up to 7 days before the day, in that day's units.
    from datetime import timedelta
    from bisect import bisect_right
    days_by: dict[str, set] = {}
    for c in calls:
        t, day = (c.get("ticker") or "").upper(), to_day(c.get("publish_date"))
        if t and day:
            days_by.setdefault(t, set()).add(day)
    coins = set()
    with open(os.path.join(out, "prices.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ticker", "date", "close"])
        for t, days in sorted(days_by.items()):
            lo, hi = min(days) - timedelta(days=7), max(days)
            try:
                crypto = is_crypto(t)
                if crypto:
                    coins.add(t)
                    from services.price_fetch import crypto_table_symbol
                    bars = db.execute(sql(
                        "SELECT date, close FROM fmp_crypto_prices WHERE symbol = :s "
                        "AND date BETWEEN :a AND :b AND close > 0 ORDER BY date"),
                        {"s": crypto_table_symbol(t), "a": lo, "b": hi}).fetchall()
                    splits = []
                else:
                    bars = db.execute(sql(
                        "SELECT bar_date, close FROM price_bars WHERE ticker = :t "
                        "AND bar_date BETWEEN :a AND :b AND close > 0 ORDER BY bar_date"),
                        {"t": t, "a": lo, "b": hi}).fetchall()
                    splits = [(to_day(d), float(nu) / float(de)) for d, nu, de in db.execute(sql(
                        "SELECT date, numerator, denominator FROM fmp_splits WHERE symbol = :t "
                        "AND date > :a"), {"t": t, "a": lo}).fetchall() if nu and de]
            except Exception as e:  # a missing table must not stop the export
                print(f"price lookup failed for {t}: {e}", flush=True)
                db.rollback()
                continue
            bd = [to_day(x[0]) for x in bars]
            for day in sorted(days):
                i = bisect_right(bd, day) - 1
                if i < 0 or bd[i] < day - timedelta(days=7):
                    continue
                factor = 1.0
                for sd, r in splits:
                    if sd > day:
                        factor *= r
                w.writerow([t, day.isoformat(), float(bars[i][1]) * factor])
                n["prices"] += 1
    with open(os.path.join(out, "coins.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(sorted(coins)) + "\n")
    with open(os.path.join(out, "on_site.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "source_id", "ticker", "direction"])
        for i in range(0, len(vids), 500):
            for pid, vid, t, d in db.execute(sql(
                    "SELECT id, transcript_video_id, ticker, direction FROM predictions "
                    "WHERE transcript_video_id = ANY(:v)"),
                    {"v": [v[:11] for v in vids[i:i + 500]]}).fetchall():
                w.writerow([pid, vid, t, d])
                n["on_site"] += 1
    db.close()
    n["coins"] = len(coins)
    n["exported_utc"] = date.today().isoformat()
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("from-typed")
    t.add_argument("--typed", required=True)
    t.add_argument("--details", default="")
    t.add_argument("--out", required=True)
    t.add_argument("--scope", default="quote_window")
    c = sub.add_parser("db-context")
    c.add_argument("--calls", required=True)
    c.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    res = from_typed(a.typed, a.details, a.out, a.scope) if a.cmd == "from-typed" \
        else db_context(a.calls, a.out)
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
