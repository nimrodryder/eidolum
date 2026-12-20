"""Fetch real plug-in answers for the skill's test cases (read-only).

    cd mcp && pip install -e . && python ../skills/check-before-you-trust/evals/fetch_live_outputs.py

Runs the Eidolum plug-in in-process against api.eidolum.com, with usage pings
and gap notes off, and prints one JSON line per tool call ("OUTPUT {...}").
The skill's test runs answer from these lines instead of a live connector.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys

MCP = pathlib.Path(__file__).resolve().parents[3] / "mcp"
sys.path.insert(0, str(MCP / "src"))

from mcp import Client  # noqa: E402

from eidolum_mcp import __version__  # noqa: E402
from eidolum_mcp.server import build_server  # noqa: E402

CALLS: list[tuple[str, dict]] = [
    ("eidolum_check_call", {"forecaster": "Meet Kevin", "ticker": "PLTR", "direction": "up"}),
    ("eidolum_get_forecaster", {"forecaster": "Meet Kevin"}),
    ("eidolum_check_call", {"forecaster": "Goldman Sachs", "ticker": "NVDA", "direction": "up"}),
    ("eidolum_get_forecaster", {"forecaster": "Goldman Sachs"}),
    ("eidolum_check_call", {"forecaster": "Jim Cramer", "ticker": "AMD", "direction": "up"}),
    ("eidolum_get_forecaster", {"forecaster": "Jim Cramer"}),
    ("eidolum_video_check", {"url": "https://www.youtube.com/watch?v=EwycJdVYS8c"}),
    ("eidolum_check_call", {"forecaster": "moonboyStocks", "ticker": "AAPL", "direction": "down"}),
    ("eidolum_search_forecasters", {"query": "moonboyStocks"}),
    ("eidolum_check_call", {"forecaster": "Dan Ives", "ticker": "TSLA", "direction": "up"}),
    ("eidolum_check_call", {"forecaster": "Cathie Wood", "ticker": "TSLA", "direction": "up"}),
    ("eidolum_ticker_calls", {"ticker": "PLTR"}),
    ("eidolum_ticker_calls", {"ticker": "NVDA"}),
    ("eidolum_ticker_calls", {"ticker": "TSLA"}),
    ("eidolum_verify_call", {"call_id": 781045}),
    ("eidolum_verify_call", {"call_url": "https://www.eidolum.com/prediction/781045"}),
]


async def main() -> None:
    print(f"plug-in {__version__}")
    async with Client(build_server(report_usage=False)) as c:
        for tool, args in CALLS:
            try:
                r = await c.call_tool(tool, args)
                if r.is_error or not isinstance(r.structured_content, dict):
                    out = {"error": r.content[0].text if r.content else "no message"}
                else:
                    out = r.structured_content
            except Exception as e:  # keep going; an error is also an answer
                out = {"error": f"{type(e).__name__}: {e}"}
            print("OUTPUT " + json.dumps({"tool": tool, "args": args, "result": out}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
