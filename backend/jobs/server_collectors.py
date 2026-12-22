"""Run the PC-only collectors on the Railway worker, so they keep going when
Nimrod's PC is off.

Three collectors used to run only from cron on the PC, because they ask the
model through `claude -p` on the Claude subscription:

  x_scout           X posts of the tracked accounts (Apify search actor)
                    -> scripts/x_scout.py
  free_sources      newsletter RSS feeds and Bluesky accounts
                    -> python -m scripts.free_sources.collect
  prediction_judge  second check of new YouTube/X calls (hides non-calls)
                    -> scripts/prediction_judge/judge.py

This module runs the SAME scripts on the worker, in a subprocess, with two
substitutions:

  * `claude` is scripts/claude_api_shim.py, which sends the same prompt to the
    Claude API (Haiku) and prints the same JSON. Key: SERVER_COLLECTORS_API_KEY,
    else ANTHROPIC_API_KEY. A daily USD cap covers all three collectors.
  * The scripts keep their state in files under ~ (which accounts were scanned
    when, the judge's cursor and its undo snapshot, which feed items were
    seen). The worker's disk is wiped on every deploy, so each run gets a
    private HOME whose state files are restored from, and saved back to, the
    `config` table (keys server_files:<job>:<path>).

Everything is OFF until its switch is set on the worker:

  X_SCOUT_SERVER          off (default) | dry | live
  FREE_SOURCES_SERVER     off (default) | dry | live
                          + NEWSLETTER_SCOUT_ENABLED=1 and/or BLUESKY_SCOUT_ENABLED=1
                          (Bluesky live also needs FREE_SOURCES_CONTACT)
  PREDICTION_JUDGE_SERVER off (default) | shadow | enforce
  SERVER_LLM_DAILY_USD    shared daily cap for the model calls (default 1.00)
  SERVER_COLLECTORS_API_KEY  optional separate key for these calls

"dry" runs the collector without --live: it reads, asks the model and logs
what it would insert, and writes nothing to predictions. Turn the PC copy of a
collector off before turning on its server copy (see ops notes in the PR), or
both will scan the same accounts.
"""
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text

log = logging.getLogger(__name__)

BACKEND = Path(__file__).resolve().parent.parent
SHIM = BACKEND / "scripts" / "claude_api_shim.py"

# Files larger than this are not saved back (they are caches or logs).
MAX_SAVED_BYTES = 2_000_000
# Log files that grow forever: keep only their last lines.
TRIM_LINES = 2000

# The env the PC wrapper (ops/x_scout_daily.sh on branch x-scout-free-tier)
# gave the scout on 2026-12-10: ingest only, search actor, small budgets.
XQUIK_INPUT = ('{"searchTerms": ["{query}"], "queryType": "Latest", "maxItems": "{max}", '
               '"maxItemsPerTarget": "{max}", "inputStatus": false}')

X_SCOUT_ENV = {
    "X_SCOUT_ENABLED": "1",
    "X_SCOUT_INGEST_ONLY": "1",
    "X_SCOUT_MAX_ACCOUNTS": "15",
    "X_SCOUT_INGEST_DEPTH": "20",
    "X_SCOUT_DAILY_CAP": "0.10",
    "X_SCOUT_REAL_RUN_CAP_USD": "0.10",
    "X_SCOUT_REAL_MONTHLY_STOP_USD": "4.0",
    # kaitoeasyapi's actor was discontinued 2026-12-18; xquik's takes the same
    # search query, $0.15/1k on the free plan (tested on the PC 2026-12-21).
    "X_SCOUT_ACTOR": "xquik~x-tweet-scraper",
    "X_SCOUT_SEARCH": "1",
    "X_SCOUT_SEARCH_INPUT": XQUIK_INPUT,
    "X_SCOUT_PER_TWEET_USD": "0.00015",
    "X_SCOUT_SKIP_REPLIES": "1",
}

