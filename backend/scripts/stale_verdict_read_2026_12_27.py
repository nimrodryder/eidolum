#!/usr/bin/env python3
"""Why do some shown calls carry a verdict their own return contradicts? (12-27)

READ ONLY. Found by the 27 Dec "how much shown data is still wrong" sample:
TSLA 785514 bullish, return -7.4%, shown HIT; CPB 785496 bearish, price +9.9%,
shown HIT; APT 633984 bearish, its return reaches the target, shown NEAR.

The outcome is stored when the call is scored, while the return a visitor sees
is recomputed from today's price_bars on every request
(services.return_display). A later change of bars, entry, dates or direction
can therefore leave the two disagreeing without anything scoring the row again.

Part A, for the named ids: every stored scoring field, the evaluation_summary
the scorer wrote (it carries the prices it used), and the stored closes of the
ticker around the call date and the exit date.
Part B (v4): EVERY shown scored call, no sample. The rows are chosen by
jobs.replay_check.scored_shown_where, the nightly check's own selection
(shown, ticker calls, no position/sector/pair/metric rows, direction
bullish/bearish/neutral, no hidden Wall St copies).
  B1 each row through jobs.replay_check.replay_status (the nightly check's
     rule: replay_from_stored; capped returns and rows that match the
     pre-12-26 target rule kept apart); a mismatch with |return| < 0.01 is
     'rounding'.
  B2 each row's return as a VISITOR sees it (services.return_display.
     verified_true_returns_batch, the detail page's own function, in this
     fresh process: empty split-jump cache, today's bars and split table),
     checked for a WRONG SIGN a visitor notices: a bullish/bearish hit or a
     near shown as a loss, a no-target miss shown as a gain.
  Files, no cap on ids: flagged.csv (every row with a B1 status other than
  ok/capped or a wrong sign: id, ticker, source, direction, outcome, target,
  stored return, shown return, status, sign, group flag), no_shown.csv.gz
  (rows with no shown return), group.csv (every row on --group-tickers, flagged
  or not, plus prediction_date, evaluation_date, entry_price and the bar dates
  the display's lookup takes for entry and exit). Counts by source and for the
  group. --seams FILE (ticker,seam,post_unknown): for tickers with
  post_unknown > 0, their price_bars rows from the seam date on go to
  seam_bars.csv (licensed prices: the file stays on the PC).
  Price lookups that come back empty, failed jump queries and the deadline
  mark the run partial; files written so far are kept.
Part B, v7 additions (12-27, after read1 found TSLA 785514 / CPB 785496 scored
on 12-25 at the live price by the old stuck-call sweep, and a 'rounding'
bucket that hid stored 0.0 returns):
  B3 EVERY row whose stored return differs from the shown return by more than
     2 points (capped rows left out) goes to differs.csv with its entry,
     dates, evaluated_at and window, plus the return the display gives if the
     exit were the SCORING day (evaluated_at). label 'live_price' = scored 7+
     days after its exit date and the stored return is within 1.5 points of
     the scoring-day return (the sweep's live quote); else 'other'.
     verdict_if_shown = today's rule replayed on the shown return.
  A stored 0.0 with |shown| over 2 points is status 'zero_stored_far_shown',
  not 'rounding'. flagged.csv now also carries entry, dates, evaluated_at and
  window (for hand checks without the DB). --ids is optional.
v8 (PC pre-check of v7): phase C (B3 + flagged detail) runs AFTER part_b.json
and a first result.json are written, under the deadline and in its own try,
so a failure or the outer timeout never loses the main count. The live-price
test tries the scoring day and the 3 days before it (a sweep at 00:23 UTC used
the previous close) and records which matched; the same test on a fake date
45 days earlier gives the chance-match count beside it; the most common
evaluated_at stamps among live-price rows are listed (one sweep run = one
stamp). Labels: live_price / other / not_late / no_evaluated_at /
no_scoring_day_price / not_looked_up (deadline). flagged_detail.csv: for every
flagged row the replay verdict, whether today's target_sanity drops the
target, the splits listed in fmp_splits between call and exit, and the first
200 characters of evaluation_summary. Capped rows scored 7+ days late are
counted (capped_late).
v9 (PC pre-check of v8 + coordinator 16:56Z): flagged_detail.csv also lists
the splits after the exit (exit to today; a later split rescales the stored
entry too: ANGI 188864, APRE 164561, AMRN 212245, NOG 187942, RRTS 218565, EXC
248438). The live-price test runs the four real offsets first and the four
fake ones after, kept apart, so a deadline in the chance test no longer throws
away a finished real match. part_b.json and result.json are written to a temp
file and renamed. Phase D: the nightly text check (jobs.replay_check.
check_row_text, check 5) over every shown call, with the generated label at
the head of the context now read too (606878: stored bearish, label "Bullish
on SPY"); label_direction.csv lists every shown call whose generated label
says another direction than the stored one (no cap); counts by reason.
A failed filter import stops the run; a connection error prints only its type.

Usage (from backend/):
  railway run --service Postgres -- bash -c 'export DATABASE_URL="$DATABASE_PUBLIC_URL"; exec python3 \\
      scripts/stale_verdict_read_2026_12_27.py read [--ids 785514,785496,633984] --out OUT \\
      [--group-tickers FILE] [--seams FILE] [--max-minutes 60]'
The address is taken from DATABASE_URL in the environment only, never printed.
Every statement runs inside a READ ONLY transaction.
"""
import argparse
import csv
import datetime as dt
import gzip
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

