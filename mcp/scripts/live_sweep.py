"""Ask the plug-in a wide set of real questions, edge cases included.

    python scripts/live_sweep.py                  # against api.eidolum.com (read-only)
    python scripts/live_sweep.py --offline        # against the test fixtures
    python scripts/live_sweep.py --answers        # also print every answer, one JSON line each

The weekly live check (scripts/live_check.py) asks one question per tool. This
asks about fifty: every source, sector, direction and period of the
leaderboard, well-known and thinly covered stocks, names that match nothing,
call checks on stocks a forecaster never called, and so on. Each answer is
tested against the same fixed rules (quality/invariants.py). An answer that is
an error is listed as such; an error is a finding only for a question that
should have worked.

Run on demand from the "MCP live check" workflow (input: sweep). Read-only,
roughly 150 GET requests spread over two minutes, no usage pings, no AI model.
With --answers the printed lines (prefix "ANSWER ") can be fed to
scripts/preview_card.py --answers to see the card each answer draws.
"""

from __future__ import annotations

import asyncio
import datetime
import json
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

PAUSE_SECONDS = 1.2  # between questions, to stay far below the API's per-minute limits

# (tool, arguments, should it work?). False = an error is the right answer.
FIXED: list[tuple[str, dict[str, Any], bool]] = [
    ("eidolum_overview", {}, True),
    ("eidolum_leaderboard", {}, True),
    ("eidolum_leaderboard", {"limit": 25}, True),
    ("eidolum_leaderboard", {"sort": "accuracy"}, True),
    ("eidolum_leaderboard", {"source": "wallst"}, True),
    ("eidolum_leaderboard", {"source": "youtube"}, True),
    ("eidolum_leaderboard", {"source": "x"}, True),
    ("eidolum_leaderboard", {"source": "youtube", "sort": "accuracy"}, True),
    ("eidolum_leaderboard", {"direction": "down"}, True),
    ("eidolum_leaderboard", {"sector": "tech"}, True),
    ("eidolum_leaderboard", {"sector": "chips"}, True),
    ("eidolum_leaderboard", {"sector": "Energy", "sort": "accuracy"}, True),
    ("eidolum_leaderboard", {"sector": "Utilities", "direction": "down"}, True),
    ("eidolum_leaderboard", {"sector": "crypto"}, True),
    ("eidolum_leaderboard", {"timeframe": "short"}, True),
    ("eidolum_leaderboard", {"timeframe": "long", "sort": "accuracy"}, True),
    ("eidolum_leaderboard", {"year": "LAST"}, True),
    ("eidolum_leaderboard", {"year": "THIS", "sector": "tech"}, True),
    ("eidolum_leaderboard", {"year": "LAST", "source": "youtube"}, True),
    ("eidolum_leaderboard", {"year": "LAST", "direction": "down"}, True),
    ("eidolum_leaderboard", {"year": 2019}, True),
    ("eidolum_leaderboard", {"date_from": "MONTH_AGO"}, True),
    ("eidolum_leaderboard", {"sector": "no such sector"}, False),
    ("eidolum_ticker_calls", {"ticker": "AAPL"}, True),
    ("eidolum_ticker_calls", {"ticker": "NVDA", "limit": 3}, True),
    ("eidolum_ticker_calls", {"ticker": "TSLA", "include_open": False}, True),
    ("eidolum_ticker_calls", {"ticker": "BTC"}, True),
    ("eidolum_ticker_calls", {"ticker": "brk.b"}, True),
    ("eidolum_ticker_calls", {"ticker": "SPY"}, True),
    ("eidolum_ticker_calls", {"ticker": "LASR"}, True),
    ("eidolum_ticker_calls", {"ticker": "GME"}, True),
    ("eidolum_ticker_calls", {"ticker": "ZZZZQ"}, False),
    ("eidolum_search_forecasters", {"query": "miller"}, True),
    ("eidolum_search_forecasters", {"query": "ubs"}, True),
    ("eidolum_search_forecasters", {"query": "Goldman Sachs"}, True),
    ("eidolum_search_forecasters", {"query": "zzzzqq"}, True),
    ("eidolum_search_forecasters", {"query": "an", "limit": 25}, True),
    ("eidolum_get_forecaster", {"forecaster": "UBS"}, True),
    ("eidolum_get_forecaster", {"forecaster": "nobody by this name"}, False),
    ("eidolum_check_call", {"forecaster": "UBS", "ticker": "NVDA", "direction": "down"}, True),
    ("eidolum_check_call", {"forecaster": "UBS", "ticker": "ZZZZQ"}, False),
    ("eidolum_recently_scored", {}, True),
    ("eidolum_recently_scored", {"days": 30, "limit": 25}, True),
    ("eidolum_recently_scored", {"days": 1}, True),
    ("eidolum_recently_scored", {"source": "wallst"}, True),
    ("eidolum_recently_scored", {"source": "youtube"}, True),
    ("eidolum_recently_scored", {"source": "x", "days": 30}, True),
    ("eidolum_watchlist", {"forecasters": ["UBS", "Nobody By This Name"], "days": 30}, True),
    ("eidolum_watchlist", {"forecasters": ["Nobody By This Name"]}, False),
]


def _dated(args: dict[str, Any], today: datetime.date) -> dict[str, Any]:
    swap = {"LAST": today.year - 1, "THIS": today.year,
            "MONTH_AGO": (today - datetime.timedelta(days=30)).isoformat()}
    return {k: swap.get(v, v) if isinstance(v, str) else v for k, v in args.items()}


