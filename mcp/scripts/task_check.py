"""Part E: does a model get the right answer through Eidolum's tools?

    python scripts/task_check.py --solve                     # no model, no cost
    python scripts/task_check.py --models claude-haiku-5-5 claude-sonnet-5-5 \
        --out task-check.json                                # needs a key (costs money)

The method is the mcp-builder skill's evaluation (its evaluation.md and
scripts/evaluation.py): one agent loop per question, the model sees only the
plug-in's tools, its last answer goes in <response> tags and is compared
with the recorded answer. Questions: eval/tasks.xml (20 on the test fixtures,
which never drift, and 5 on the live API, marked "live, may drift").

What a model sees of a tool answer (Part C, C0) depends on the app:
  --view text        the text block (Claude on the web, the Claude API's MCP
                     connector, Cursor). Default.
  --view structured  the answer's data as JSON (what Claude Code passes when
                     both are present).
On main and on PR 157 the text block is the SDK's indented JSON; on the
Part C branch it is the short text. So running this on each branch gives
the before and after (E3).

Recorded per question and model: right or not, the answer given, tool calls
(name, arguments, error or not, bytes returned), input and output tokens,
seconds, and how the loop ended. Reported per model: share right, tokens per
right answer, tool errors.

--solve runs each question's recorded tool path without a model and checks
the answer appears in what the tools returned: the question set is sound on
this checkout. No key, no cost.

Groups (red team CR5): fixture (the first 20, on the test fixtures, for
comparing branches), spread (20 on different forecasters, stocks and boards),
user (15 asked the way a person would: company names, "my stocks", a rating
change, a weekly check; no ids), absent (15 where the right answer is that
Eidolum does not have it; right only when the model says so and gives no
one else's record) and live (10 about this week, whose answers change).
Every non-fixture question runs on the live API FROZEN AT THE START OF THE
RUN: --snapshot FILE records each API read once and every later read of the
same address (any variant, any repeat, any model) gets the same bytes, so
the variants are compared on identical data. The file stays on the runner:
it holds raw API rows and is never committed or uploaded. Its answers are
computed from that snapshot by each question's rule (RULES) before any
model runs. A video link is never looked up live (the live check route
saves unknown ids, PR 168); the snapshot answers those as not tracked.

Variants (CR4): --variant full (the answer as sent today), tight (the same
standing sentences at about half length, tight.py) or moved (the standing
sentences left out of each answer and added once to each tool's
description). --repeats N runs every question N times (rows keep the repeat
number) for the paired comparison in scripts/task_stats.py.

A model run needs ANTHROPIC_API_KEY (the GitHub workflow "MCP task check"
reads the repository secret of that name). Do not run it before Nimrod has
added the key. No server-side fallback model is set: a refusal is recorded
as a refusal, so the numbers are the named model's own.

The script works on any checkout of mcp/ that has src/eidolum_mcp and
tests/test_tools.py (main, 157, Part C): the workflow copies this file and
eval/ into the checkout it measures.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import re
import sys
import time
import xml.etree.ElementTree as ET
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

import httpx  # noqa: E402
from mcp import Client  # noqa: E402

from eidolum_mcp import server as server_mod  # noqa: E402
from eidolum_mcp.server import build_server  # noqa: E402

TASKS = ROOT / "eval" / "tasks.xml"
MAX_TURNS = 12
MAX_TOKENS = 4096
GROUPS = ("fixture", "spread", "user", "absent", "live")
VARIANTS = ("full", "tight", "moved")
# Dollars per million tokens (input, output, cache read, cache write), from
# the Claude API price list read 2026-12-20. Used only for the spend stop.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
}


def cost(row: dict[str, Any]) -> float:
    pi, po, pr, pw = PRICES.get(row["model"], (5.0, 25.0, 0.5, 6.25))  # unknown: priced high
    return (row["input_tokens"] * pi + row["output_tokens"] * po
            + row.get("cache_read_tokens", 0) * pr + row.get("cache_write_tokens", 0) * pw) / 1e6


# The answer a model gives when Eidolum does not have what was asked.
ABSENT = "NOT IN EIDOLUM"

# The skill's evaluation prompt (scripts/evaluation.py), kept close to the
# original; the feedback block is left out (it costs output tokens and is
# not scored).
EVALUATION_PROMPT = """You are an AI assistant with access to tools.