JOBS = {
    "x_scout": {
        "switch": "X_SCOUT_SERVER",
        "modes": ("dry", "live"),
        # paths relative to the private HOME that hold state worth keeping
        "files": ["quantanalytics/.x_scout_state.json", "eidolum-ops/x_account_tiers.json"],
        "trim": [],
        "timeout_s": 2 * 3600,
    },
    "free_sources": {
        "switch": "FREE_SOURCES_SERVER",
        "modes": ("dry", "live"),
        "files": ["eidolum-ops/free_sources/*.json", "eidolum-ops/free_sources/*.jsonl"],
        "trim": ["eidolum-ops/free_sources/usage.jsonl", "eidolum-ops/free_sources/runs.jsonl"],
        "timeout_s": 2 * 3600,
    },
    "prediction_judge": {
        "switch": "PREDICTION_JUDGE_SERVER",
        "modes": ("shadow", "enforce"),
        "files": ["eidolum-ops/prediction_judge/state.json",
                  "eidolum-ops/prediction_judge/enforce_snapshot.jsonl",
                  "eidolum-ops/prediction_judge/verdicts.jsonl",
                  "eidolum-ops/prediction_judge/usage.jsonl"],
        "trim": ["eidolum-ops/prediction_judge/verdicts.jsonl",
                 "eidolum-ops/prediction_judge/usage.jsonl"],
        "timeout_s": 50 * 60,
    },
}


# ── small helpers ───────────────────────────────────────────────────────────
def mode_of(job: str) -> str:
    spec = JOBS[job]
    m = os.environ.get(spec["switch"], "off").strip().lower()
    return m if m in spec["modes"] else "off"


def _utc_day() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def kv_get(db, key: str):
    row = db.execute(text("SELECT value FROM config WHERE key = :k"), {"k": key}).first()
    return row[0] if row else None


def kv_set(db, key: str, value: str) -> None:
    db.execute(text("INSERT INTO config (key, value) VALUES (:k, :v) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"),
               {"k": key, "v": value})


def _file_key(job: str, rel: str) -> str:
    return f"server_files:{job}:{rel}"


def _index_key(job: str) -> str:
    return f"server_files:{job}:__index__"


def _spend_key(day: str) -> str:
    return f"server_llm_usd:{day}"


