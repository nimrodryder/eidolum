"""Does each YouTube call's stored quote sit at its stored second? (2026-12-27)

Read-only count for two faults found on Gareth Soloway's calls:
  1. quote and second apart (785826: stored second 4:12 is the "7,500-7,600"
     sentence; the stored quote was said at 2:56, shown as word_level 1.000).
     Cause: the representativeness guard swapped the quote and kept the old
     timing (fixed in jobs/quote_swap_check.py).
  2. an index level put on its ETF (785833: "75 to 7600 on the S&P" stored on
     SPY with no target) or on an index symbol that has no prices (785826 SPX).

Part 1 covers every YouTube call whose video has a caption-time evidence file
(EVIDENCE_DIR/segments/XX/ID.json.gz, first capture). For each it places the
STORED quote again with the live matcher (jobs.timestamp_matcher, no API
call) and compares with the stored second:
  ok          placed within 20 s of the stored second
  apart       placed more than 20 s away (fault 1)
  not_placed  the matcher cannot place the stored quote at all
  no_second   the row has no stored second
It also says whether the quote is in the captions word for word (the rule of
draft PR 205) and whether it is inside the +-20 s window of the stored second.
Part 2 covers every YouTube call whose quote names an index with a level.

  python3 scripts/youtube_quote_time_check_2026_12_27.py files --evidence-dir DIR --out OUT   # no DB
  railway run --service Postgres -- bash -c 'export DATABASE_URL="$DATABASE_PUBLIC_URL"; \\
      exec python3 scripts/youtube_quote_time_check_2026_12_27.py read --evidence-dir DIR --out OUT'

``read`` refuses unless the session is read-only, runs at most --max-minutes
(default 25), writes partial files every 200 rows, and reads the database in
two bulk queries. ``--db-cache FILE`` re-runs part 1 and 2 from the rows the
last read saved, with no database.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import glob
import gzip
import hashlib
import json
import os
import random
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

SCRIPT_VERSION = "2026-12-27.1"
MAX_SHIFT_SEC = 20
INDEX_RE = re.compile(r"\b(s\s*&\s*p|s\s+and\s+p|spx|spy|es\b|nasdaq|ndx|qqq|nq\b|dow|djia|russell|iwm)", re.I)
LEVEL_RE = re.compile(r"\b\d{1,2}(?:,\d{3})+\b|\b\d{4,6}\b|\b\d{2}\s*(?:to|-)\s*\d{4,5}\b")
INDEX_ETFS = ("SPY", "VOO", "IVV", "QQQ", "DIA", "IWM")
INDEX_SYMBOLS = ("SPX", "^GSPC", "GSPC", "NDX", "^NDX", "DJI", "^DJI", "DJIA", "RUT", "^RUT", "ES", "NQ", "YM", "RTY")
VID_RE = re.compile(r"(?:v=|youtu\.be/|/shorts/|/live/)([A-Za-z0-9_-]{11})")


def log(msg):
    print(f"[{dt.datetime.now(dt.timezone.utc).strftime('%H:%M:%SZ')}] {msg}", flush=True)


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ---- evidence files ---------------------------------------------------------
def index_evidence(evidence_dir):
    """{video_id: first-capture path}, {video_id: n later captures}."""
    first, later = {}, {}
    for p in glob.glob(os.path.join(os.path.expanduser(evidence_dir), "segments", "*", "*.json.gz")):
        name = os.path.basename(p)[:-len(".json.gz")]
        vid = name.split(".")[0]
        if len(vid) != 11:
            continue
        if name == vid:
            first[vid] = p
        else:
            later[vid] = later.get(vid, 0) + 1
    return first, later


def load_transcript(path):
    """transcript_data in the shape the matcher takes, from one evidence file."""
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        rec = json.load(fh)
    segs = [{"start_ms": int(r[0]), "duration_ms": int(r[1]), "text": str(r[2])} for r in rec.get("segments") or []]
    words = rec.get("words") or None
    if words:
        words = [{"start_ms": int(w[0]), "text": str(w[1])} for w in words]
    return {"segments": segs, "words": words,
            "has_word_level": bool(rec.get("has_word_level")) and bool(words),
            "text": re.sub(r"\s+", " ", " ".join(s["text"] for s in segs)).strip(),
            "captured_at": rec.get("captured_at")}


def _norm(s):
    return " ".join(re.sub(r"[^\w\s]", " ", (s or "").lower()).split())


def window_text(td, sec, half=MAX_SHIFT_SEC):
    lo, hi = (sec - half) * 1000, (sec + half) * 1000
    return " ".join(s["text"] for s in td["segments"] if lo <= s["start_ms"] <= hi)


def check_row(r, td, matcher):
    q = r.get("source_verbatim_quote") or ""
    stored = r.get("source_timestamp_seconds")
    out = {"in_captions_exact": bool(q) and len(_norm(q).split()) >= 4 and _norm(q) in _norm(td["text"])}
    if not q.strip():
        out.update(status="no_quote", placed_sec=None, placed_method=None, placed_conf=None, shift_sec=None,
                   in_window_exact=None)
        return out
    sec, method, conf = matcher(q, td, enable_two_pass=False)
    out.update(placed_sec=sec, placed_method=method, placed_conf=conf)
    if stored is None:
        out.update(status="no_second", shift_sec=None, in_window_exact=None)
        return out
    out["in_window_exact"] = _norm(q) in _norm(window_text(td, int(stored)))
    if sec is None:
        out.update(status="not_placed", shift_sec=None)
    else:
        shift = int(sec) - int(stored)
        out.update(shift_sec=shift, status="ok" if abs(shift) <= MAX_SHIFT_SEC else "apart")
    return out


def index_fault(r):
    """None, or the kind of index fault the row shows."""
    tk = (r.get("ticker") or "").upper()
    if tk in INDEX_SYMBOLS:        # no price series: never scored, whatever the quote says
        return "index_symbol_no_prices"
    q = r.get("source_verbatim_quote") or r.get("exact_quote") or ""
    if not INDEX_RE.search(q) or not LEVEL_RE.search(q):
        return None
    tgt = r.get("target_price")
    if tk in INDEX_ETFS:
        if tgt is None:
            return "level_on_etf_target_dropped"
        try:
            if float(tgt) >= 1200:
                return "level_on_etf_target_kept"
        except (TypeError, ValueError):
            pass
        return None
    return None


# ---- modes -----------------------------------------------------------------
def files_mode(evidence_dir, out, sample=300, seed=2712):
    """No DB. Proves every file loads and the matcher places real caption
    stretches back at their own time."""
    from jobs.timestamp_matcher import match_quote_to_timestamp as matcher
    os.makedirs(out, exist_ok=True)
    first, later = index_evidence(evidence_dir)
    bad, probes, hits, near = [], 0, 0, 0
    rng = random.Random(seed)
    for vid, p in sorted(first.items()):
        try:
            td = load_transcript(p)
        except Exception as e:
            bad.append([vid, f"{type(e).__name__}: {e}"])
            continue
        w = td["words"] or []
        if len(w) < 40 or probes >= sample:
            continue
        for _ in range(2):
            i = rng.randrange(0, len(w) - 14)
            q = " ".join(x["text"].strip() for x in w[i:i + 12])
            sec, method, conf = matcher(q, td, enable_two_pass=False)
            probes += 1
            if sec is not None:
                hits += 1
                if abs(sec - w[i]["start_ms"] / 1000) <= 3:
                    near += 1
    res = {"script": SCRIPT_VERSION, "mode": "files", "evidence_files": len(first), "videos_with_later_captures":
           len(later), "unreadable": bad, "probes": probes, "probes_placed": hits, "probes_within_3s": near}
    json.dump(res, open(os.path.join(out, "files.json"), "w"), indent=1)
    return res


ROW_COLS = ("id", "forecaster_id", "ticker", "direction", "target_price", "outcome", "evaluation_deferred",
            "evaluation_deferred_reason", "source_url", "transcript_video_id", "source_timestamp_seconds",
            "source_timestamp_method", "source_timestamp_confidence", "source_verbatim_quote", "exact_quote",
            "created_at", "shown")


def _read_db(vids, deadline):
    import psycopg2
    from services.prediction_visibility import visible_where_sql
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL not set")
    conn = psycopg2.connect(url)
    conn.set_session(readonly=True, autocommit=False)
    cur = conn.cursor()
    cur.execute("SHOW transaction_read_only")
    if cur.fetchone()[0] != "on":
        sys.exit("session is not read-only; stopping")
    left = max(30, int(deadline - time.time()))
    cur.execute(f"SET statement_timeout = '{min(left, 600)}s'")
    cols = ", ".join(f"p.{c}" for c in ROW_COLS if c != "shown")
    vis = visible_where_sql("p")
    # 1: every YouTube row of a video that has an evidence file
    cur.execute(f"""
        SELECT {cols}, ({vis}) AS shown FROM predictions p
        WHERE p.source_type = 'youtube'
          AND COALESCE(p.transcript_video_id,
                       substring(p.source_url from '(?:v=|youtu\\.be/|/shorts/|/live/)([A-Za-z0-9_-]{{11}})'))
              = ANY(%s)""",
                (sorted(vids),))
    part1 = [dict(zip(ROW_COLS, r)) for r in cur.fetchall()]
    log(f"part 1 rows read: {len(part1)}")
    # 2: every YouTube row on an index ETF or index symbol (quote checked in Python)
    cur.execute(f"""
        SELECT {cols}, ({vis}) AS shown FROM predictions p
        WHERE p.source_type = 'youtube' AND UPPER(p.ticker) = ANY(%s)""", (list(INDEX_ETFS + INDEX_SYMBOLS),))
    part2 = [dict(zip(ROW_COLS, r)) for r in cur.fetchall()]
    log(f"part 2 rows read: {len(part2)}")
    conn.rollback()
    conn.close()
    return part1, part2


def _json_rows(rows):
    out = []
    for r in rows:
        d = {}
        for k, v in r.items():
            if isinstance(v, (dt.date, dt.datetime)):
                v = v.isoformat()
            elif v is not None and not isinstance(v, (str, int, float, bool)):
                v = float(v)
            d[k] = v
        out.append(d)
    return out


def read_mode(evidence_dir, out, max_minutes=25, db_cache=None):
    from jobs.timestamp_matcher import match_quote_to_timestamp as matcher
    t0 = time.time()
    deadline = t0 + max_minutes * 60
    os.makedirs(out, exist_ok=True)
    first, later = index_evidence(evidence_dir)
    log(f"evidence files: {len(first)}")
    if not first:
        sys.exit("no evidence files found; check --evidence-dir")
    if db_cache:
        cache = json.load(open(db_cache))
        part1, part2 = cache["part1"], cache["part2"]
    else:
        part1, part2 = _read_db(set(first), deadline)
        json.dump({"part1": _json_rows(part1), "part2": _json_rows(part2)},
                  open(os.path.join(out, "db_cache.json"), "w"), default=str)
    rows_path = os.path.join(out, "rows.csv")
    fields = ["id", "video_id", "ticker", "shown", "outcome", "stored_sec", "stored_method", "stored_conf",
              "status", "placed_sec", "placed_method", "placed_conf", "shift_sec", "in_captions_exact",
              "in_window_exact", "quote"]
    counts, shown_counts, by_method, cache_td, done, stopped = {}, {}, {}, {}, 0, False
    with open(rows_path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(fields)
        for r in sorted(part1, key=lambda x: x["id"]):
            if time.time() > deadline:
                stopped = True
                break
            vid = r.get("transcript_video_id") or (VID_RE.search(r.get("source_url") or "") or [None, None])[1]
            if vid not in first:
                continue
            if vid not in cache_td:
                try:
                    cache_td.clear() if len(cache_td) > 50 else None
                    cache_td[vid] = load_transcript(first[vid])
                except Exception:
                    cache_td[vid] = None
            td = cache_td[vid]
            if td is None:
                res = {"status": "file_unreadable"}
            else:
                res = check_row(r, td, matcher)
            st = res["status"]
            counts[st] = counts.get(st, 0) + 1
            if r.get("shown"):
                shown_counts[st] = shown_counts.get(st, 0) + 1
            m = r.get("source_timestamp_method") or "none"
            by_method.setdefault(m, {})
            by_method[m][st] = by_method[m].get(st, 0) + 1
            w.writerow([r["id"], vid, r.get("ticker"), bool(r.get("shown")), r.get("outcome"),
                        r.get("source_timestamp_seconds"), r.get("source_timestamp_method"),
                        r.get("source_timestamp_confidence"), st, res.get("placed_sec"), res.get("placed_method"),
                        res.get("placed_conf"), res.get("shift_sec"), res.get("in_captions_exact"),
                        res.get("in_window_exact"), (r.get("source_verbatim_quote") or "")[:300]])
            done += 1
            if done % 200 == 0:
                fh.flush()
                json.dump({"partial": True, "done": done, "counts": counts}, open(os.path.join(out, "partial.json"), "w"))
    idx_rows, idx_counts = [], {}
    for r in sorted(part2, key=lambda x: x["id"]):
        k = index_fault(r)
        if not k:
            continue
        idx_counts[k] = idx_counts.get(k, 0) + 1
        idx_counts[k + "_shown"] = idx_counts.get(k + "_shown", 0) + (1 if r.get("shown") else 0)
        idx_rows.append([r["id"], r.get("ticker"), r.get("target_price"), bool(r.get("shown")), r.get("outcome"),
                         r.get("evaluation_deferred_reason"), k, (r.get("source_verbatim_quote") or "")[:300]])
    ip = os.path.join(out, "index_rows.csv")
    with open(ip, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "ticker", "target_price", "shown", "outcome", "deferred_reason", "fault", "quote"])
        w.writerows(idx_rows)
    res = {"script": SCRIPT_VERSION, "mode": "read" if not db_cache else "cache",
           "evidence_files": len(first), "part1_rows": len(part1), "checked": done, "stopped_at_time_limit": stopped,
           "status_counts": counts, "status_counts_shown": shown_counts, "status_by_stored_method": by_method,
           "part2_rows": len(part2), "index_fault_counts": idx_counts,
           "rows_csv": rows_path, "rows_sha256": sha256_file(rows_path),
           "index_csv": ip, "index_sha256": sha256_file(ip), "seconds": round(time.time() - t0, 1)}
    json.dump(res, open(os.path.join(out, "read.json"), "w"), indent=1, default=str)
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("files")
    f.add_argument("--evidence-dir", default=os.environ.get("EVIDENCE_DIR"))
    f.add_argument("--out", required=True)
    r = sub.add_parser("read")
    r.add_argument("--evidence-dir", default=os.environ.get("EVIDENCE_DIR"))
    r.add_argument("--out", required=True)
    r.add_argument("--max-minutes", type=float, default=25)
    r.add_argument("--db-cache")
    a = ap.parse_args()
    if not a.evidence_dir:
        sys.exit("--evidence-dir (or EVIDENCE_DIR) is required")
    out = os.path.expanduser(a.out)
    if a.cmd == "files":
        print(json.dumps(files_mode(a.evidence_dir, out), indent=1))
    else:
        print(json.dumps(read_mode(a.evidence_dir, out, a.max_minutes, a.db_cache), indent=1, default=str))


if __name__ == "__main__":
    main()
