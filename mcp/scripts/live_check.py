"""Ask every tool a real question and check the answers against fixed rules.

    python scripts/live_check.py            # against api.eidolum.com (read-only)
    python scripts/live_check.py --offline  # against the test fixtures

Run weekly by .github/workflows/mcp-live-check.yml. It sends about 36 GET
requests, no usage pings, and uses no AI model. Prints a Markdown report and
exits 1 if any rule is broken (rules: quality/invariants.py).
"""

from __future__ import annotations

import asyncio
import datetime
import pathlib
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from mcp import Client  # noqa: E402

from eidolum_mcp import __version__  # noqa: E402
from eidolum_mcp.server import build_server  # noqa: E402
from quality.invariants import problems  # noqa: E402


async def run(client_factory: Any = None, ticker: str = "AAPL") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Returns (one row per tool, data_freshness from the overview)."""
    kwargs: dict[str, Any] = {"report_usage": False}
    if client_factory is not None:
        kwargs["client_factory"] = client_factory
    rows: list[dict[str, Any]] = []
    freshness: list[dict[str, Any]] = []

    async with Client(build_server(**kwargs)) as c:

        async def ask(tool: str, args: dict[str, Any]) -> dict[str, Any] | None:
            row: dict[str, Any] = {"tool": tool, "asked": args, "problems": []}
            rows.append(row)
            try:
                r = await c.call_tool(tool, args)
            except Exception as e:  # a crash is a finding, not a reason to stop
                row["problems"].append(f"Crashed: {type(e).__name__}")
                return None
            if r.is_error or not isinstance(r.structured_content, dict):
                text = r.content[0].text if r.content else "no message"
                row["problems"].append(f"Returned an error: {text[:160]}")
                return None
            row["problems"] = problems(r.structured_content, whole=True)
            return r.structured_content

        overview = await ask("eidolum_overview", {})
        freshness = (overview or {}).get("data_freshness") or []
        board = await ask("eidolum_leaderboard", {"limit": 5})
        top = ((board or {}).get("rows") or [{}])[0]
        await ask("eidolum_leaderboard", {"limit": 5, "sort": "accuracy", "source": "youtube"})
        await ask("eidolum_leaderboard", {"limit": 5, "year": datetime.date.today().year - 1})
        if top.get("id") is not None:
            await ask("eidolum_get_forecaster", {"forecaster": str(top["id"])})
            await ask("eidolum_check_call", {"forecaster": str(top["id"]), "ticker": ticker, "direction": "up"})
        second = ((board or {}).get("rows") or [{}, {}])[1:2] or [{}]
        if top.get("id") is not None and second[0].get("id") is not None:
            pair = [str(top["id"]), str(second[0]["id"])]
            await ask("eidolum_compare", {"first": pair[0], "second": pair[1]})
            await ask("eidolum_compare", {"first": pair[0], "second": pair[1], "sector": "Technology"})
            await ask("eidolum_watchlist", {"forecasters": pair})
        if top.get("name"):
            await ask("eidolum_search_forecasters", {"query": str(top["name"])[:40]})
        await ask("eidolum_ticker_calls", {"ticker": ticker})
        await ask("eidolum_portfolio_check", {"tickers": [ticker, "SPY", "LUMI.TA"]})
        await ask("eidolum_recently_scored", {})
        await ask("eidolum_decided_soon", {"days": 30})
        await ask("eidolum_source_showdown", {})
        # A video Eidolum does not track: proves the lookup answers, not a match.
        await ask("eidolum_video_check", {"url": "https://youtu.be/dQw4w9WgXcQ"})
        await ask("eidolum_top_calls_now", {})
    return rows, freshness


def report(rows: list[dict[str, Any]], freshness: list[dict[str, Any]], where: str) -> str:
    bad = sum(1 for r in rows if r["problems"])
    lines = [
        f"## Eidolum plug-in live check ({where})",
        "",
        f"Version {__version__}. {len(rows) - bad} of {len(rows)} tool answers passed every rule.",
        "",
    ]
    for r in rows:
        args = ", ".join(f"{k}={v}" for k, v in r["asked"].items()) or "no arguments"
        lines.append(f"- {'✅' if not r['problems'] else '❌'} `{r['tool']}` ({args})")
        lines.extend(f"    - {p}" for p in r["problems"][:10])
    if freshness:
        lines += ["", "**Data updated through**", ""]
        for f in freshness:
            lines.append(
                f"- {f.get('source')}: {f.get('updated_through', 'unknown')}"
                f" ({f.get('new_calls_last_7_days', 0)} new calls in the last 7 days)"
            )
    return "\n".join(lines) + "\n"


def main() -> int:
    offline = "--offline" in sys.argv
    factory = None
    if offline:
        from tests.test_tools import FakeAPI, fx

        crowd = dict(fx("consensus"), ticker="WAL")
        factory = FakeAPI({"/api/asset/WAL/consensus": (200, crowd)}).client
    rows, freshness = asyncio.run(run(factory, ticker="WAL" if offline else "AAPL"))
    print(report(rows, freshness, "test fixtures" if offline else "api.eidolum.com"))
    return 1 if not rows or any(r["problems"] for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