def database_url() -> str:
    url = (os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL") or "").strip()
    # The scripts build their own engines from this; SQLAlchemy needs postgresql://
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


def api_key() -> str:
    return (os.environ.get("SERVER_COLLECTORS_API_KEY")
            or os.environ.get("ANTHROPIC_API_KEY") or "").strip()


def daily_cap() -> float:
    try:
        return float(os.environ.get("SERVER_LLM_DAILY_USD", "1.00"))
    except ValueError:
        return 1.0


# ── state files <-> config table ────────────────────────────────────────────
def restore_files(db, job: str, home: Path) -> list[str]:
    raw = kv_get(db, _index_key(job))
    names = json.loads(raw) if raw else []
    restored = []
    for rel in names:
        val = kv_get(db, _file_key(job, rel))
        if val is None:
            continue
        p = home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(val, encoding="utf-8")
        restored.append(rel)
    return restored


def _matches(home: Path, patterns: list[str]) -> list[Path]:
    out = []
    for pat in patterns:
        out.extend(sorted(home.glob(pat)))
    return [p for p in out if p.is_file()]


def _trimmed(path: Path, rel: str, trim: list[str]) -> str:
    body = path.read_text(encoding="utf-8", errors="replace")
    if rel in trim:
        lines = body.splitlines()
        if len(lines) > TRIM_LINES:
            body = "\n".join(lines[-TRIM_LINES:]) + "\n"
    return body


def save_files(db, job: str, home: Path) -> list[str]:
    spec = JOBS[job]
    saved = []
    for p in _matches(home, spec["files"]):
        rel = str(p.relative_to(home))
        body = _trimmed(p, rel, spec["trim"])
        if len(body.encode("utf-8")) > MAX_SAVED_BYTES:
            log.warning(f"[server_collectors:{job}] {rel} is over {MAX_SAVED_BYTES} bytes, not saved")
            continue
        kv_set(db, _file_key(job, rel), body)
        saved.append(rel)
    old = json.loads(kv_get(db, _index_key(job)) or "[]")
    kv_set(db, _index_key(job), json.dumps(sorted(set(old) | set(saved))))
    db.commit()
    return saved


# ── first-run seeds (no state from the PC yet) ──────────────────────────────
X_SEED_SQL = """
SELECT f.id, f.handle, f.name, MAX(p.prediction_date) AS last_call
FROM predictions p JOIN forecasters f ON f.id = p.forecaster_id
WHERE p.source_platform_id LIKE 'x\\_%'
  AND p.prediction_date >= NOW() - INTERVAL '60 days'
  AND f.handle IS NOT NULL
GROUP BY f.id, f.handle, f.name
ORDER BY COUNT(*) DESC
"""


def seed_x_state(db, home: Path) -> int:
    """Build ~/quantanalytics/.x_scout_state.json from the database when the PC's copy is not
    available: every X account with a collected post in the last 60 days counts
    as promoted, and its newest post date is where the next search starts."""
    path = home / "quantanalytics" / ".x_scout_state.json"
    if path.exists():
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    handles = {}
    for fid, handle, name, last in db.execute(text(X_SEED_SQL)).fetchall():
        h = (handle or "").lower().lstrip("@")
        if not h or h in handles:
            continue
        handles[h] = {"status": "promoted", "forecaster_id": fid, "display": name or handle,
                      "promoted_at": "server-seed",
                      "last_ingested": last.strftime("%Y-%m-%d") if last else None}
    path.write_text(json.dumps({"version": 1, "handles": handles, "daily_spend": {}},
                               indent=1), encoding="utf-8")
    return len(handles)


# ── the run itself ──────────────────────────────────────────────────────────
def build_env(job: str, home: Path, usage_file: Path, spent_before: float) -> dict:
    env = dict(os.environ)
    env.update({
        "HOME": str(home),
        "DATABASE_PUBLIC_URL": database_url(),
        "CLAUDE_BIN": str(home / "bin" / "claude"),
        "EIDOLUM_SHIM_API_KEY": api_key(),
        "EIDOLUM_SHIM_USAGE_FILE": str(usage_file),
        "EIDOLUM_SHIM_DAILY_USD_CAP": str(daily_cap()),
        "EIDOLUM_SHIM_SPENT_BEFORE": str(spent_before),
        "PYTHONUNBUFFERED": "1",
    })
    if job == "x_scout":
        env.update(X_SCOUT_ENV)
        env["X_SCOUT_TIERS_FILE"] = str(home / "eidolum-ops" / "x_account_tiers.json")
    elif job == "free_sources":
        env["FREE_SOURCES_STATE"] = str(home / "eidolum-ops" / "free_sources")
        env["FREE_SOURCES_FLAG_DIR"] = str(home / "flags")  # switches come from env only
    elif job == "prediction_judge":
        env["PREDICTION_JUDGE_STATE"] = str(home / "eidolum-ops" / "prediction_judge")
        env["PREDICTION_JUDGE_MODE"] = mode_of(job)
    return env


def commands(job: str, mode: str, env: dict, weekday: int) -> list[list[str]]:
    py = sys.executable
    if job == "x_scout":
        cmd = [py, str(BACKEND / "scripts" / "x_scout.py")]
        return [cmd + (["--live"] if mode == "live" else [])]
    if job == "free_sources":
        live = ["--live"] if mode == "live" else []
        out = []
        if env.get("NEWSLETTER_SCOUT_ENABLED", "").strip() in ("1", "true", "yes", "on"):
            out.append([py, "-m", "scripts.free_sources.collect", "newsletters", *live])
        if env.get("BLUESKY_SCOUT_ENABLED", "").strip() in ("1", "true", "yes", "on"):
            if live and not env.get("FREE_SOURCES_CONTACT", "").strip():
                log.warning("[server_collectors:free_sources] Bluesky live needs FREE_SOURCES_CONTACT; skipped")
            else:
                disc = ["--discover"] if weekday == 0 else []   # Mondays, as on the PC
                out.append([py, "-m", "scripts.free_sources.collect", "bluesky", *live, *disc])
        return out
    if job == "prediction_judge":
        cmd = [py, str(BACKEND / "scripts" / "prediction_judge" / "judge.py")]
        start = os.environ.get("PREDICTION_JUDGE_START_ID", "").strip()
        state = Path(env["PREDICTION_JUDGE_STATE"]) / "state.json"
        if start.isdigit() and not state.exists():
            cmd += ["--start-id", start]
        return [cmd]
    raise KeyError(job)


def _install_shim(home: Path) -> None:
    b = home / "bin"
    b.mkdir(parents=True, exist_ok=True)
    launcher = b / "claude"
    launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{SHIM}" "$@"\n', encoding="utf-8")
    launcher.chmod(0o755)


def _usage_total(path: Path) -> tuple[float, int]:
    usd, calls = 0.0, 0
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                usd += float(json.loads(line).get("usd") or 0)
                calls += 1
            except ValueError:
                continue
    return usd, calls


def run_job(job: str, db_factory, runner=subprocess.run, now=None) -> dict:
    """Run one collector once. db_factory() returns a SQLAlchemy session."""
    mode = mode_of(job)
    if mode == "off":
        return {"job": job, "status": "off"}
    if not api_key():
        return {"job": job, "status": "no_api_key"}
    if not database_url():
        return {"job": job, "status": "no_database_url"}
    if job == "x_scout" and not os.environ.get("APIFY_API_TOKEN", "").strip():
        return {"job": job, "status": "no_apify_token"}

    now = now or datetime.now(timezone.utc)
    day = now.strftime("%Y-%m-%d")
    db = db_factory()
    try:
        spent_before = float(kv_get(db, _spend_key(day)) or 0)
        if spent_before >= daily_cap():
            return {"job": job, "status": "daily_cap_reached", "spent_usd": round(spent_before, 4)}
        root = Path(tempfile.mkdtemp(prefix=f"srvcol-{job}-"))
        try:
            home = root / "home"
            home.mkdir()
            (home / "quantanalytics").mkdir()  # the X scripts write their caches here
            restored = restore_files(db, job, home)
            seeded = seed_x_state(db, home) if job == "x_scout" else 0
            db.commit()  # release the read transaction before a long run
            _install_shim(home)
            usage_file = root / "llm_usage.jsonl"
            env = build_env(job, home, usage_file, spent_before)
            results = []
            for cmd in commands(job, mode, env, now.weekday()):
                log.info(f"[server_collectors:{job}] mode={mode} run: {' '.join(cmd[1:])}")
                try:
                    proc = runner(cmd, cwd=str(BACKEND), env=env, capture_output=True,
                                  text=True, timeout=JOBS[job]["timeout_s"])
                    rc, out = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
                except subprocess.TimeoutExpired as exc:
                    rc, out = -9, f"timeout after {exc.timeout}s"
                for line in out.splitlines()[-60:]:
                    log.info(f"[server_collectors:{job}] | {line}")
                results.append(rc)
            usd, calls = _usage_total(usage_file)
            kv_set(db, _spend_key(day), f"{spent_before + usd:.6f}")
            saved = save_files(db, job, home)
            return {"job": job, "status": "ran", "mode": mode, "exit_codes": results,
                    "model_calls": calls, "llm_usd": round(usd, 4),
                    "restored": len(restored), "seeded_accounts": seeded, "saved": len(saved)}
        finally:
            shutil.rmtree(root, ignore_errors=True)
    finally:
        db.close()