SCRIPT_VERSION = "stale_verdict_read_2026_12_27 v9.1"
FIELDS = ("id", "ticker", "direction", "outcome", "entry_price", "target_price", "prediction_date",
          "evaluation_date", "evaluated_at", "window_days", "actual_return", "alpha", "source_type",
          "evaluation_deferred", "evaluation_deferred_reason", "created_at", "evaluation_summary")
BATCH = 2000            # rows per display lookup (PC 12-27: ~1/4 of the round trips of 500)
CHUNK = 2000            # rows per verified_true_returns_batch call, in ticker order
SEAM_MAX_ROWS = 3000    # price thread's guard: about 11 x 145 trading days expected
LOOKUP_DAYS = 10        # verified_true_returns_batch takes the nearest bar within 10 days


def _j(v):
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if hasattr(v, "is_finite"):
        return float(v)
    return v


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


def _connect(max_minutes):
    import psycopg2
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set in the environment")
    try:
        conn = psycopg2.connect(url)
    except Exception as e:
        sys.exit(f"database connection failed ({type(e).__name__})")
    conn.set_session(readonly=True, autocommit=False)
    cur = conn.cursor()
    cur.execute("SET statement_timeout = %s", (int(max_minutes * 60 * 1000 / 3),))
    cur.execute("SHOW transaction_read_only")
    if cur.fetchone()[0] != "on":
        sys.exit("session is not read-only; stopping")
    return conn, cur


def _close(conn):
    try:
        conn.rollback()
        conn.close()
    except Exception as e:
        print(f"first connection close: {type(e).__name__}", file=sys.stderr)


def _scored_shown_where(db):
    try:
        from jobs.replay_check import scored_shown_where
        return scored_shown_where(db)
    except Exception as e:
        sys.exit(f"row selection not loaded ({type(e).__name__}); stopping")


