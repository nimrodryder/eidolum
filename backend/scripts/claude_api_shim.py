#!/usr/bin/env python3
"""Stand-in for `claude -p` on the server, backed by the Claude API.

The PC collectors (X scout, newsletters/Bluesky, prediction judge) call the
Claude Code CLI as `claude -p --model haiku --output-format json` with the
prompt on stdin, and read back its JSON envelope. The Railway worker has no
Claude Code sign-in, so jobs/server_collectors.py points CLAUDE_BIN at this
file instead. It sends the same prompt to the Messages API and prints the
same envelope shape, so the collectors run unchanged:

    {"type": "result", "is_error": false, "result": "<text>",
     "duration_ms": ..., "total_cost_usd": ..., "usage": {...},
     "modelUsage": {"<model id>": {...}}}

The collectors remove ANTHROPIC_API_KEY from the environment before they
start `claude` (so the PC never bills the API by accident). This shim reads
its key from EIDOLUM_SHIM_API_KEY, which only the server runner sets.

Spend guard: every call adds its cost to EIDOLUM_SHIM_USAGE_FILE (one JSON
line per call). Before a call, the shim adds up that file plus
EIDOLUM_SHIM_SPENT_BEFORE (what earlier runs spent today) and refuses once
EIDOLUM_SHIM_DAILY_USD_CAP is reached. A refusal is returned as is_error with
a message that does not contain the words the collectors treat as a usage
limit, so they fail the batch instead of sleeping and retrying forever.

Env:
  EIDOLUM_SHIM_API_KEY        Claude API key (required)
  EIDOLUM_SHIM_USAGE_FILE     JSON-lines spend log for this run (required)
  EIDOLUM_SHIM_DAILY_USD_CAP  stop line in USD for the UTC day (default 1.00)
  EIDOLUM_SHIM_SPENT_BEFORE   USD already spent today by earlier runs (default 0)
  EIDOLUM_SHIM_HAIKU_MODEL    model for the `haiku` alias (default claude-haiku-5-5)
  EIDOLUM_SHIM_SONNET_MODEL   model for the `sonnet` alias (default claude-sonnet-5-5)
  EIDOLUM_SHIM_MAX_TOKENS     max_tokens per call (default 16000)
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

# USD per million tokens: (input, output). Cache reads bill at 0.1x input,
# cache writes at 1.25x. Unknown models are priced like Sonnet (the higher
# of the two), so the cap errs on the safe side.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
}
FALLBACK_PRICE = PRICES["claude-sonnet-5-5"]


def resolve_model(alias: str) -> str:
    a = (alias or "haiku").strip().lower()
    if a == "haiku":
        return os.environ.get("EIDOLUM_SHIM_HAIKU_MODEL", "").strip() or "claude-haiku-5-5"
    if a == "sonnet":
        return os.environ.get("EIDOLUM_SHIM_SONNET_MODEL", "").strip() or "claude-sonnet-5-5"
    return alias.strip()


def cost_usd(model: str, usage: dict) -> float:
    p_in, p_out = PRICES.get(model, FALLBACK_PRICE)
    tokens_in = (usage.get("input_tokens") or 0) \
        + 0.1 * (usage.get("cache_read_input_tokens") or 0) \
        + 1.25 * (usage.get("cache_creation_input_tokens") or 0)
    return (tokens_in * p_in + (usage.get("output_tokens") or 0) * p_out) / 1_000_000


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def spent_in_file(path: str) -> float:
    total = 0.0
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("day") == today():
                    total += float(rec.get("usd") or 0)
    except FileNotFoundError:
        pass
    return total


def envelope(text: str, *, is_error: bool, model: str = "", usage: dict | None = None,
             usd: float = 0.0, started: float | None = None) -> dict:
    usage = usage or {}
    return {
        "type": "result",
        "subtype": "error" if is_error else "success",
        "is_error": is_error,
        "result": text,
        "duration_ms": int((time.time() - (started or time.time())) * 1000),
        "total_cost_usd": round(usd, 6),
        "usage": usage,
        "modelUsage": {model: {"inputTokens": usage.get("input_tokens") or 0,
                               "outputTokens": usage.get("output_tokens") or 0,
                               "costUSD": round(usd, 6)}} if model else {},
    }


def call_api(model: str, prompt: str, api_key: str, max_tokens: int):
    """One Messages API call. Returns (text, usage dict)."""
    import anthropic

    client = anthropic.Anthropic(api_key=api_key, max_retries=4, timeout=600.0)
    resp = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    if getattr(resp, "stop_reason", None) == "refusal":
        raise RuntimeError("model declined the request (stop_reason=refusal)")
    text = "".join(getattr(b, "text", "") for b in resp.content
                   if getattr(b, "type", "") == "text")
    u = resp.usage
    usage = {
        "input_tokens": getattr(u, "input_tokens", 0) or 0,
        "output_tokens": getattr(u, "output_tokens", 0) or 0,
        "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
        "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
    }
    return text, usage


def main(argv=None, stdin=None, stdout=None, api=call_api) -> int:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("-p", "--print", dest="print_mode", action="store_true")
    ap.add_argument("--model", default="haiku")
    ap.add_argument("--output-format", default="json")
    args, _ignored = ap.parse_known_args(argv)  # --strict-mcp-config etc. are no-ops here

    started = time.time()
    model = resolve_model(args.model)

    def out(env: dict, code: int) -> int:
        stdout.write(json.dumps(env) + "\n")
        stdout.flush()
        return code

    api_key = os.environ.get("EIDOLUM_SHIM_API_KEY", "").strip()
    usage_file = os.environ.get("EIDOLUM_SHIM_USAGE_FILE", "").strip()
    if not api_key or not usage_file:
        return out(envelope("server shim is not configured (no API key or usage file)",
                            is_error=True), 1)
    cap = float(os.environ.get("EIDOLUM_SHIM_DAILY_USD_CAP", "1.00") or 1.0)
    before = float(os.environ.get("EIDOLUM_SHIM_SPENT_BEFORE", "0") or 0)
    spent = before + spent_in_file(usage_file)
    if spent >= cap:
        return out(envelope(f"server spend cap reached: ${spent:.3f} of ${cap:.2f} today",
                            is_error=True), 1)

    prompt = stdin.read()
    max_tokens = int(os.environ.get("EIDOLUM_SHIM_MAX_TOKENS", "16000") or 16000)
    try:
        text, usage = api(model, prompt, api_key, max_tokens)
    except Exception as exc:  # report as the CLI would, without "limit" wording
        msg = str(exc).replace("rate limit", "busy").replace("limit", "cap")[:300]
        return out(envelope(f"API call failed: {type(exc).__name__}: {msg}",
                            is_error=True, model=model, started=started), 1)
    usd = cost_usd(model, usage)
    with open(usage_file, "a", encoding="utf-8") as f:
        f.write(json.dumps({"day": today(), "at": datetime.now(timezone.utc).isoformat(),
                            "model": model, "usd": round(usd, 6), **usage}) + "\n")
    return out(envelope(text, is_error=False, model=model, usage=usage, usd=usd,
                        started=started), 0)


if __name__ == "__main__":
    sys.exit(main())
