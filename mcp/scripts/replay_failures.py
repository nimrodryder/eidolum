"""Replay plug-in calls that went wrong, and report which work now.

    EIDOLUM_ADMIN_SECRET=... python scripts/replay_failures.py
    python scripts/replay_failures.py --offline   # the test fixtures, no secret

Run every night by .github/workflows/mcp-replay-failures.yml. It reads the
kept cases from Eidolum (GET /api/admin/plugin-failures: public arguments
only, see backend/services/plugin_failures.py), asks each one again through
the plug-in's own tools, and sends back each case's new outcome, judged
exactly as the usage ping judges it (usage.OUTCOMES). Eidolum then marks a
case fixed the first time it works, and regressed when a fixed case fails
again.

The log of a public repository is public, so it prints counts per tool and
outcome only, never a case's arguments. Exits 1 when a case that worked
before fails again (a regression). No AI model, no usage pings.
"""

from __future__ import annotations

import asyncio
import logging
import os
import pathlib
import sys
from collections import Counter
from typing import Any

import httpx

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from mcp import Client  # noqa: E402

from eidolum_mcp import __version__  # noqa: E402
from eidolum_mcp.client import EidolumClient, api_base  # noqa: E402
from eidolum_mcp.server import build_server  # noqa: E402

# At most this many cases a night (most-seen first), with a pause between
# them, so one run stays well inside the API's per-address limits.
MAX_CASES = 120
PAUSE_SECONDS = 0.5
CASES_PATH = "/api/admin/plugin-failures"
REPLAY_PATH = "/api/admin/plugin-failures/replay"
# Forecaster ids are kept as numbers; the tools take them as text.
_ID_ARGS = ("forecaster", "first", "second")


class _OutcomeClient(EidolumClient):
    """A normal read-only client whose usage ping is not sent: it only keeps
    the outcome the plug-in worked out for the call."""

    def __init__(self, *a: Any, **kw: Any):
        super().__init__(*a, **kw)
        self.outcomes: list[str] = []

    async def report_usage(self, tool: str, mode: str, client: str | None, **extra: Any) -> None:
        self.outcomes.append(str(extra.get("outcome")))

    async def report_gap(self, note: dict[str, Any]) -> None:  # never sent from a replay
        return None


def tool_args(args: dict[str, Any]) -> dict[str, Any]:
    out = dict(args)
    for k in _ID_ARGS:
        if isinstance(out.get(k), int):
            out[k] = str(out[k])
    if isinstance(out.get("forecasters"), list):
        out["forecasters"] = [str(i) for i in out["forecasters"]]
    return out


async def replay(cases: list[dict[str, Any]], client: _OutcomeClient, pause: float = PAUSE_SECONDS) -> list[dict[str, Any]]:
    """[{id, tool, outcome}] for each case that can be asked again. A case
    missing a required argument (it was free text and was not kept) is
    skipped with outcome None."""
    server = build_server(client_factory=lambda: client, report_usage=True, close_client=False)
    results: list[dict[str, Any]] = []
    async with Client(server) as c:
        required = {t.name: set(t.input_schema.get("required") or []) for t in (await c.list_tools()).tools}
        for case in cases:
            tool, args = case.get("tool"), case.get("args") or {}
            if tool not in required or not required[tool] <= set(args):
                results.append({"id": case.get("id"), "tool": tool, "outcome": None})
                continue
            before = len(client.outcomes)
            try:
                await c.call_tool(tool, tool_args(args))
            except Exception:
                pass
            outcome = client.outcomes[before] if len(client.outcomes) > before else "failed"
            results.append({"id": case.get("id"), "tool": tool, "outcome": outcome})
            if pause:
                await asyncio.sleep(pause)
    return results


