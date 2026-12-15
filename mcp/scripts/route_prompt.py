"""Print a routing test: the plug-in's instructions and tools, then the question bank.

    python scripts/route_prompt.py > route.txt
    python scripts/route_prompt.py --score answers.json   # after a model answered

Give route.txt to a model that has not seen Eidolum's code and ask it to answer
with JSON only: {"<question number>": "<tool name or none>", ...}. --score
compares that JSON with the tool each question should get
(quality/question_bank.py) and prints the misses. Nothing here calls a model or
the network: which model answers, and how, is up to whoever runs it.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from mcp import Client  # noqa: E402

from eidolum_mcp.server import INSTRUCTIONS, build_server  # noqa: E402
from quality.question_bank import QUESTIONS  # noqa: E402

ASK = (
    "You are an AI assistant with the tools below connected (the user turned the "
    "Eidolum plug-in on). For each numbered user message, name the ONE tool you would "
    "call first, or \"none\" if you would answer without a tool. Answer with JSON only, "
    'e.g. {"1": "eidolum_leaderboard", "2": "none"}.'
)


async def tools_text() -> str:
    async with Client(build_server(report_usage=False)) as c:
        tools = (await c.list_tools()).tools
    out = []
    for t in tools:
        params = (t.input_schema or {}).get("properties", {})
        args = "; ".join(
            f"{k}: {(v.get('description') or '').strip()}" for k, v in params.items()
        )
        out.append(f"### {t.name}\n{(t.description or '').strip()}\nArguments: {args or 'none'}")
    return "\n\n".join(out)


def prompt() -> str:
    lines = [ASK, "", "## Server instructions", INSTRUCTIONS.strip(), "", "## Tools",
             asyncio.run(tools_text()), "", "## User messages"]
    lines += [f"{i}. {q}" for i, (q, _intent, _tool, _args) in enumerate(QUESTIONS, 1)]
    return "\n".join(lines) + "\n"


def score(path: str) -> int:
    picked = json.loads(pathlib.Path(path).read_text())
    misses = []
    by_intent: dict[str, list[int]] = {}
    for i, (q, intent, tool, _args) in enumerate(QUESTIONS, 1):
        got = picked.get(str(i))
        ok = got == tool
        by_intent.setdefault(intent, [0, 0])
        by_intent[intent][0] += ok
        by_intent[intent][1] += 1
        if not ok:
            misses.append(f"- {i}. {q!r}: picked {got}, expected {tool}")
    hits = sum(v[0] for v in by_intent.values())
    print(f"{hits} of {len(QUESTIONS)} routed as expected")
    for intent, (h, n) in by_intent.items():
        print(f"  {intent}: {h}/{n}")
    print("\n".join(misses))
    return 0


if __name__ == "__main__":
    if "--score" in sys.argv:
        sys.exit(score(sys.argv[sys.argv.index("--score") + 1]))
    sys.stdout.write(prompt())