async def run(client_factory: Any = None, pause: float = PAUSE_SECONDS) -> list[dict[str, Any]]:
    """One row per question: tool, asked, expect_ok, error or answer, problems."""
    kwargs: dict[str, Any] = {"report_usage": False}
    if client_factory is not None:
        kwargs["client_factory"] = client_factory
    rows: list[dict[str, Any]] = []
    today = datetime.date.today()

    async with Client(build_server(**kwargs)) as c:

        async def ask(tool: str, args: dict[str, Any], expect_ok: bool = True) -> dict[str, Any] | None:
            row: dict[str, Any] = {"tool": tool, "asked": args, "expect_ok": expect_ok, "problems": []}
            rows.append(row)
            if pause:
                await asyncio.sleep(pause)
            try:
                r = await c.call_tool(tool, args)
            except Exception as e:  # a crash is a finding, not a reason to stop
                row["problems"].append(f"Crashed: {type(e).__name__}: {str(e)[:160]}")
                return None
            if r.is_error or not isinstance(r.structured_content, dict):
                row["error"] = (r.content[0].text if r.content else "no message")[:400]
                if expect_ok:
                    row["problems"].append(f"Returned an error: {row['error'][:160]}")
                return None
            row["answer"] = r.structured_content
            row["problems"] = problems(r.structured_content)
            if not expect_ok:
                row["problems"].append("Answered a question that should have been an error")
            return r.structured_content

        for tool, args, ok in FIXED:
            await ask(tool, _dated(args, today), ok)

        # Questions built from what the boards return, so the ids are real.
        def ids(board: dict[str, Any] | None, n: int) -> list[str]:
            return [str(r["id"]) for r in ((board or {}).get("rows") or [])[:n] if r.get("id") is not None]

        wall = ids(await ask("eidolum_leaderboard", {"source": "wallst", "limit": 5}), 3)
        tube = ids(await ask("eidolum_leaderboard", {"source": "youtube", "limit": 5}), 2)
        xacc = ids(await ask("eidolum_leaderboard", {"source": "x", "limit": 5}), 1)
        for fid in wall[:2] + tube[:1] + xacc[:1]:
            await ask("eidolum_get_forecaster", {"forecaster": fid})
        if wall:
            await ask("eidolum_get_forecaster", {"forecaster": wall[0], "recent_calls": 0})
            await ask("eidolum_check_call", {"forecaster": wall[0], "ticker": "AAPL", "direction": "up"})
            await ask("eidolum_check_call", {"forecaster": wall[0], "ticker": "NVDA"})
            await ask("eidolum_check_call", {"forecaster": wall[0], "ticker": "KO", "direction": "down"})
        if tube:
            await ask("eidolum_check_call", {"forecaster": tube[0], "ticker": "TSLA", "direction": "up"})
        if len(wall) >= 2:
            await ask("eidolum_compare", {"first": wall[0], "second": wall[1]})
            await ask("eidolum_compare", {"first": wall[0], "second": wall[1], "sector": "tech"})
            await ask("eidolum_compare", {"first": wall[0], "second": wall[1], "sector": "Utilities"})
            await ask("eidolum_compare", {"first": wall[0], "second": wall[0]}, False)
        if wall and tube:
            await ask("eidolum_compare", {"first": wall[0], "second": tube[0]})
        follow = wall[:3] + tube[:2] + xacc[:1]
        if follow:
            await ask("eidolum_watchlist", {"forecasters": follow})
            await ask("eidolum_watchlist", {"forecasters": follow[:1], "days": 1})
    return rows


def report(rows: list[dict[str, Any]], where: str) -> str:
    bad = [r for r in rows if r["problems"]]
    errors = sum(1 for r in rows if "error" in r)
    lines = [
        f"## Eidolum plug-in wide sweep ({where})",
        "",
        f"Version {__version__}. {len(rows) - len(bad)} of {len(rows)} answers passed every rule"
        f" ({errors} were errors, {sum(1 for r in rows if 'error' in r and not r['expect_ok'])} of them expected).",
        "",
    ]
    for r in rows:
        args = ", ".join(f"{k}={v}" for k, v in r["asked"].items()) or "no arguments"
        mark = "❌" if r["problems"] else ("⚪" if "error" in r else "✅")
        lines.append(f"- {mark} `{r['tool']}` ({args})")
        if "error" in r and not r["problems"]:
            lines.append(f"    - expected error: {r['error'][:140]}")
        lines.extend(f"    - {p}" for p in r["problems"][:10])
    return "\n".join(lines) + "\n"


def main() -> int:
    offline = "--offline" in sys.argv
    factory = None
    if offline:
        from tests.test_tools import FakeAPI

        factory = FakeAPI().client
    rows = asyncio.run(run(factory, pause=0 if offline else PAUSE_SECONDS))
    print(report(rows, "test fixtures" if offline else "api.eidolum.com"))
    if "--answers" in sys.argv:
        for r in rows:
            print("ANSWER " + json.dumps({k: r.get(k) for k in ("tool", "asked", "error", "answer")},
                                         separators=(",", ":"), ensure_ascii=True))
    # Offline the fixtures cannot answer most of these; the exit code only matters live.
    return 1 if not offline and (not rows or any(r["problems"] for r in rows)) else 0


if __name__ == "__main__":
    sys.exit(main())
