"""Shared plumbing for the free-source collectors.

Everything here is standard library only, so the probe (no database) runs
anywhere Python 3.10+ and the `claude` CLI are installed.

Three things live here:
  * polite HTTP: one honest User-Agent, robots.txt respected for feed
    fetches, a pause between requests to the same host, conditional GET so
    an unchanged feed costs one tiny request;
  * `claude -p` on the Claude subscription (billing variables are scrubbed
    from the environment, so a call can never fall back to the paid API);
  * small state helpers: JSON files, JSONL logs, on/off flag files.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from datetime import datetime, timezone
from pathlib import Path

# FREE_SOURCES_CONTACT: a monitored e-mail address shown to site owners in the
# User-Agent, so an author can ask to be left out. Set it before going live.
_CONTACT = os.environ.get("FREE_SOURCES_CONTACT", "").strip()
USER_AGENT = os.environ.get(
    "FREE_SOURCES_USER_AGENT",
    "EidolumFeedReader/1.0 (+https://www.eidolum.com; reads public feeds"
    + (f"; contact {_CONTACT}" if _CONTACT else "") + ")")
HTTP_TIMEOUT_S = 30
MAX_BODY_BYTES = 8_000_000          # a feed larger than this is cut, not loaded
HOST_PAUSE_S = float(os.environ.get("FREE_SOURCES_HOST_PAUSE", "2.0"))

STATE_DIR = Path(os.environ.get(
    "FREE_SOURCES_STATE", os.path.expanduser("~/eidolum-ops/free_sources")))
FLAG_DIR = Path(os.environ.get(
    "FREE_SOURCES_FLAG_DIR", os.path.expanduser("~/quantanalytics")))

MODEL = os.environ.get("FREE_SOURCES_MODEL", "haiku")
CALL_TIMEOUT_S = 900
LIMIT_BACKOFF_S = 900
# Variables that would route `claude -p` to paid API billing.
_API_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
            "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
            "AWS_BEARER_TOKEN_BEDROCK", "CLAUDECODE")
_LIMIT_WORDS = ("usage limit", "rate limit", "limit reached", "limit will reset")


# ── logging / state ────────────────────────────────────────────────────────
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(msg: str) -> None:
    print(f"{now_iso()} {msg}", flush=True)


def load_json(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def save_json(path: Path, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str),
                   encoding="utf-8")
    tmp.replace(path)


def append_jsonl(path: Path, rec: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")


def flag_enabled(name: str) -> bool:
    """On/off switch, off unless someone turned it on.

    `name` is e.g. "newsletter_scout". On when env NEWSLETTER_SCOUT_ENABLED
    is truthy, or the file <FLAG_DIR>/.newsletter_scout_enabled holds 1.
    """
    truthy = ("1", "true", "yes", "on")
    if os.environ.get(f"{name.upper()}_ENABLED", "").strip().lower() in truthy:
        return True
    try:
        return (FLAG_DIR / f".{name}_enabled").read_text().strip().lower() in truthy
    except OSError:
        return False


# ── polite HTTP ────────────────────────────────────────────────────────────
class Fetcher:
    """GET with one User-Agent, a per-host pause and a robots.txt check."""

    def __init__(self, opener=None, sleep=time.sleep, clock=time.monotonic):
        self._open = opener or urllib.request.urlopen
        self._sleep = sleep
        self._clock = clock
        self._last: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def _pause(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            wait = HOST_PAUSE_S - (self._clock() - last)
            if wait > 0:
                self._sleep(wait)
        self._last[host] = self._clock()

    def _raw(self, url: str, headers: dict | None = None):
        req = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT, "Accept-Encoding": "gzip",
            "Accept": "application/rss+xml, application/atom+xml, application/xml, "
                      "application/json, text/xml, */*;q=0.5",
            **(headers or {})})
        with self._open(req, timeout=HTTP_TIMEOUT_S) as resp:
            body = resp.read(MAX_BODY_BYTES + 1)[:MAX_BODY_BYTES]
            if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
                body = gzip.decompress(body)
            return resp.status, dict(resp.headers.items()), body

    def allowed(self, url: str) -> bool:
        """robots.txt verdict for our User-Agent. A missing or unreadable
        robots.txt means no rule was published, so the fetch is allowed."""
        parts = urllib.parse.urlsplit(url)
        root = f"{parts.scheme}://{parts.netloc}"
        if root not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                self._pause(parts.netloc)
                status, _, body = self._raw(root + "/robots.txt")
                rp.parse(body.decode("utf-8", "replace").splitlines())
                self._robots[root] = rp if status == 200 else None
            except Exception:
                self._robots[root] = None
        rp = self._robots[root]
        return True if rp is None else rp.can_fetch(USER_AGENT, url)

    def get(self, url: str, etag: str | None = None, modified: str | None = None,
            check_robots: bool = True) -> dict:
        """Returns {status, body(bytes), etag, modified}. status 304 = unchanged,
        0 = network error, -1 = robots.txt disallows it."""
        if check_robots and not self.allowed(url):
            return {"status": -1, "body": b"", "etag": None, "modified": None}
        headers = {}
        if etag:
            headers["If-None-Match"] = etag
        if modified:
            headers["If-Modified-Since"] = modified
        self._pause(urllib.parse.urlsplit(url).netloc)
        try:
            status, h, body = self._raw(url, headers)
        except urllib.error.HTTPError as e:
            return {"status": e.code, "body": b"", "etag": None, "modified": None}
        except Exception as e:  # DNS, TLS, timeout, bad gzip
            return {"status": 0, "body": b"", "etag": None, "modified": None,
                    "error": str(e)[:200]}
        low = {k.lower(): v for k, v in h.items()}
        return {"status": status, "body": body, "etag": low.get("etag"),
                "modified": low.get("last-modified")}

    def get_json(self, url: str, check_robots: bool = False):
        r = self.get(url, check_robots=check_robots)
        if r["status"] != 200:
            raise RuntimeError(f"HTTP {r['status']} for {url[:120]}")
        return json.loads(r["body"].decode("utf-8", "replace"))


# ── claude -p (subscription) ───────────────────────────────────────────────
def extract_json_array(text: str) -> list:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end < start:
        raise ValueError("no JSON array in model output")
    out = json.loads(text[start:end + 1])
    if not isinstance(out, list):
        raise ValueError("model output is not a JSON array")
    return out


def call_claude(prompt: str, model: str | None = None) -> tuple[str, dict]:
    """One `claude -p` call. Returns (text, usage stats)."""
    exe = os.environ.get("CLAUDE_BIN") or shutil.which("claude")
    if not exe:
        raise RuntimeError("claude CLI not found (set CLAUDE_BIN)")
    env = {k: v for k, v in os.environ.items() if k not in _API_ENV}
    cmd = [exe, "-p", "--model", model or MODEL, "--output-format", "json",
           "--strict-mcp-config", "--no-session-persistence"]
    while True:
        # Empty working dir: no project CLAUDE.md can leak into the call.
        with tempfile.TemporaryDirectory() as cwd:
            res = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                                 encoding="utf-8", cwd=cwd, env=env,
                                 timeout=CALL_TIMEOUT_S)
        blob = ((res.stdout or "") + (res.stderr or "")).lower()
        if any(w in blob for w in _LIMIT_WORDS) and (res.returncode != 0
                                                     or '"is_error":true' in blob.replace(" ", "")):
            log(f"usage limit reached; waiting {LIMIT_BACKOFF_S}s")
            time.sleep(LIMIT_BACKOFF_S)
            continue
        break
    if "not logged in" in blob or "/login" in blob or "invalid api key" in blob:
        raise RuntimeError("claude CLI is not signed in (run `claude auth login`)")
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
        # What the same call would cost on the API. Not billed on the
        # subscription; it is the best size measure the CLI reports.
        "api_equiv_usd": out.get("total_cost_usd") or 0,
    }
    return out.get("result") or "", stats


def ask_json_array(prompt: str, call=None, retries: int = 3, usage_file: Path | None = None,
                   tag: str = "") -> list:
    """Call the model until it returns a JSON array; log token usage."""
    call = call or call_claude
    last = None
    for attempt in range(1, retries + 1):
        try:
            text, stats = call(prompt)
            arr = extract_json_array(text)
            append_jsonl(usage_file or STATE_DIR / "usage.jsonl",
                         {"at": now_iso(), "tag": tag, "model": MODEL, **(stats or {})})
            return arr
        except Exception as exc:
            last = exc
            log(f"[{tag}] model call attempt {attempt} failed: {exc}")
            if "not signed in" in str(exc) or "not found" in str(exc):
                break
            time.sleep(5 * attempt)
    raise RuntimeError(f"model call failed after {retries} attempts: {last}")
