#!/usr/bin/env python3
"""Prediction judge: a second check on every new YouTube / X prediction.

The extractor that turns transcripts and posts into predictions accepts
almost everything it is shown. On a 121-row human-labelled test set only
33% of the rows it accepted were real, gradeable predictions. This judge
asks Claude Haiku one question per row, using the written labelling
guideline as the prompt (judge_v2_guideline.md): could you check later,
without guessing, whether the speaker was right? On the same test set it
agreed with the human labels 87% of the time
(https://github.com/nimrodryder/llm-classifier-eval).

It runs on the PC next to the other collectors, through `claude -p` on the
Claude Max subscription, so it costs no API money. Billing variables are
scrubbed from the environment so a call can never fall back to the paid API.

Modes (env PREDICTION_JUDGE_MODE, default "shadow"):
  shadow   read the new rows, judge them, write the verdicts to a local
           JSONL file. Nothing in the database changes.
  enforce  same, and hide each rejected row the way the 2026-06-21
           no-gradeable pass did: is_no_gradeable_claim=TRUE (hidden from
           every user surface by hedged_filter_sql) and outcome='unresolved'
           (off the scoreboard). The prior values are written to a local
           snapshot first, and to evaluation_summary, so --revert restores
           them exactly. Rows are never deleted.

Only rows inserted after the cursor are judged; the cursor (last judged
prediction id) lives in the state directory. A batch that fails to parse
is retried and, if it still fails, the run stops without moving the cursor
past it, so no row is silently skipped.

Usage:
  DATABASE_PUBLIC_URL=... python3 judge.py                 # one pass
  DATABASE_PUBLIC_URL=... python3 judge.py --start-id N    # first run: set cursor
  python3 judge.py --report [--days 7]                     # verdict + usage summary
  DATABASE_PUBLIC_URL=... python3 judge.py --revert [--commit]
  DATABASE_PUBLIC_URL=... python3 judge.py --apply-shadow [--commit]
      hide the rows that shadow runs already rejected, from verdicts.jsonl,
      without asking the model again (use when switching shadow -> enforce)

Env:
  PREDICTION_JUDGE_MODE     shadow | enforce (default shadow)
  PREDICTION_JUDGE_MODEL    claude -p model alias (default haiku)
  PREDICTION_JUDGE_BATCH    rows per call (default 10, as in the eval)
  PREDICTION_JUDGE_MAX_ROWS rows per run (default 300)
  PREDICTION_JUDGE_STATE    state dir (default ~/eidolum-ops/prediction_judge)
  CLAUDE_BIN                path to the claude CLI
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROMPT_FILE = HERE / "judge_v2_guideline.md"
PROMPT_NAME = "judge_v2_guideline"
MARK = "prediction_judge_v2"
CONTEXT_CHARS = 1200          # same cut as the eval
LIMIT_BACKOFF_S = 900         # usage-limit pause, then retry
CALL_TIMEOUT_S = 600

MODE = os.environ.get("PREDICTION_JUDGE_MODE", "shadow").strip().lower()
MODEL = os.environ.get("PREDICTION_JUDGE_MODEL", "haiku")
BATCH = int(os.environ.get("PREDICTION_JUDGE_BATCH", "10"))
MAX_ROWS = int(os.environ.get("PREDICTION_JUDGE_MAX_ROWS", "300"))
STATE_DIR = Path(os.environ.get(
    "PREDICTION_JUDGE_STATE",
    os.path.expanduser("~/eidolum-ops/prediction_judge")))

STATE_FILE = STATE_DIR / "state.json"
VERDICTS_FILE = STATE_DIR / "verdicts.jsonl"
USAGE_FILE = STATE_DIR / "usage.jsonl"
SKIPS_FILE = STATE_DIR / "skips.jsonl"
SNAPSHOT_FILE = STATE_DIR / "enforce_snapshot.jsonl"
LOG_FILE = STATE_DIR / "judge.log"

# Rows a user can currently see: same visibility rules as the earlier
# verify passes (verify_layer_2026_06_29.VIS_YTX), minus the timestamp gate
# so X posts and YouTube rows are treated alike.
VISIBLE_YT_X = (
    "source_type IN ('youtube','x') "
    "AND COALESCE(claim_type,'price') <> 'operational' "
    "AND (conviction_level NOT IN ('hedged','hypothetical') OR conviction_level IS NULL) "
    "AND COALESCE(is_reported_speech,FALSE)=FALSE "
    "AND COALESCE(is_ambiguous_symbol,FALSE)=FALSE "
    "AND COALESCE(is_weak_basket_call,FALSE)=FALSE "
    "AND COALESCE(is_holding_disclosure,FALSE)=FALSE "
    "AND COALESCE(is_no_claim,FALSE)=FALSE "
    "AND COALESCE(is_no_gradeable_claim,FALSE)=FALSE "
    # Rows written by the stored-transcript reader are checked before insert
    # by a stricter pass (labels, exact quote, second read). The judge leaves
    # them alone: judging them again here hid rows that had already passed.
    "AND NOT (COALESCE(source_timestamp_method,'') = 'stored_text' "
    "AND SUBSTR(COALESCE(generating_model,''), 1, 16) = 'stored_reader_v1')")

# Why a youtube/x row never reaches the judge: one name per line of the rule
# above, in the rule's order (a row with two reasons is counted under the
# first). Each condition is the exact opposite of its line; a test runs the
# rule and these over every combination so the two cannot drift apart.
# Asked for on 2026-12-25: the reader's log said 21 new calls, the judge had
# read 10, and only a database read showed that the rest were flagged at
# insert. Now each run says so itself.
SKIP_REASONS = (
    ("operational", "COALESCE(claim_type,'price') = 'operational'"),
    ("hedged_or_hypothetical", "COALESCE(conviction_level,'') IN ('hedged','hypothetical')"),
    ("reported_speech", "COALESCE(is_reported_speech,FALSE)=TRUE"),
    ("ambiguous_symbol", "COALESCE(is_ambiguous_symbol,FALSE)=TRUE"),
    ("weak_basket_call", "COALESCE(is_weak_basket_call,FALSE)=TRUE"),
    ("holding_disclosure", "COALESCE(is_holding_disclosure,FALSE)=TRUE"),
    ("no_claim", "COALESCE(is_no_claim,FALSE)=TRUE"),
    ("no_gradeable_claim", "COALESCE(is_no_gradeable_claim,FALSE)=TRUE"),
    ("stored_reader", "(COALESCE(source_timestamp_method,'') = 'stored_text' "
                      "AND SUBSTR(COALESCE(generating_model,''), 1, 16) = 'stored_reader_v1')"),
)


def skip_sql() -> str:
    """One statement: youtube/x rows in an id range that the rule keeps from
    the judge, by reason. Rows the judge itself hid carry its marker and are
    left out (they were read). Parameters: after id, up to id, marker pattern."""
    cases = " ".join(f"WHEN {cond} THEN '{name}'" for name, cond in SKIP_REASONS)
    return (f"SELECT CASE {cases} ELSE 'other' END AS reason, COUNT(*) "
            "FROM predictions "
            "WHERE id > %s AND id <= %s AND source_type IN ('youtube','x') "
            f"AND NOT ({VISIBLE_YT_X}) "
            "AND COALESCE(evaluation_summary,'') NOT LIKE %s "
            "GROUP BY 1 ORDER BY 2 DESC, 1")

# Variables that would route `claude -p` to paid API billing.
_API_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
            "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
            "AWS_BEARER_TOKEN_BEDROCK", "CLAUDECODE")
_LIMIT_WORDS = ("usage limit", "rate limit", "limit reached", "limit will reset")

VALID_REASONS = {"forecast", "conditional"}
INVALID_REASONS = {"no_anchor", "vague_opinion", "current_state_only", "hedged",
                   "reported_speech", "holding_disclosure", "buy_wishlist",
                   "operational_not_price", "past_tense", "chart_commentary",
                   "wrong_ticker", "other"}


# ── helpers ────────────────────────────────────────────────────────────────
def log(msg: str) -> None:
    line = f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {msg}"
    print(line, flush=True)
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def prompt_template() -> str:
    return PROMPT_FILE.read_text(encoding="utf-8")


def prompt_sha() -> str:
    return hashlib.sha256(prompt_template().encode()).hexdigest()[:10]


def append_jsonl(path: Path, rec: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if ln:
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                pass
    return out


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(st: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=2), encoding="utf-8")
    tmp.replace(STATE_FILE)


# ── prompt building + parsing (kept identical to the eval) ─────────────────
def candidate_from_row(r: dict) -> dict:
    quote = (r.get("source_verbatim_quote") or r.get("exact_quote") or "").strip()
    ctx = (r.get("context") or r.get("quote_context") or quote or "").strip()
    return {"id": int(r["id"]), "ticker": r["ticker"], "source": r["source_type"],
            "quote": quote, "context": ctx}


def render_candidates(rows: list[dict]) -> str:
    parts = []
    for r in rows:
        platform = "YouTube transcript" if r["source"] == "youtube" else "X post"
        quote = r["quote"] or "(none)"
        ctx = (r["context"] or "")[:CONTEXT_CHARS]
        parts.append(
            f"### Candidate id={r['id']}\n"
            f"Ticker: {r['ticker']}\nPlatform: {platform}\n"
            f"Extracted quote: {quote}\n"
            f"Surrounding text: {ctx}\n")
    return "CANDIDATES:\n\n" + "\n".join(parts)


def build_prompt(template: str, rows: list[dict]) -> str:
    return template.replace("{candidates}", render_candidates(rows))


def parse_answers(text: str, want: set[int]) -> dict[int, dict]:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end < 0:
        raise ValueError("no JSON array in model output")
    out = {}
    for a in json.loads(text[start:end + 1]):
        pid = int(a["id"])
        if pid not in want:
            continue
        reason = str(a.get("reason") or "other")
        direction = a.get("direction")
        out[pid] = {"valid": bool(a.get("valid")), "reason": reason,
                    "direction": direction if direction in ("bullish", "bearish") else None}
    missing = want - set(out)
    if missing:
        raise ValueError(f"missing ids {sorted(missing)[:5]}")
    return out


# ── claude -p (subscription) ───────────────────────────────────────────────
def call_claude(prompt: str) -> tuple[str, dict]:
    exe = os.environ.get("CLAUDE_BIN") or shutil.which("claude")
    if not exe:
        raise RuntimeError("claude CLI not found (set CLAUDE_BIN)")
    env = {k: v for k, v in os.environ.items() if k not in _API_ENV}
    cmd = [exe, "-p", "--model", MODEL, "--output-format", "json",
           "--strict-mcp-config", "--no-session-persistence"]
    while True:
        # Empty working dir: no project CLAUDE.md can leak into the judge.
        with tempfile.TemporaryDirectory() as cwd:
            res = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                                 encoding="utf-8", cwd=cwd, env=env,
                                 timeout=CALL_TIMEOUT_S)
        blob = ((res.stdout or "") + (res.stderr or "")).lower()
        if any(w in blob for w in _LIMIT_WORDS):
            log(f"usage limit reached; waiting {LIMIT_BACKOFF_S}s")
            time.sleep(LIMIT_BACKOFF_S)
            continue
        break
    if "not logged in" in blob or "/login" in blob or "invalid api key" in blob:
        raise RuntimeError("claude CLI is not signed in (run `claude auth login` with the Max account)")
    if res.returncode != 0 and not res.stdout:
        raise RuntimeError(f"claude -p failed: {(res.stderr or '')[:300]}")
    out = json.loads(res.stdout)
    if out.get("is_error"):
        raise RuntimeError(f"claude -p error: {str(out.get('result'))[:300]}")
    usage = out.get("usage") or {}
    stats = {
        "seconds": round((out.get("duration_ms") or 0) / 1000, 1),
        "input_tokens": usage.get("input_tokens") or 0,
        "cache_read_tokens": usage.get("cache_read_input_tokens") or 0,
        "cache_write_tokens": usage.get("cache_creation_input_tokens") or 0,
        "output_tokens": usage.get("output_tokens") or 0,
        # What the same call would cost on the API. On Max it is not billed;
        # it is the best per-call size measure the CLI reports.
        "api_equiv_usd": out.get("total_cost_usd") or 0,
        "model_usage": list((out.get("modelUsage") or {}).keys()),
    }
    return out.get("result") or "", stats


def judge_batch(rows: list[dict], template: str, call=call_claude,
                retries: int = 3) -> dict[int, dict]:
    want = {r["id"] for r in rows}
    prompt = build_prompt(template, rows)
    last = None
    for attempt in range(1, retries + 1):
        try:
            text, stats = call(prompt)
            answers = parse_answers(text, want)
            append_jsonl(USAGE_FILE, {"at": datetime.now(timezone.utc).isoformat(),
                                      "rows": len(rows), "model": MODEL, **stats})
            return answers
        except Exception as exc:  # retry on any model / parse failure
            last = exc
            log(f"batch {min(want)}..{max(want)} attempt {attempt} failed: {exc}")
            if "not signed in" in str(exc):
                break
            time.sleep(5 * attempt)
    raise RuntimeError(f"batch failed after {retries} attempts: {last}")


# ── database ───────────────────────────────────────────────────────────────
def db_connect():
    import psycopg2
    import psycopg2.extras
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("RECOVERY_DATABASE_URL")
    if not url:
        raise SystemExit("set DATABASE_PUBLIC_URL")
    conn = psycopg2.connect(url, connect_timeout=20,
                            keepalives=1, keepalives_idle=30)
    return conn, psycopg2.extras.RealDictCursor


def fetch_new_rows(conn, cursor_cls, after_id: int, limit: int) -> list[dict]:
    with conn.cursor(cursor_factory=cursor_cls) as cur:
        cur.execute(
            f"""SELECT id, ticker, direction, source_type, source_verbatim_quote,
                       exact_quote, context, quote_context
                FROM predictions
                WHERE id > %s AND {VISIBLE_YT_X}
                ORDER BY id LIMIT %s""", (after_id, limit))
        return [dict(r) for r in cur.fetchall()]


ENFORCE_SQL = """
UPDATE predictions SET
  is_no_gradeable_claim = TRUE,
  outcome = CASE WHEN outcome IN ('hit','correct','near','miss','incorrect','pending')
                 THEN 'unresolved' ELSE outcome END,
  evaluation_summary =
    '[' || %(mark)s || '] judge: not a gradeable prediction (' || %(reason)s || ') -> hidden + off scoreboard. '
    || '[pre_remediation] '
    || json_build_object('is_no_gradeable_claim', is_no_gradeable_claim,
                         'outcome', outcome)::text
    || ' | prior: ' || COALESCE(evaluation_summary, '(none)'),
  evaluated_at = NOW()
