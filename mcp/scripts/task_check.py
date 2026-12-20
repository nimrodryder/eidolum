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

from mcp import Client  # noqa: E402

from eidolum_mcp import server as server_mod  # noqa: E402
from eidolum_mcp.server import build_server  # noqa: E402

TASKS = ROOT / "eval" / "tasks.xml"
MAX_TURNS = 12
MAX_TOKENS = 4096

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
- Your response should go last"""


# ── questions ────────────────────────────────────────────────────────────────


def load_tasks(path: pathlib.Path = TASKS, kinds: set[str] | None = None) -> list[dict[str, Any]]:
    root = ET.parse(path).getroot()
    tasks = []
    for qa in root.findall("qa_pair"):
        kind = qa.get("kind", "fixture")
        if kinds and kind not in kinds:
            continue
        steps = []
        for line in (qa.findtext("path") or "").strip().splitlines():
            tool, _, args = line.strip().partition(" ")
            steps.append((tool, json.loads(args or "{}")))
        tasks.append({
            "id": qa.get("id"),
            "kind": kind,
            "question": (qa.findtext("question") or "").strip(),
            "answer": (qa.findtext("answer") or "").strip(),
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


def extract_response(text: str | None) -> str | None:
    found = re.findall(r"<response>(.*?)</response>", text or "", re.DOTALL)
    return found[-1].strip() if found else None


# ── the plug-in, in process ─────────────────────────────────────────────────


def make_server(kind: str) -> Any:
    """The plug-in on the test fixtures or on the live API. No usage pings."""
    if kind == "fixture":
        from tests.test_tools import TODAY, FakeAPI, fx  # the same fixtures on every branch

        api = FakeAPI()
        api.routes.setdefault("/api/forecaster/1106/on-ticker/WAL", (200, fx("on_ticker")))
        # The fixtures carry a fixed date (2026-12-09); answers are read on it.
        return build_server(client_factory=api.client, report_usage=False, today=lambda: TODAY)
    return build_server(report_usage=False)


def tool_view(result: Any, view: str) -> tuple[str, bool]:
    """What the model is shown of one tool result, and whether it is an error."""
    is_error = bool(getattr(result, "is_error", False))
    if view == "structured" and getattr(result, "structured_content", None) is not None and not is_error:
        return json.dumps(result.structured_content, ensure_ascii=False), False
    parts = [getattr(c, "text", "") for c in (getattr(result, "content", None) or [])]
    return "\n".join(p for p in parts if p), is_error


def anthropic_tools(tools: list[Any]) -> list[dict[str, Any]]:
    return [
        {"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
        for t in tools
    ]


# ── solve mode: no model ─────────────────────────────────────────────────────


async def solve(tasks: list[dict[str, Any]], view: str) -> list[dict[str, Any]]:
    """Run each question's recorded path; the answer must be in the output."""
    rows = []
    for t in tasks:
        texts, errors = [], []
        async with Client(make_server(t["kind"])) as c:
            for tool, args in t["path"]:
                try:
                    r = await c.call_tool(tool, args)
                except Exception as e:  # a path that fails is a broken question
                    errors.append(f"{tool}: {e}")
                    continue
                text, err = tool_view(r, view)
                if err:
                    errors.append(f"{tool}: {text[:200]}")
                texts.append(text)
        joined = "\n".join(texts)
        found = _answer_in(t["answer"], joined)
        rows.append({"id": t["id"], "kind": t["kind"], "answer": t["answer"], "found": found,
                     "errors": errors, "bytes": len(joined.encode())})
    return rows


def _answer_in(answer: str, text: str) -> bool:
    """The recorded answer, or the numbers it is computed from, is readable in
    the tools' output. A computed answer (a share, a difference) is checked by
    its id's own rule in CHECKS."""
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