def _session(max_minutes):
    """SQLAlchemy session for services.return_display, read-only from the
    first statement (default_transaction_read_only)."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    url = os.environ["DATABASE_URL"]
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]   # same driver as the first session
    ms = int(max_minutes * 60 * 1000 / 3)
    eng = create_engine(url, connect_args={"options": f"-c default_transaction_read_only=on -c statement_timeout={ms}"})
    db = Session(eng)
    try:
        ro = db.execute(text("SHOW transaction_read_only")).scalar()
    except Exception as e:
        sys.exit(f"second database connection failed ({type(e).__name__})")
    if ro != "on":
        sys.exit("second session is not read-only; stopping")
    return db, eng


def _replay(direction, entry, ret, target, window):
    from services.verdict_rule import replay_from_stored
    try:
        if entry is None or float(entry) <= 0 or ret is None:
            return None
        return replay_from_stored(direction, float(entry), float(ret),
                                  float(target) if target is not None else None, window)
    except Exception:
        return None


def _shown(db, rows):
    """{id: shown return or None} with the lists' display function (the detail
    page uses it for coins; for stocks it uses get_close, same nearest-bar rule)."""
    from services.return_display import verified_true_returns_batch

    def d(v):
        return dt.date.fromisoformat(v[:10]) if isinstance(v, str) else v
    out = {}
    for i in range(0, len(rows), BATCH):
        chunk = rows[i:i + BATCH]
        out.update(verified_true_returns_batch(db, [
            (r["id"], r["ticker"], r["direction"], r["entry_price"], d(r["prediction_date"]),
             d(r["evaluation_date"]), r["window_days"], r["outcome"]) for r in chunk]))
        db.rollback()
    return out


def part_a(cur, ids):
    cur.execute(f"SELECT {', '.join(FIELDS)} FROM predictions WHERE id = ANY(%s) ORDER BY id", (ids,))
    rows = [{k: _j(v) for k, v in zip(FIELDS, r)} for r in cur.fetchall()]
    for r in rows:
        bars = {}
        for label, day in (("call", r["prediction_date"]), ("exit", r["evaluation_date"])):
            if not day:
                bars[label] = []
                continue
            cur.execute("SELECT bar_date, close FROM price_bars WHERE UPPER(ticker) = UPPER(%s) "
                        "AND bar_date BETWEEN %s::date - 5 AND %s::date + 5 ORDER BY bar_date",
                        (r["ticker"], day, day))
            bars[label] = [[_j(a), _j(b)] for a, b in cur.fetchall()]
        r["closes"] = bars
        r["stored_replay"] = _replay(r["direction"], r["entry_price"], r["actual_return"],
                                     r["target_price"], r["window_days"])
    missing = sorted(set(ids) - {r["id"] for r in rows})
    return rows, missing


B_COLS = ("id", "src", "outcome", "direction", "entry_price", "actual_return", "target_price",
          "window_days", "ticker", "prediction_date", "evaluation_date", "evaluated_at")
DIFF_POINTS = 2.0       # stored vs shown return gap that goes to differs.csv
LIVE_MATCH = 1.5        # stored within this of the scoring-day return = 'live_price'
LATE_DAYS = 7
SCORE_OFFSETS = (0, 1, 2, 3)   # scoring day and the 3 days before (previous close)
FAKE_SHIFT = 45                # chance test: same match on a date 45 days earlier


def _wrong_sign(r, shown):
    """The visitor-visible contradiction, or None."""
    d, out = r["direction"], r["outcome"]
    if d not in ("bullish", "bearish"):
        return None
    if out == "hit" and shown < 0:
        return "hit_shown_loss_" + ("target" if r["target_price"] else "no_target")
    if out == "near" and shown < 0:
        return "near_shown_loss"
    if out == "miss" and not r["target_price"] and shown > 0:
        return "no_target_miss_shown_gain"
    return None


FLAG_COLS = ("id", "ticker", "source", "direction", "outcome", "target", "stored_return", "shown_return",
             "status", "wrong_sign", "in_group", "entry_price", "prediction_date", "evaluation_date",
             "evaluated_at", "window_days")
DIFF_COLS = ("id", "ticker", "source", "direction", "outcome", "target", "entry_price", "prediction_date",
             "evaluation_date", "evaluated_at", "lag_days", "window_days", "stored_return", "shown_return",
             "scoring_day_return", "label", "verdict_if_shown", "status", "matched_offset_days", "chance_match")
DETAIL_COLS = ("id", "ticker", "status", "replay_verdict", "target", "target_kept_today", "splits_between",
               "splits_after_exit",
               "evaluation_summary")
GROUP_COLS = FLAG_COLS + ("entry_bar_used", "exit_bar_used")


def _nearest(dates, day):
    """The bar the lookup takes: nearest date within LOOKUP_DAYS, the earlier on a tie."""
    best = None
    for d in dates:
        gap = abs((d - day).days)
        if gap <= LOOKUP_DAYS and (best is None or gap < best[0] or (gap == best[0] and d < best[1])):
            best = (gap, d)
    return best[1] if best else None


def _as_day(v):
    if v is None:
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return dt.date.fromisoformat(str(v)[:10])


def part_b_fetch(cur, db, out, group, seams, seam_max):
    """Every query on the first connection; the caller closes it right after
    (PC 12-27: an idle connection held through the price loop could drop and
    lose result.json)."""
    where = _scored_shown_where(db)
    cur.execute(f"""
        SELECT p.id, COALESCE(p.source_type, '?'), p.outcome, p.direction, p.entry_price, p.actual_return,
               p.target_price, p.window_days, p.ticker, p.prediction_date, p.evaluation_date, p.evaluated_at
        FROM predictions p WHERE {where}""")
    rows = [dict(zip(B_COLS, r)) for r in cur.fetchall()]
    # every stored date of the group tickers, to name the bar each lookup takes
    bar_dates = {}
    if group:
        cur.execute("SELECT ticker, bar_date FROM price_bars WHERE ticker = ANY(%s)", (sorted(group),))
        for tk, d in cur.fetchall():
            bar_dates.setdefault(tk.upper(), []).append(_as_day(d))
    # Seam dump: count first; too many rows skips the dump (marked partial),
    # never the whole run (PC 12-27: an exit here would spend the approval).
    seam_rows, seam_skipped, seam_total = 0, False, 0
    for tk, seam in sorted(seams.items()):
        cur.execute("SELECT count(*) FROM price_bars WHERE ticker = %s AND bar_date >= %s", (tk, seam))
        seam_total += cur.fetchone()[0]
    with open(os.path.join(out, "seam_bars.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(("ticker", "bar_date", "close", "source"))
        if seam_total > seam_max:
            seam_skipped = True
        else:
            for tk, seam in sorted(seams.items()):
                cur.execute("SELECT ticker, bar_date, close, source FROM price_bars WHERE ticker = %s "
                            "AND bar_date >= %s ORDER BY bar_date", (tk, seam))
                for row in cur.fetchall():
                    w.writerow((row[0], _j(row[1]), _j(row[2]), row[3]))
                    seam_rows += 1
    return rows, bar_dates, {"seam_tickers": len(seams), "seam_bar_rows": seam_rows,
                             "seam_bar_rows_counted": seam_total, "seam_dump_skipped": seam_skipped}


def part_b(db, deadline, out, group, fetched):
    from jobs.replay_check import replay_status
    rows, bar_dates, seam = fetched
    counts = {"rows": {}, "status": {}, "wrong_sign": {}, "no_shown": {}, "capped_late": {}}
    flagged = []
    gcounts = {"rows": 0, "status": {}, "wrong_sign": {}, "no_shown": 0}

    def bump(d, k):
        d[k] = d.get(k, 0) + 1
    for r in rows:
        st = replay_status(r["direction"], r["entry_price"], r["actual_return"], r["target_price"],
                           r["window_days"], r["outcome"])
        if st == "mismatch" and abs(float(r["actual_return"])) < 0.01:
            st = "rounding"
        r["status"] = st
    rows.sort(key=lambda x: ((x["ticker"] or "").upper(), x["id"]))
    partial, asked, returned, done = [], 0, 0, 0
    differs = []
    fh_f = open(os.path.join(out, "flagged.csv"), "w", newline="")
    fh_g = open(os.path.join(out, "group.csv"), "w", newline="")
    fh_n = gzip.open(os.path.join(out, "no_shown.csv.gz"), "wt", newline="")
    wf, wg, wn = csv.writer(fh_f), csv.writer(fh_g), csv.writer(fh_n)
    wf.writerow(FLAG_COLS)
    wg.writerow(GROUP_COLS)
    wn.writerow(("id", "ticker", "source", "outcome", "status"))
    try:
        for i in range(0, len(rows), CHUNK):
            if dt.datetime.utcnow() > deadline:
                partial.append("deadline")
                break
            part = rows[i:i + CHUNK]
            shown = _shown(db, part)
            asked += len(part)
            returned += len(shown)
            for r in part:
                done += 1
                src, tk = r["src"], (r["ticker"] or "").upper()
                in_group = tk in group
                bump(counts["rows"], src)
                sv = shown.get(r["id"])
                if r["status"] == "rounding" and sv is not None and abs(float(sv)) > DIFF_POINTS:
                    r["status"] = "zero_stored_far_shown"
                bump(counts["status"], f"{src}|{r['status']}")
                if in_group:
                    gcounts["rows"] += 1
                    bump(gcounts["status"], r["status"])
                if (sv is not None and r["actual_return"] is not None and r["status"] != "capped"
                        and abs(float(r["actual_return"]) - float(sv)) > DIFF_POINTS):
                    differs.append((r, float(sv)))
                sign = _wrong_sign(r, float(sv)) if sv is not None else None
                if sv is None:
                    bump(counts["no_shown"], src)
                    if in_group:
                        gcounts["no_shown"] += 1
                    wn.writerow((r["id"], tk, src, r["outcome"], r["status"]))
                if sign:
                    bump(counts["wrong_sign"], f"{src}|{sign}")
                    if in_group:
                        bump(gcounts["wrong_sign"], sign)
                pd = _as_day(r["prediction_date"])
                ed = _as_day(r["evaluation_date"]) or (pd + dt.timedelta(days=r["window_days"] or 90)
                                                       if pd else None)
                line = (r["id"], tk, src, r["direction"], r["outcome"], _j(r["target_price"]),
                        _j(r["actual_return"]), sv, r["status"], sign or "", int(in_group),
                        _j(r["entry_price"]), _j(pd), _j(ed), _j(r["evaluated_at"]), r["window_days"])
                if r["status"] not in ("ok", "capped") or sign:
                    wf.writerow(line)
                    flagged.append(r)
                ea = _as_day(r["evaluated_at"])
                if r["status"] == "capped" and ea and ed and (ea - ed).days >= LATE_DAYS:
                    bump(counts["capped_late"], src)
                if in_group:
                    used = [(_nearest(bar_dates.get(tk, []), day) if day else None) for day in (pd, ed)]
                    wg.writerow(line + (_j(used[0]) or "", _j(used[1]) or ""))
    finally:
        for fh in (fh_f, fh_g, fh_n):
            fh.close()
    if seam["seam_dump_skipped"]:
        partial.append("seam_dump_too_large")
    return {"selection": "jobs.replay_check.scored_shown_where", "rows_total": len(rows), "rows_done": done,
            "by_source": counts, "group": {"tickers": len(group), **gcounts}, **seam,
            "lookup_missing": asked - returned, "partial_reason": partial,
            "_differs_rows": differs, "_flagged_rows": flagged,
            "bar_dates_note": "entry/exit_bar_used = nearest stored bar, earlier day on a tie; a hint only: on a tie the live display (unchanged) may take either day"}


def _lookup(db, rows, day_of, deadline):
    """{id: display return with the exit moved to day_of(row)}; stops at the
    deadline. Returns (values, asked, looked_up_ids)."""
    from services.return_display import verified_true_returns_batch
    got, asked, done = {}, 0, set()
    for i in range(0, len(rows), BATCH):
        if dt.datetime.utcnow() > deadline:
            break
        chunk = rows[i:i + BATCH]
        asked += len(chunk)
        got.update(verified_true_returns_batch(db, [
            (r["id"], r["ticker"], r["direction"], r["entry_price"], _as_day(r["prediction_date"]),
             day_of(r), r["window_days"], r["outcome"]) for r in chunk]))
        done.update(r["id"] for r in chunk)
        db.rollback()
    return got, asked, done


def _differs(db, differs, out, partial, deadline):
    """B3: every stored-vs-shown gap over DIFF_POINTS; live-price test on the
    scoring day and the 3 days before, plus a chance test on a fake date."""
    def ed_of(r):
        pd = _as_day(r["prediction_date"])
        return _as_day(r["evaluation_date"]) or (pd + dt.timedelta(days=r["window_days"] or 90) if pd else None)
    late = [r for r, _ in differs if r["evaluated_at"] is not None and ed_of(r)
            and (_as_day(r["evaluated_at"]) - ed_of(r)).days >= LATE_DAYS]
    real, fake = {}, {}
    looked = {0: None, FAKE_SHIFT: None}
    missing = 0
    # the four real offsets first, then the four fake ones (PC pre-check of
    # v8): a deadline in the chance test keeps every finished real match
    for store, shift in ((real, 0), (fake, FAKE_SHIFT)):
        for off in SCORE_OFFSETS:
            got, asked, done = _lookup(db, late, lambda r, o=off, sh=shift:
                                       _as_day(r["evaluated_at"]) - dt.timedelta(days=o + sh), deadline)
            missing += asked - len(got)
            for k, v in got.items():
                store.setdefault(k, {})[off] = v
            looked[shift] = done if looked[shift] is None else (looked[shift] & done)
    looked_fake = looked[FAKE_SHIFT] or set()
    looked = looked[0] or set()
    if missing:
        partial.append("scoring_day_lookup_failed")
    if len(looked) < len(late):
        partial.append("deadline_scoring_day")
    elif len(looked_fake) < len(late):
        partial.append("deadline_chance_test")
    st = {"rows": len(differs), "late_rows": len(late), "by_source": {}, "label": {}, "size": {},
          "verdict_change": {}, "live_price_by_scored_month": {}, "matched_offset": {},
          "chance_match_late_rows": 0, "chance_test_rows": len(looked_fake),
          "top_evaluated_at_live_price": {}}

    def bump(d, k):
        d[k] = d.get(k, 0) + 1

    def match(vals, stored):
        for off in SCORE_OFFSETS:
            v = (vals or {}).get(off)
            if v is not None and abs(stored - float(v)) <= LIVE_MATCH:
                return off
        return None
    stamps = {}
    with open(os.path.join(out, "differs.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(DIFF_COLS)
        for r, sv in differs:
            stored = float(r["actual_return"])
            pd, ed, ea = _as_day(r["prediction_date"]), ed_of(r), _as_day(r["evaluated_at"])
            lag = (ea - ed).days if (ea and ed) else None
            vals = real.get(r["id"])
            off = chance = None
            if ea is None:
                label = "no_evaluated_at"
            elif lag is None or lag < LATE_DAYS:
                label = "not_late"
            elif r["id"] not in looked:
                label = "not_looked_up"
            elif not vals or all(v is None for v in vals.values()):
                label = "no_scoring_day_price"
            else:
                off = match(vals, stored)
                label = "live_price" if off is not None else "other"
                chance = (match(fake.get(r["id"]), stored) is not None
                          if r["id"] in looked_fake else None)
                if chance:
                    st["chance_match_late_rows"] += 1
            vis = _replay(r["direction"], r["entry_price"], sv, r["target_price"], r["window_days"])
            gap = abs(stored - sv)
            bump(st["by_source"], f"{r['src']}|{label}")
            bump(st["label"], label)
            bump(st["size"], "2-5" if gap <= 5 else "5-20" if gap <= 20 else "20+")
            bump(st["verdict_change"], f"{label}|{r['outcome']}->{vis}" if vis and vis != r["outcome"]
                 else f"{label}|same")
            if label == "live_price":
                bump(st["live_price_by_scored_month"], str(ea)[:7])
                bump(st["matched_offset"], str(off))
                bump(stamps, _j(r["evaluated_at"]))
            w.writerow((r["id"], (r["ticker"] or "").upper(), r["src"], r["direction"], r["outcome"],
                        _j(r["target_price"]), _j(r["entry_price"]), _j(pd), _j(ed), _j(r["evaluated_at"]),
                        lag, r["window_days"], _j(r["actual_return"]), sv, (vals or {}).get(0), label,
                        vis or "", r["status"], "" if off is None else off,
                        "" if chance is None else int(chance)))
    st["top_evaluated_at_live_price"] = dict(sorted(stamps.items(), key=lambda kv: -kv[1])[:10])
    return st


def _flag_detail(db, flagged, out, partial, deadline):
    """flagged_detail.csv: replay verdict, target kept by today's sanity rule,
    fmp_splits between call and exit, evaluation_summary (200 chars)."""
    from sqlalchemy import text as _t
    from services.target_sanity import sanity_check_target
    summ, splits = {}, {}
    ids = [r["id"] for r in flagged]
    for i in range(0, len(ids), BATCH):
        if dt.datetime.utcnow() > deadline:
            partial.append("deadline_flag_detail")
            break
        for k, v in db.execute(_t("SELECT id, evaluation_summary FROM predictions WHERE id = ANY(:ids)"),
                               {"ids": ids[i:i + BATCH]}).fetchall():
            summ[k] = v
        db.rollback()
    tks = sorted({(r["ticker"] or "").upper() for r in flagged if r["ticker"]})
    try:
        for i in range(0, len(tks), BATCH):
            for tk, d, num, den in db.execute(_t(
                    "SELECT UPPER(symbol), date, numerator, denominator FROM fmp_splits WHERE UPPER(symbol) = ANY(:t)"),
                    {"t": tks[i:i + BATCH]}).fetchall():
                if num and den and float(num) > 0 and float(den) > 0:
                    splits.setdefault(tk, []).append((_as_day(d), float(num) / float(den)))
            db.rollback()
    except Exception as e:
        db.rollback()
        partial.append(f"flag_detail_splits_failed:{type(e).__name__}")
    n = n_split = n_after = n_drop = 0
    with open(os.path.join(out, "flagged_detail.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(DETAIL_COLS)
        for r in flagged:
            pd = _as_day(r["prediction_date"])
            ed = _as_day(r["evaluation_date"]) or (pd + dt.timedelta(days=r["window_days"] or 90) if pd else None)
            tk = (r["ticker"] or "").upper()
            between = [f"{d}:{f:g}" for d, f in sorted(splits.get(tk, [])) if pd and ed and pd < d <= ed]
            after = [f"{d}:{f:g}" for d, f in sorted(splits.get(tk, [])) if ed and d > ed]
            kept = None
            try:
                if r["entry_price"] and r["target_price"]:
                    kept = sanity_check_target(float(r["entry_price"]), float(r["target_price"]),
                                               r["window_days"], direction=r["direction"]) is not None
            except Exception:
                kept = None
            sm = (summ.get(r["id"]) or "").replace("\n", " ")[:200]
            w.writerow((r["id"], tk, r["status"],
                        _replay(r["direction"], r["entry_price"], r["actual_return"], r["target_price"],
                                r["window_days"]) or "",
                        _j(r["target_price"]), "" if kept is None else int(kept), ";".join(between),
                        ";".join(after), sm))
            n += 1
            n_split += bool(between)
            n_after += bool(after)
            n_drop += kept is False
    return {"rows": n, "with_splits_between": n_split, "with_splits_after_exit": n_after,
            "target_dropped_today": n_drop}


LABEL_COLS = ("id", "source", "ticker", "direction", "outcome", "reasons", "quote", "exact_quote", "context")


def _label_check(db, out, partial, deadline):
    """Phase D: the nightly text check over every shown call (check 5, its
    own row selection); label_direction.csv = every row whose generated label
    (exact_quote, or the head of the context) says another direction than the
    stored one, no cap."""
    if dt.datetime.utcnow() > deadline:
        partial.append("deadline_label_check")
        return "skipped"
    from jobs.replay_check import check_row_text
    rows = []
    res = check_row_text(db, collect=rows)
    db.rollback()
    lab = [x for x in rows if "direction_vs_label" in x["reasons"].split("|")]
    # the label itself (exact_quote or the head of the context), so a fix
    # plan needs no second read (PC pre-check of v9)
    from sqlalchemy import text as _t
    texts, ids = {}, [x["id"] for x in lab]
    for i in range(0, len(ids), BATCH):
        for k, eq, cx in db.execute(_t("SELECT id, exact_quote, context FROM predictions WHERE id = ANY(:ids)"),
                                    {"ids": ids[i:i + BATCH]}).fetchall():
            texts[k] = (eq or "", cx or "")
        db.rollback()
    by_src, scored = {}, 0
    tmp = os.path.join(out, "label_direction.csv.tmp")
    with open(tmp, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(LABEL_COLS)
        for x in sorted(lab, key=lambda x: x["id"]):
            w.writerow((x["id"], x["source"], x["ticker"], x["direction"], x["outcome"], x["reasons"],
                        (x["quote"] or "").replace("\n", " ")[:300],
                        texts.get(x["id"], ("", ""))[0].replace("\n", " ")[:300],
                        texts.get(x["id"], ("", ""))[1].replace("\n", " ")[:300]))
            by_src[x["source"]] = by_src.get(x["source"], 0) + 1
            scored += x["outcome"] in ("hit", "near", "miss")
    os.replace(tmp, os.path.join(out, "label_direction.csv"))
    return {"rows_checked": res["rows_checked"], "by_reason": res["by_reason"],
            "by_reason_scored": res["by_reason_scored"], "label_direction_rows": len(lab),
            "label_direction_scored": scored, "label_direction_by_source": by_src}


def _fail_counts():
    import services.return_display as rd
    return {k: getattr(rd, k, 0) for k in ("_JUMP_FAILURES", "_SPLIT_FAILURES", "_COIN_FAILURES")}


def _load_lists(group_path, seams_path):
    group, seams = set(), {}
    if group_path:
        for line in open(group_path):
            t = line.strip().upper()
            if t and not t.startswith("#"):
                group.add(t)
    if seams_path:
        with open(seams_path, newline="") as fh:
            for row in csv.DictReader(fh):
                if int(float(row.get("post_unknown") or 0)) > 0:
                    seams[row["ticker"].strip().upper()] = dt.date.fromisoformat(row["seam"].strip()[:10])
    return group, seams


def read(ids, out, max_minutes, group_path=None, seams_path=None, seam_max=SEAM_MAX_ROWS):
    group, seams = _load_lists(group_path, seams_path)          # files first, before any connection
    if os.path.exists(os.path.join(out, "result.json")):
        sys.exit("OUT already holds a result.json from another run; give a new folder")
    os.makedirs(out, exist_ok=True)
    started = dt.datetime.utcnow()
    deadline = started + dt.timedelta(minutes=max_minutes * 0.85)
    conn, cur = _connect(max_minutes)
    db, eng = _session(max_minutes)
    fail0 = _fail_counts()
    try:
        rows, missing = part_a(cur, ids)
        fetched = part_b_fetch(cur, db, out, group, seams, seam_max)
        _close(conn)                                   # nothing more on the first connection
        conn = None
        sh = _shown(db, rows)
        a_missing = len(rows) - len(sh)
        for r in rows:
            r["shown_return"] = sh.get(r["id"])
            r["shown_wrong_sign"] = (_wrong_sign(r, float(r["shown_return"]))
                                     if r["shown_return"] is not None else None)
        with open(os.path.join(out, "part_a.json"), "w") as fh:
            json.dump({"script": SCRIPT_VERSION, "rows": rows, "missing": missing}, fh, indent=1)
        b = part_b(db, deadline, out, group, fetched)
        fails = {k: v - fail0[k] for k, v in _fail_counts().items()}
        partial = list(b["partial_reason"])
        if b["lookup_missing"] or a_missing:
            partial.append("price_lookup_failed")
        for k, why in (("_JUMP_FAILURES", "jump_query_failed"), ("_SPLIT_FAILURES", "split_table_failed"),
                       ("_COIN_FAILURES", "coin_lookup_failed")):
            if fails[k]:
                partial.append(why)
        differs, flagged = b.pop("_differs_rows"), b.pop("_flagged_rows")
        b.update({"failures": fails, "part_a_lookup_missing": a_missing, "differs": "pending",
                  "flagged_detail": "pending", "label_check": "pending", "partial": True,
                  "partial_reason": partial + ["phase_c_pending"]})
        _write_b(out, b)
        _result(out, started, rows, missing, b)                 # survives anything in phase C
        # phase C: under the deadline, in its own try (PC pre-check of v7)
        try:
            b["differs"] = _differs(db, differs, out, partial, deadline)
            b["flagged_detail"] = _flag_detail(db, flagged, out, partial, deadline)
        except Exception as e:
            db.rollback()
            partial.append(f"phase_c_failed:{type(e).__name__}")
        # phase D: label vs stored direction (coordinator 16:56Z), own try
        try:
            b["label_check"] = _label_check(db, out, partial, deadline)
        except Exception as e:
            db.rollback()
            b["label_check"] = "failed"
            partial.append(f"phase_d_failed:{type(e).__name__}")
        fails2 = {k: v - fail0[k] for k, v in _fail_counts().items()}
        for k, why in (("_JUMP_FAILURES", "jump_query_failed"), ("_SPLIT_FAILURES", "split_table_failed"),
                       ("_COIN_FAILURES", "coin_lookup_failed")):
            if fails2[k] and why not in partial:
                partial.append(why)
        b.update({"failures": fails2, "partial": bool(partial), "partial_reason": partial})
        _write_b(out, b)
    finally:
        if conn is not None:
            _close(conn)
        for f in (db.rollback, db.close, eng.dispose):
            try:
                f()
            except Exception as e:
                print(f"cleanup: {type(e).__name__}", file=sys.stderr)
    return _result(out, started, rows, missing, b)


def _atomic_json(path, obj):
    """Temp file + rename (PC pre-check of v8): a kill mid-write never leaves
    a cut file."""
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(obj, fh, indent=1, default=str)
    os.replace(tmp, path)


def _write_b(out, b):
    _atomic_json(os.path.join(out, "part_b.json"), {"script": SCRIPT_VERSION, **b})


def _result(out, started, rows, missing, b):
    files = ("part_a.json", "part_b.json", "flagged.csv", "group.csv", "no_shown.csv.gz", "seam_bars.csv",
             "differs.csv", "flagged_detail.csv", "label_direction.csv")
    res = {"script": SCRIPT_VERSION, "started": started.isoformat() + "Z",
           "seconds": round((dt.datetime.utcnow() - started).total_seconds(), 1),
           "part_a_rows": len(rows), "missing": missing,
           "part_a": {r["id"]: [r["outcome"], r["stored_replay"], r["shown_return"], r["shown_wrong_sign"]]
                      for r in rows},
           "rows_total": b["rows_total"], "rows_done": b["rows_done"], "by_source": b["by_source"],
           "group": b["group"], "seam_bar_rows": b["seam_bar_rows"], "seam_dump_skipped": b["seam_dump_skipped"],
           "failures": b["failures"], "differs": b["differs"], "flagged_detail": b["flagged_detail"],
           "label_check": b.get("label_check"),
           "capped_late": b["by_source"]["capped_late"],
           "partial": b["partial"], "partial_reason": b["partial_reason"],
           "files": {f: (_sha(os.path.join(out, f)) if os.path.exists(os.path.join(out, f)) else None)
                     for f in files}}
    _atomic_json(os.path.join(out, "result.json"), res)
    return res


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="mode", required=True)
    r = sub.add_parser("read")
    r.add_argument("--ids", default="")
    r.add_argument("--out", required=True)
    r.add_argument("--max-minutes", type=float, default=60)
    r.add_argument("--seam-max-rows", type=int, default=SEAM_MAX_ROWS)
    r.add_argument("--group-tickers")
    r.add_argument("--seams")
    a = ap.parse_args()
    ids = [int(x) for x in a.ids.split(",") if x.strip()]
    if len(ids) > 50:
        sys.exit("give at most 50 ids")
    x = os.path.expanduser
    res = read(ids, x(a.out), a.max_minutes, a.group_tickers and x(a.group_tickers), a.seams and x(a.seams),
               a.seam_max_rows)
    print(json.dumps({k: res[k] for k in ("seconds", "rows_total", "rows_done", "partial", "partial_reason")},
                     indent=1))
    if res["partial"]:
        sys.exit(3)          # result.json is written; exit 3 = partial (read partial_reason)


if __name__ == "__main__":
    main()