def report(cases: list[dict[str, Any]], results: list[dict[str, Any]]) -> tuple[str, int]:
    """(Markdown summary with counts only, number of regressions)."""
    by_id = {c.get("id"): c for c in cases}
    works = ("ok", "slow")
    regressions = [r for r in results if r["outcome"] and r["outcome"] not in works
                   and by_id.get(r["id"], {}).get("fixed_at")]
    newly = [r for r in results if r["outcome"] in works and not by_id.get(r["id"], {}).get("fixed_at")]
    skipped = sum(1 for r in results if r["outcome"] is None)
    per_tool: Counter[tuple[str, str]] = Counter(
        (str(r["tool"]).replace("eidolum_", ""), r["outcome"]) for r in results if r["outcome"]
    )
    lines = [
        f"## Plug-in failure replay (version {__version__})",
        "",
        f"- Cases replayed: {len(results) - skipped} of {len(cases)} kept"
        + (f" ({skipped} could not be asked again: a required argument was free text and was not kept)" if skipped else ""),
        f"- Work now: {sum(1 for r in results if r['outcome'] in works)} "
        f"({len(newly)} for the first time)",
        f"- Still failing or empty: {sum(1 for r in results if r['outcome'] and r['outcome'] not in works)}",
        f"- Regressions (worked before, fail now): {len(regressions)}",
        "",
    ]
    if per_tool:
        lines += ["| Tool | Outcome | Cases |", "|---|---|---|"]
        lines += [f"| {t} | {o} | {n} |" for (t, o), n in sorted(per_tool.items())]
        lines.append("")
    lines.append("Arguments are not printed (this log is public); the admin view has them.")
    return "\n".join(lines), len(regressions)


async def main(argv: list[str]) -> int:
    # Library logs quote request URLs and tool error text, which hold a
    # case's arguments; this log is public. Warnings without them still show.
    for name in ("httpx", "httpcore", "mcp", "mcp.server"):
        logging.getLogger(name).setLevel(logging.WARNING)
    if "--offline" in argv:
        sys.path.insert(0, str(ROOT))
        from tests.test_tools import FakeAPI

        api = FakeAPI()
        client = _OutcomeClient(base_url="https://api.test", transport=httpx.MockTransport(api.handler), retry_pause=0)
        cases = [
            {"id": "0" * 16, "tool": "eidolum_ticker_calls", "args": {"ticker": "AAPL"}, "fixed_at": None},
            {"id": "1" * 16, "tool": "eidolum_ticker_calls", "args": {"ticker": "ZZZZQ"}, "fixed_at": None},
            {"id": "2" * 16, "tool": "eidolum_get_forecaster", "args": {"forecaster": 1106}, "fixed_at": "x"},
            {"id": "3" * 16, "tool": "eidolum_ticker_calls", "args": {}, "fixed_at": None},
        ]
        results = await replay(cases, client, pause=0)
        text, _ = report(cases, results)
        print(text)
        await client.aclose()
        return 0

    secret = os.environ.get("EIDOLUM_ADMIN_SECRET", "").strip()
    if not secret:
        print("EIDOLUM_ADMIN_SECRET is not set: nothing to replay. Add it as a repository "
              "secret to turn the nightly replay on.")
        return 0
    headers = {"X-Admin-Secret": secret, "User-Agent": f"eidolum-mcp-replay/{__version__}"}
    async with httpx.AsyncClient(base_url=api_base(), headers=headers, timeout=30) as admin:
        r = await admin.get(CASES_PATH, params={"limit": MAX_CASES})
        if r.status_code != 200:
            print(f"Could not read the kept cases (HTTP {r.status_code}).")
            return 1
        cases = [c for c in (r.json().get("cases") or []) if isinstance(c, dict)][:MAX_CASES]
        client = _OutcomeClient(cache_seconds=120)
        try:
            results = await replay(cases, client)
        finally:
            await client.aclose()
        sent = [{"id": x["id"], "outcome": x["outcome"]} for x in results if x["outcome"]]
        if sent:
            w = await admin.post(REPLAY_PATH, json={"results": sent})
            if w.status_code != 200:
                print(f"Could not save the replay (HTTP {w.status_code}).")
    text, regressions = report(cases, results)
    print(text)
    return 1 if regressions else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