async def run_one(anthropic: Any, model: str, task: dict[str, Any], view: str, instructions: bool) -> dict[str, Any]:
    started = time.monotonic()
    calls: list[dict[str, Any]] = []
    tokens_in = tokens_out = 0
    ended = "max_turns"
    final_text = None
    system = EVALUATION_PROMPT
    if instructions:
        system = server_mod.INSTRUCTIONS + "\n\n" + EVALUATION_PROMPT
    async with Client(make_server(task["kind"])) as c:
        tools = anthropic_tools((await c.list_tools()).tools)
        messages: list[dict[str, Any]] = [{"role": "user", "content": task["question"]}]
        for _ in range(MAX_TURNS):
            resp = await asyncio.to_thread(
                anthropic.messages.create,
                model=model, max_tokens=MAX_TOKENS, system=system, messages=messages, tools=tools,
            )
            tokens_in += resp.usage.input_tokens
            tokens_out += resp.usage.output_tokens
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
                    text, err = tool_view(r, view)
                except Exception as e:
                    text, err = f"Error: {e}", True
                calls.append({"tool": b.name, "arguments": b.input, "error": err,
                              "bytes": len(text.encode()), "seconds": round(time.monotonic() - t0, 3)})
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": text,
                                **({"is_error": True} if err else {})})
            messages.append({"role": "user", "content": results})
    given = extract_response(final_text)
    return {
        "id": task["id"], "kind": task["kind"], "model": model, "view": view,
        "expected": task["answer"], "given": given, "right": is_right(given, task["answer"]),
        "ended": ended, "tool_calls": calls, "tool_errors": sum(1 for x in calls if x["error"]),
        "input_tokens": tokens_in, "output_tokens": tokens_out,
        "seconds": round(time.monotonic() - started, 2),
    }


def summarize(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for model in sorted({r["model"] for r in rows}):
        for kind in ("fixture", "live"):
            rs = [r for r in rows if r["model"] == model and r["kind"] == kind]
            if not rs:
                continue
            right = sum(r["right"] for r in rs)
            tokens = sum(r["input_tokens"] + r["output_tokens"] for r in rs)
            out.append({
                "model": model, "kind": kind, "questions": len(rs), "right": right,
                "right_pct": round(100 * right / len(rs), 1),
                "tokens_per_right_answer": round(tokens / right) if right else None,
                "input_tokens": sum(r["input_tokens"] for r in rs),
                "output_tokens": sum(r["output_tokens"] for r in rs),
                "tool_calls": sum(len(r["tool_calls"]) for r in rs),
                "tool_errors": sum(r["tool_errors"] for r in rs),
                "median_seconds": sorted(r["seconds"] for r in rs)[len(rs) // 2],
            })
    return out


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--solve", action="store_true", help="run the recorded paths, no model, no cost")
    ap.add_argument("--models", nargs="+", default=["claude-haiku-5-5", "claude-sonnet-5-5"])
    ap.add_argument("--view", choices=["text", "structured"], default="text")
    ap.add_argument("--kinds", nargs="+", choices=["fixture", "live"], default=["fixture", "live"])
    ap.add_argument("--no-instructions", action="store_true",
                    help="leave the server instructions out of the system prompt")
    ap.add_argument("--label", default="", help="which checkout this is (main, 157, part-c)")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    tasks = load_tasks(kinds=set(args.kinds))

    if args.solve:
        rows = await solve(tasks, args.view)
        bad = []
        for r in rows:
            check = CHECKS.get(r["id"])
            ok = r["found"]
            if check is not None:
                # Recompute from the tools' own output.
                texts = []
                t = next(x for x in tasks if x["id"] == r["id"])
                async with Client(make_server(t["kind"])) as c:
                    for tool, a in t["path"]:
                        texts.append(tool_view(await c.call_tool(tool, a), args.view)[0])
                ok = bool(check("\n".join(texts)))
            r["ok"] = ok and not r["errors"]
            if not r["ok"]:
                bad.append(r)
            print(f"{'ok ' if r['ok'] else 'BAD'} {r['id']} ({r['kind']}) answer {r['answer']!r} "
                  f"{r['bytes']:,} B" + (f" errors: {r['errors']}" if r["errors"] else ""))
        if args.out:
            pathlib.Path(args.out).write_text(json.dumps({"label": args.label, "solve": rows}, indent=1))
        print(f"{len(rows) - len(bad)} of {len(rows)} questions solvable on this checkout ({args.view} view).")
        return 1 if bad else 0

    import anthropic as anthropic_sdk  # only a model run needs the SDK

    client = anthropic_sdk.Anthropic()
    rows = []
    for model in args.models:
        for t in tasks:
            r = await run_one(client, model, t, args.view, not args.no_instructions)
            rows.append(r)
            print(f"{model} {t['id']}: {'right' if r['right'] else 'WRONG'} "
                  f"(gave {r['given']!r}, expected {t['answer']!r}; {len(r['tool_calls'])} calls, "
                  f"{r['input_tokens'] + r['output_tokens']:,} tokens)")
    summary = summarize(rows)
    for s in summary:
        print(json.dumps(s))
    if args.out:
        pathlib.Path(args.out).write_text(
            json.dumps({"label": args.label, "view": args.view, "summary": summary, "rows": rows}, indent=1)
        )
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