WHERE id = %(id)s
  AND COALESCE(is_no_gradeable_claim, FALSE) = FALSE
  AND COALESCE(evaluation_summary, '') NOT LIKE '%%' || %(mark)s || '%%'
RETURNING id
"""


def enforce(conn, cursor_cls, rejected: list[tuple[int, str]]) -> int:
    """Hide rejected rows. Snapshot first so --revert can restore them."""
    if not rejected:
        return 0
    ids = [pid for pid, _ in rejected]
    with conn.cursor(cursor_factory=cursor_cls) as cur:
        cur.execute("""SELECT id, is_no_gradeable_claim, outcome, evaluation_summary,
                              evaluated_at FROM predictions WHERE id = ANY(%s)""", (ids,))
        prior = {r["id"]: dict(r) for r in cur.fetchall()}
    for pid in ids:
        if pid in prior:
            append_jsonl(SNAPSHOT_FILE, {"mark": MARK, **prior[pid]})
    n = 0
    with conn.cursor() as cur:
        for pid, reason in rejected:
            cur.execute(ENFORCE_SQL, {"id": pid, "mark": MARK, "reason": reason})
            n += cur.rowcount
    conn.commit()
    return n


def revert(commit: bool) -> None:
    snaps = [s for s in read_jsonl(SNAPSHOT_FILE) if s.get("mark") == MARK]
    latest = {}
    for s in snaps:                 # first snapshot per id = the original state
        latest.setdefault(int(s["id"]), s)
    log(f"revert: {len(latest)} rows in snapshot ({'COMMIT' if commit else 'DRY-RUN'})")
    if not commit or not latest:
        return
    conn, _ = db_connect()
    with conn.cursor() as cur:
        for pid, s in latest.items():
            cur.execute("""UPDATE predictions SET is_no_gradeable_claim=%s, outcome=%s,
                                  evaluation_summary=%s, evaluated_at=%s
                           WHERE id=%s AND evaluation_summary LIKE %s""",
                        (bool(s["is_no_gradeable_claim"]), s["outcome"],
                         s["evaluation_summary"], s["evaluated_at"], pid,
                         f"[{MARK}]%"))
    conn.commit()
    log(f"revert: restored {len(latest)} rows")


def apply_shadow(commit: bool) -> None:
    """Enforce past shadow verdicts. The latest verdict per id wins."""
    latest = {}
    for v in read_jsonl(VERDICTS_FILE):
        latest[int(v["id"])] = v
    rejected = [(pid, str(v.get("reason") or "other")) for pid, v in sorted(latest.items())
                if v.get("mode") == "shadow" and not v.get("valid")]
    log(f"apply-shadow: {len(rejected)} rejected rows in shadow verdicts "
        f"({'COMMIT' if commit else 'DRY-RUN'})")
    if not commit or not rejected:
        return
    conn, cursor_cls = db_connect()
    hidden = 0
    for i in range(0, len(rejected), 100):
        hidden += enforce(conn, cursor_cls, rejected[i:i + 100])
    conn.close()
    log(f"apply-shadow: hid {hidden} rows (others were already hidden by another flag)")


# ── one pass ───────────────────────────────────────────────────────────────
def skips_line(total: int, by_reason: dict) -> str:
    if not total:
        return "0"
    return f"{total} (" + ", ".join(f"{k} {n}" for k, n in by_reason.items()) + ")"


def count_skipped(conn, st: dict) -> None:
    """Say how many new youtube/x rows the rule kept from the judge, and why.
    Keeps its own cursor (skip_id), so rows after the last judged one are
    counted too. Reads only; a failure is logged and never stops the run."""
    try:
        after = int(st.get("skip_id", st["last_id"]))
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(id),0) FROM predictions")
            upto = int(list(cur.fetchone())[0])
            if upto <= after:
                return
            cur.execute(skip_sql(), (after, upto, f"%[{MARK}]%"))
            by_reason = {str(r[0]): int(r[1]) for r in (list(x) for x in cur.fetchall())}
        conn.rollback()
        total = sum(by_reason.values())
        append_jsonl(SKIPS_FILE, {"at": datetime.now(timezone.utc).isoformat(),
                                  "after_id": after, "upto_id": upto,
                                  "total": total, "by_reason": by_reason})
        st["skip_id"] = upto
        save_state(st)
        log(f"kept from the judge by the rule, ids {after + 1} to {upto}: "
            f"{skips_line(total, by_reason)}")
    except Exception as exc:  # noqa: BLE001 - a count must never stop the judging
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        log(f"skip count failed ({type(exc).__name__}); judging goes on")


def run_once(start_id: int | None) -> int:
    if MODE not in ("shadow", "enforce"):
        log(f"PREDICTION_JUDGE_MODE={MODE!r}: nothing to do")
        return 0
    st = load_state()
    if start_id is not None:
        st["last_id"] = start_id
        save_state(st)
    conn, cursor_cls = db_connect()
    if "last_id" not in st:
        # First run without --start-id: judge only rows inserted from now on.
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(id),0) FROM predictions")
            st["last_id"] = int(cur.fetchone()[0])
        save_state(st)
        log(f"first run: cursor set to current max id {st['last_id']}")
    count_skipped(conn, st)
    rows = fetch_new_rows(conn, cursor_cls, st["last_id"], MAX_ROWS)
    if not rows:
        log(f"no new rows after id {st['last_id']}")
        return 0
    log(f"{len(rows)} new rows after id {st['last_id']} (mode={MODE}, model={MODEL})")
    template, sha = prompt_template(), prompt_sha()
    cands = [candidate_from_row(r) for r in rows]
    by_id = {r["id"]: r for r in rows}
    judged = rejected_total = hidden_total = 0
    for i in range(0, len(cands), BATCH):
        batch = cands[i:i + BATCH]
        try:
            answers = judge_batch(batch, template)
        except RuntimeError as exc:
            log(f"stopping this run, cursor stays at {st['last_id']}: {exc}")
            return 2
        now = datetime.now(timezone.utc).isoformat()
        rejected = []
        for c in batch:
            a = answers[c["id"]]
            r = by_id[c["id"]]
            append_jsonl(VERDICTS_FILE, {
                "id": c["id"], "at": now, "source": c["source"], "ticker": c["ticker"],
                "valid": a["valid"], "reason": a["reason"],
                "judge_direction": a["direction"], "extractor_direction": r["direction"],
                "mode": MODE, "model": MODEL, "prompt": PROMPT_NAME, "prompt_sha": sha})
            if not a["valid"]:
                rejected.append((c["id"], a["reason"]))
        if MODE == "enforce":
            hidden_total += enforce(conn, cursor_cls, rejected)
        judged += len(batch)
        rejected_total += len(rejected)
        st["last_id"] = max(c["id"] for c in batch)
        save_state(st)
    conn.close()
    log(f"done: judged {judged}, rejected {rejected_total}"
        + (f", hidden {hidden_total}" if MODE == "enforce" else " (shadow: nothing changed)"))
    return 0


# ── report ─────────────────────────────────────────────────────────────────
def report(days: int) -> str:
    since = datetime.now(timezone.utc) - timedelta(days=days)

    def recent(recs):
        out = []
        for r in recs:
            try:
                if datetime.fromisoformat(r["at"]) >= since:
                    out.append(r)
            except (KeyError, ValueError):
                pass
        return out

    v = recent(read_jsonl(VERDICTS_FILE))
    u = recent(read_jsonl(USAGE_FILE))
    lines = [f"Prediction judge, last {days} days"]
    if v:
        valid = sum(1 for r in v if r["valid"])
        lines.append(f"rows judged: {len(v)}  valid: {valid} ({100*valid/len(v):.0f}%)  "
                     f"rejected: {len(v)-valid}")
        for src in ("youtube", "x"):
            s = [r for r in v if r["source"] == src]
            if s:
                ok = sum(1 for r in s if r["valid"])
                lines.append(f"  {src}: {len(s)} judged, {ok} valid ({100*ok/len(s):.0f}%)")
        reasons = Counter(r["reason"] for r in v if not r["valid"])
        lines.append("reject reasons: " + ", ".join(f"{k} {n}" for k, n in reasons.most_common()))
        flips = sum(1 for r in v if r["valid"] and r["judge_direction"]
                    and r["extractor_direction"] and r["judge_direction"] != r["extractor_direction"])
        lines.append(f"valid rows where judge direction != extractor direction: {flips}")
    else:
        lines.append("no verdicts in this window")
    k = recent(read_jsonl(SKIPS_FILE))
    if k:
        by = Counter()
        for r in k:
            by.update(r.get("by_reason") or {})
        lines.append("kept from the judge by the rule (flagged at insert): "
                     + skips_line(sum(by.values()), dict(by.most_common())))
    if u:
        tin = sum(r.get("input_tokens", 0) + r.get("cache_read_tokens", 0)
                  + r.get("cache_write_tokens", 0) for r in u)
        tout = sum(r.get("output_tokens", 0) for r in u)
        usd = sum(r.get("api_equiv_usd", 0) or 0 for r in u)
        secs = sum(r.get("seconds", 0) for r in u)
        lines.append(f"calls: {len(u)}  input tokens: {tin:,}  output tokens: {tout:,}  "
                     f"model time: {secs/60:.1f} min")
        lines.append(f"same calls on the paid API would cost: ${usd:.2f} "
                     f"(${usd/max(days,1)*30:.2f}/month at this rate); on Max: $0")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--start-id", type=int, help="set the cursor (judge rows with id > N)")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--revert", action="store_true")
    ap.add_argument("--apply-shadow", action="store_true")
    ap.add_argument("--commit", action="store_true")
    a = ap.parse_args(argv)
    if a.report:
        print(report(a.days))
        return 0
    if a.revert:
        revert(a.commit)
        return 0
    if a.apply_shadow:
        apply_shadow(a.commit)
        return 0
    return run_once(a.start_id)


if __name__ == "__main__":
    sys.exit(main())