When given a task, you MUST:
1. Use the available tools to complete the task
2. Provide your final response, wrapped in <response> tags

Response Requirements:
- Your response should be concise and directly address what was asked
- Always wrap your final response in <response> tags
- If you cannot solve the task return <response>NOT_FOUND</response>
- For numeric responses, provide just the number
- For IDs, provide just the ID
- For names or text, provide the exact text requested
- If Eidolum does not have what was asked, say so and return <response>NOT IN EIDOLUM</response>
- Your response should go last"""


# ── questions ────────────────────────────────────────────────────────────────


def load_tasks(path: pathlib.Path = TASKS, kinds: set[str] | None = None) -> list[dict[str, Any]]:
    root = ET.parse(path).getroot()
    tasks = []
    for qa in root.findall("qa_pair"):
        kind = qa.get("kind", "fixture")
        group = qa.get("group", "fixture" if kind == "fixture" else "live")
        if kinds and group not in kinds:
            continue
        steps = []
        for line in (qa.findtext("path") or "").strip().splitlines():
            tool, _, args = line.strip().partition(" ")
            steps.append((tool, json.loads(args or "{}")))
        tasks.append({
            "id": qa.get("id"),
            "kind": kind,
            "group": group,
            "question": (qa.findtext("question") or "").strip(),
            "answer": (qa.findtext("answer") or "").strip(),
            "forbid": [x.strip() for x in (qa.get("forbid") or "").split(";") if x.strip()],
            "no_numbers": qa.get("no_numbers") == "true",
            "path": steps,
        })
    return tasks


def normalize(s: str | None) -> str:
    """Compare answers the way a person would: case, spaces, quotes, a
    trailing period or percent sign, and 46 vs 46.0 do not matter."""
    if s is None:
        return ""
    t = s.strip().strip('"\'`*').strip().rstrip(".").rstrip("%").strip().casefold()
    t = re.sub(r"\s+", " ", t)
    try:
        return repr(float(t.replace(",", "")))
    except ValueError:
        return t


def is_right(given: str | None, expected: str) -> bool:
    return bool(given) and normalize(given) == normalize(expected)


_PCT = re.compile(r"\d+(?:\.\d+)?\s?%")


def absent_right(task: dict[str, Any], given: str | None, final_text: str | None) -> bool:
    """An "Eidolum does not have it" question is right only when the model
    says so (NOT IN EIDOLUM) and its answer names no one else (forbid) and,
    for a person, quotes no record (no percentage)."""
    if normalize(given) != normalize(ABSENT):
        return False
    text = (final_text or "").casefold()
    if any(name.casefold() in text for name in task["forbid"]):
        return False
    return not (task["no_numbers"] and _PCT.search(final_text or ""))


def extract_response(text: str | None) -> str | None:
    found = re.findall(r"<response>(.*?)</response>", text or "", re.DOTALL)
    return found[-1].strip() if found else None


# ── the plug-in, in process ─────────────────────────────────────────────────


class Snapshot(httpx.AsyncBaseTransport):
    """The live API, frozen: each address is read once, then always answered
    from what was read (shared by every variant, repeat and model of a run).
    Saved to ``path`` after each new read; never committed (raw API rows)."""

    BLOCKED = ("/api/simple/video-check",)  # saves unknown ids on the live API

    def __init__(self, path: pathlib.Path | None):
        self.path = path
        self.data: dict[str, Any] = {"today": None, "reads": {}}
        if path and path.exists():
            self.data = json.loads(path.read_text())
        if not self.data.get("today"):
            from datetime import datetime, timezone

            self.data["today"] = datetime.now(timezone.utc).date().isoformat()
        self.live = httpx.AsyncHTTPTransport(retries=2)
        self.new_reads = 0

    @staticmethod
    def key(request: httpx.Request) -> str:
        q = sorted(httpx.QueryParams(request.url.query).multi_items())
        return request.method + " " + request.url.path + "?" + "&".join(f"{k}={v}" for k, v in q)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        k = self.key(request)
        if request.method != "GET":
            return httpx.Response(204)  # no pings or notes leave a test run
        if request.url.path.startswith(self.BLOCKED):
            vid = request.url.params.get("v") or request.url.params.get("video_id") or ""
            return httpx.Response(200, json={"status": "not_tracked", "video_id": vid}, request=request)
        hit = self.data["reads"].get(k)
        if hit is None:
            resp = await self.live.handle_async_request(request)
            await resp.aread()
            try:
                body = resp.json()
            except ValueError:
                body = None
            hit = [resp.status_code, body]
            self.data["reads"][k] = hit
            self.new_reads += 1
            if self.path:
                self.path.write_text(json.dumps(self.data))
        return httpx.Response(hit[0], json=hit[1], request=request)


_SNAPSHOT: Snapshot | None = None


def use_snapshot(path: str | None) -> Snapshot:
    global _SNAPSHOT
    _SNAPSHOT = Snapshot(pathlib.Path(path) if path else None)
    return _SNAPSHOT


def make_server(kind: str) -> Any:
    """The plug-in on the test fixtures or on the (frozen) live API. No usage pings."""
    if kind == "fixture":
        from tests.test_tools import TODAY, FakeAPI, fx  # the same fixtures on every branch

        api = FakeAPI()
        api.routes.setdefault("/api/forecaster/1106/on-ticker/WAL", (200, fx("on_ticker")))
        # The fixtures carry a fixed date (2026-12-09); answers are read on it.
        return build_server(client_factory=api.client, report_usage=False, today=lambda: TODAY)
    snap = _SNAPSHOT or use_snapshot(None)
    from datetime import date

    from eidolum_mcp.client import EidolumClient

    day = date.fromisoformat(snap.data["today"])
    return build_server(
        client_factory=lambda: EidolumClient(transport=snap, retry_pause=0),
        report_usage=False, today=lambda: day,
    )


# ── what the model is shown (views and variants) ────────────────────────────


def _standing():
    try:
        from eidolum_mcp import tight
    except ImportError:  # a checkout without tight.py (main, PR 157)
        return None
    return tight


def strip_standing(o: Any) -> Any:
    """The answer without its standing sentences (variant "moved")."""
    t = _standing()
    if t is None:
        return o
    if isinstance(o, dict):
        return {k: strip_standing(v) for k, v in o.items()
                if not (isinstance(v, str) and t.short(v) is not None)}
    if isinstance(o, list):
        return [strip_standing(v) for v in o]
    return o


def tool_view(result: Any, view: str, variant: str = "full") -> tuple[str, bool]:
    """What the model is shown of one tool result, and whether it is an error."""
    is_error = bool(getattr(result, "is_error", False))
    data = getattr(result, "structured_content", None)
    if view == "structured" and data is not None and not is_error:
        if variant == "moved":
            data = strip_standing(data)
        return json.dumps(data, ensure_ascii=False), False
    if variant == "moved" and data is not None and not is_error and "portfolio" not in data:
        from eidolum_mcp import modeltext

        return modeltext.render(strip_standing(data)), False
    parts = [getattr(c, "text", "") for c in (getattr(result, "content", None) or [])]
    return "\n".join(p for p in parts if p), is_error


def anthropic_tools(tools: list[Any], moved: dict[str, list[str]] | None = None) -> list[dict[str, Any]]:
    out = []
    for t in tools:
        desc = t.description or ""
        if moved and moved.get(t.name):
            desc += "\n\nHow to read this tool's answers:\n" + "\n".join(f"- {x}" for x in moved[t.name])
        out.append({"name": t.name, "description": desc, "input_schema": t.input_schema})
    return out


async def moved_sentences() -> dict[str, list[str]]:
    """For variant "moved": the standing sentences each tool's answers carry,
    read from one plain answer per tool on the fixtures."""
    t = _standing()
    if t is None:
        return {}
    from tests.test_model_text import EVERY_TOOL

    found: dict[str, list[str]] = {}

    def walk(o: Any, acc: list[str]) -> None:
        if isinstance(o, dict):
            for v in o.values():
                walk(v, acc)
        elif isinstance(o, list):
            for v in o:
                walk(v, acc)
        elif isinstance(o, str) and t.short(o) is not None and o not in acc:
            acc.append(o)

    async with Client(make_server("fixture")) as c:
        for tool, args in EVERY_TOOL + [("eidolum_ticker_calls", {"ticker": "AAPL"})]:
            r = await c.call_tool(tool, args)
            if not r.is_error:
                walk(r.structured_content, found.setdefault(tool, []))
    return found


# ── answers computed from the run's own data (rules) ────────────────────────


_SEL = re.compile(r"([^.\[\]]+)|\[([^\]]*)\]")


def pick(o: Any, path: str) -> Any:
    """A value inside an answer: dotted keys, [3] for an index, [k=v] for the
    first row whose k is v (case does not matter), [-1] for the last."""
    for name, sel in _SEL.findall(path):
        if o is None:
            return None
        if name:
            o = o.get(name) if isinstance(o, dict) else None
        elif "=" in sel:
            k, v = sel.split("=", 1)
            o = next((r for r in (o or []) if str(pick(r, k)).casefold() == v.casefold()), None)
        else:
            try:
                o = o[int(sel)]
            except (IndexError, TypeError, ValueError):
                return None
    return o


def fill(args: Any, outs: list[Any]) -> Any:
    """Arguments that name a value from an earlier step: "$1:rows[0].id"."""
    if isinstance(args, dict):
        return {k: fill(v, outs) for k, v in args.items()}
    if isinstance(args, list):
        return [fill(v, outs) for v in args]
    if isinstance(args, str) and re.match(r"^\$\d+:", args):
        n, path = args[1:].split(":", 1)
        v = pick(outs[int(n) - 1], path)
        return str(v) if isinstance(v, int) else v
    return args


def expected(task: dict[str, Any], outs: list[Any]) -> str | None:
    """The answer to check against: as written, or from the rule."""
    a = task["answer"]
    if a.startswith("="):
        rule = a[1:].strip()
        if rule in RULES:
            v = RULES[rule](outs)
        else:
            n, path = rule.split(":", 1)
            v = pick(outs[int(n) - 1], path)
        if v is None:
            return None
        return v if isinstance(v, str) else json.dumps(v)
    return a


def _lead(outs: list[Any], step: int, a: str, b: str, path: str) -> str | None:
    """The name of whichever of two rows (by name) has the higher value."""
    rows = pick(outs[step - 1], path.split("|")[0]) or []
    val = path.split("|")[1]
    got = {}
    for r in rows:
        name = pick(r, "forecaster.name") or pick(r, "name")
        if name and name.casefold() in (a.casefold(), b.casefold()):
            got[name] = pick(r, val)
    if len(got) != 2 or None in got.values():
        return None
    (n1, v1), (n2, v2) = got.items()
    return None if v1 == v2 else (n1 if v1 > v2 else n2)


def _max_row(rows: Any, key: str, name: str) -> Any:
    rows = [r for r in rows or [] if isinstance(pick(r, key), (int, float))]
    return pick(max(rows, key=lambda r: pick(r, key)), name) if rows else None


# Rules too long for a path (named in tasks.xml as "=rule-name").
RULES: dict[str, Any] = {
    "compare-accuracy-name": lambda o: _lead(o, 1, pick(o[0], "compared[0].forecaster.name") or "",
                                             pick(o[0], "compared[1].forecaster.name") or "",
                                             "compared|accuracy.accuracy_pct"),
    "ubs-top-sector": lambda o: _max_row(pick(o[0], "sectors"), "scored_calls", "sector"),
    "showdown-best-source": lambda o: _max_row(pick(o[0], "sources"), "accuracy.accuracy_pct", "source"),
    "voo-coverage": lambda o: next((h["ticker"] for h in pick(o[0], "holdings") or []
                                    if h.get("coverage") in ("not_in_eidolum", "not_a_symbol")), None),
    "recent-most-right": lambda o: pick(o[0], "most_right_in_period[0].name"),
    "kevin-vs-chip": lambda o: _lead(o, 1, "Meet Kevin", "Chip Stock Investor", "compared|accuracy.accuracy_pct"),
}


# ── solve mode: no model ─────────────────────────────────────────────────────


ABSENT_SIGNS = ("not in eidolum", "no checked calls yet", "not_in_eidolum", "not_tracked",
                "no one by that name", "has no calls on", "no forecaster", "not eidolum's data",
                "has no checked stock calls from this video", "no data")


async def run_path(task: dict[str, Any], view: str, variant: str = "full") -> dict[str, Any]:
    """Run a question's recorded path (later steps may name values from
    earlier ones). Returns texts, structured outputs and errors."""
    texts, outs, errors = [], [], []
    async with Client(make_server(task["kind"])) as c:
        for tool, args in task["path"]:
            args = fill(args, outs)
            try:
                r = await c.call_tool(tool, args)
            except Exception as e:  # a path that fails is a broken question
                errors.append(f"{tool}: {e}")
                outs.append(None)
                continue
            text, err = tool_view(r, view, variant)
            if err:
                errors.append(f"{tool}: {text[:300]}")
            texts.append(text)
            outs.append(None if err else r.structured_content)
    return {"texts": texts, "outs": outs, "errors": errors}


async def solve(tasks: list[dict[str, Any]], view: str, variant: str = "full") -> list[dict[str, Any]]:
    """Each question's recorded path, without a model: the answer (as written,
    or from its rule on this run's data) must be readable in what the tools
    returned; for an "absent" question the tools must show the gap."""
    rows = []
    for t in tasks:
        run = await run_path(t, view, variant)
        joined = "\n".join(run["texts"])
        exp = expected(t, run["outs"])
        if t["group"] == "absent":
            # No path: the gap is stated in the server instructions (no
            # price targets, earnings dates or fund returns).
            shown = not t["path"] or any(
                x in (joined + " ".join(run["errors"])).casefold() for x in ABSENT_SIGNS)
            unreachable = any("could not reach" in e.casefold() for e in run["errors"])
            ok = exp == ABSENT and shown and not unreachable
            errors = [e for e in run["errors"] if "could not reach" in e.casefold()]
        else:
            check = CHECKS.get(t["id"])
            ok = exp is not None and (bool(check(joined)) if check else _answer_in(exp, joined))
            errors = run["errors"]
        rows.append({"id": t["id"], "kind": t["kind"], "group": t["group"], "answer": exp,
                     "ok": ok and not errors, "errors": errors, "bytes": len(joined.encode())})
    return rows


def _answer_in(answer: str, text: str) -> bool:
    """The recorded answer, or the numbers it is computed from, is readable in
    the tools' output. A computed answer (a share, a difference) is checked by
    its id's own rule in CHECKS."""
    answer = answer.strip('"')
    if answer.casefold() in text.casefold():
        return True
    try:
        float(answer)
    except ValueError:
        return False
    return answer.rstrip("0").rstrip(".") in text


# Answers that are computed from two numbers, not read: the numbers must be
# in the tools' output and give the answer.
SCORED = r"calls_scored[:=] ?(\d+)"
CHECKED = r"calls_checked[=:] ?(\d+)"
AVERAGE = r"average_accuracy_pct[:=]? ?([\d.]+)"
TRACKED = r"calls_tracked[:=]? ?(\d+)"


def _share(part: float, whole: float, places: int) -> str:
    return f"{100 * part / whole:.{places}f}" if whole else ""


CHECKS: dict[str, Any] = {
    "f09": lambda text: _share(_num(text, CHECKED), _num(text, SCORED), 2) == "0.09",
    "f10": lambda text: "%.1f" % (81.4 - _num(text, AVERAGE)) == "32.9",
    "f17": lambda text: "70.8" in text and "63.3" in text,
    "f19": lambda text: _share(1698, _num(text, TRACKED), 2) == "0.29",
    "f20": lambda text: _share(12, 51, 1) == "23.5" and "51" in text and "12" in text,
}


def _num(text: str, pattern: str) -> float:
    m = re.search(pattern, text.replace('"', "").replace(" ", " "))
    return float(m.group(1)) if m else 0.0


# ── model mode ───────────────────────────────────────────────────────────────


def _cached(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A copy of the conversation with a cache mark on its last block, so each
    turn reads the turns before it from the prompt cache."""
    out = [dict(m) for m in messages]
    last = out[-1]
    content = last["content"]
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    content = [dict(x) if isinstance(x, dict) else x for x in content]
    if content and isinstance(content[-1], dict):
        content[-1]["cache_control"] = {"type": "ephemeral"}
    last["content"] = content
    return out


async def run_one(
    anthropic: Any, model: str, task: dict[str, Any], view: str, instructions: bool,
    variant: str = "full", moved: dict[str, list[str]] | None = None, repeat: int = 1,
    gold: str | None = None,
) -> dict[str, Any]:
    started = time.monotonic()
    calls: list[dict[str, Any]] = []
    tokens_in = tokens_out = cache_read = cache_write = 0
    ended = "max_turns"
    final_text = None
    system = EVALUATION_PROMPT
    if instructions:
        system = server_mod.INSTRUCTIONS + "\n\n" + EVALUATION_PROMPT
    # System and tools are the same for every question of a run: cached.
    system_blocks = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    async with Client(make_server(task["kind"])) as c:
        tools = anthropic_tools((await c.list_tools()).tools, moved if variant == "moved" else None)
        tools[-1]["cache_control"] = {"type": "ephemeral"}
        messages: list[dict[str, Any]] = [{"role": "user", "content": task["question"]}]
        for _ in range(MAX_TURNS):
            resp = await asyncio.to_thread(
                anthropic.messages.create,
                model=model, max_tokens=MAX_TOKENS, system=system_blocks,
                messages=_cached(messages), tools=tools,
            )
            u = resp.usage
            tokens_in += u.input_tokens
            tokens_out += u.output_tokens
            cache_read += getattr(u, "cache_read_input_tokens", 0) or 0
            cache_write += getattr(u, "cache_creation_input_tokens", 0) or 0
            # Every block goes back as it came (thinking blocks included).
            messages.append({"role": "assistant", "content": resp.content})
            if resp.stop_reason != "tool_use":
                ended = resp.stop_reason or "unknown"
                final_text = "\n".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
                break
            results = []
            for b in resp.content:
                if getattr(b, "type", "") != "tool_use":
                    continue
                t0 = time.monotonic()
                try:
                    r = await c.call_tool(b.name, b.input)
                    text, err = tool_view(r, view, variant)
                except Exception as e:
                    text, err = f"Error: {e}", True
                calls.append({"tool": b.name, "arguments": b.input, "error": err,
                              "bytes": len(text.encode()), "seconds": round(time.monotonic() - t0, 3)})
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": text,
                                **({"is_error": True} if err else {})})
            messages.append({"role": "user", "content": results})
    given = extract_response(final_text)
    gold = task["answer"] if gold is None else gold
    right = absent_right(task, given, final_text) if task["group"] == "absent" else is_right(given, gold)
    return {
        "id": task["id"], "kind": task["kind"], "group": task["group"], "model": model, "view": view,
        "variant": variant, "repeat": repeat,
        "expected": gold, "given": given, "right": right, "final_text": final_text,
        "ended": ended, "tool_calls": calls, "tool_errors": sum(1 for x in calls if x["error"]),
        "input_tokens": tokens_in, "output_tokens": tokens_out,
        "cache_read_tokens": cache_read, "cache_write_tokens": cache_write,
        "seconds": round(time.monotonic() - started, 2),
    }


def summarize(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    keys = sorted({(r["model"], r.get("variant", "full"), r["group"]) for r in rows})
    for model, variant, group in keys:
        rs = [r for r in rows if (r["model"], r.get("variant", "full"), r["group"]) == (model, variant, group)]
        right = sum(r["right"] for r in rs)
        tokens = sum(r["input_tokens"] + r["output_tokens"] for r in rs)
        out.append({
            "model": model, "variant": variant, "group": group, "runs": len(rs), "right": right,
            "right_pct": round(100 * right / len(rs), 1),
            "tokens_per_right_answer": round(tokens / right) if right else None,
            "input_tokens": sum(r["input_tokens"] for r in rs),
            "output_tokens": sum(r["output_tokens"] for r in rs),
            "cache_read_tokens": sum(r.get("cache_read_tokens", 0) for r in rs),
            "tool_calls": sum(len(r["tool_calls"]) for r in rs),
            "tool_errors": sum(r["tool_errors"] for r in rs),
            "median_seconds": sorted(r["seconds"] for r in rs)[len(rs) // 2],
        })
    return out


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--solve", action="store_true", help="run the recorded paths, no model, no cost")
    ap.add_argument("--models", nargs="+", default=["claude-haiku-5-5"])
    ap.add_argument("--view", choices=["text", "structured"], default="text")
    ap.add_argument("--variants", nargs="+", choices=VARIANTS, default=["full"])
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--kinds", nargs="+", choices=GROUPS,
                    default=["spread", "user", "absent", "live"],
                    help="question groups (or kinds) to run; 'fixture' = the first 20")
    ap.add_argument("--snapshot", default="", help="file that freezes the live API for this run (never commit it)")
    ap.add_argument("--no-instructions", action="store_true",
                    help="leave the server instructions out of the system prompt")
    ap.add_argument("--label", default="", help="which checkout this is (main, 157, part-c)")
    ap.add_argument("--max-usd", type=float, default=10.0,
                    help="stop before the next question once the run's estimated spend passes this")
    ap.add_argument("--out", default="", help="JSON results; per-run rows also go to <out>.jsonl as they finish")
    args = ap.parse_args()
    tasks = load_tasks(kinds=set(args.kinds))
    use_snapshot(args.snapshot or None)

    if args.solve:
        rows = await solve(tasks, args.view)
        bad = [r for r in rows if not r["ok"]]
        for r in rows:
            print(f"{'ok ' if r['ok'] else 'BAD'} {r['id']} ({r['group']}) answer {r['answer']!r} "
                  f"{r['bytes']:,} B" + (f" errors: {r['errors']}" if r["errors"] else ""))
        if args.out:
            pathlib.Path(args.out).write_text(json.dumps({"label": args.label, "solve": rows}, indent=1))
        print(f"{len(rows) - len(bad)} of {len(rows)} questions solvable on this checkout ({args.view} view).")
        return 1 if bad else 0

    # The gold answers come from this run's own frozen data, before any model.
    gold = {r["id"]: r["answer"] for r in await solve(tasks, args.view)}
    unsolved = [i for i, g in gold.items() if g is None]
    if unsolved:
        print(f"Questions with no answer on this run's data, left out: {unsolved}")
    tasks = [t for t in tasks if gold.get(t["id"]) is not None]
    moved = await moved_sentences() if "moved" in args.variants else None

    import anthropic as anthropic_sdk  # only a model run needs the SDK

    client = anthropic_sdk.Anthropic()
    rows = []
    log = open(args.out + ".jsonl", "a") if args.out else None
    spent = 0.0
    stopped = False
    for model in args.models:
        for variant in args.variants:
            # The server writes the tight sentences itself when switched on.
            import os

            os.environ["EIDOLUM_STANDING_TEXT"] = "tight" if variant == "tight" else "full"
            for rep in range(1, args.repeats + 1):
                for t in tasks:
                    if spent > args.max_usd:
                        stopped = True
                        break
                    r = await run_one(client, model, t, args.view, not args.no_instructions,
                                      variant=variant, moved=moved, repeat=rep, gold=gold[t["id"]])
                    rows.append(r)
                    spent += cost(r)
                    if log:
                        log.write(json.dumps(r) + "\n")
                        log.flush()
                    print(f"{model} {variant} r{rep} {t['id']}: {'right' if r['right'] else 'WRONG'} "
                          f"(gave {r['given']!r}, expected {r['expected']!r}; {len(r['tool_calls'])} calls, "
                          f"{r['input_tokens'] + r['output_tokens']:,} tokens, {r['cache_read_tokens']:,} cached)")
    if stopped:
        print(f"Stopped at the spend limit: about ${spent:.2f} (--max-usd {args.max_usd}).")
    print(f"Estimated spend: ${spent:.2f}")
    summary = summarize(rows)
    for s_ in summary:
        print(json.dumps(s_))
    if args.out:
        pathlib.Path(args.out).write_text(json.dumps({
            "label": args.label, "view": args.view, "variants": args.variants, "repeats": args.repeats,
            "models": args.models, "snapshot_day": _SNAPSHOT.data["today"] if _SNAPSHOT else None,
            "estimated_usd": round(spent, 2), "stopped_at_limit": stopped,
            "summary": summary, "rows": rows,
        }, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
