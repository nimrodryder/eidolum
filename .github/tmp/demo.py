"""One portfolio_check and one ticker_calls on main, in-process, live API. Read-only."""
import asyncio, base64, json, pathlib, sys, time
ROOT = pathlib.Path(__file__).resolve().parents[2] / "mcp"
sys.path.insert(0, str(ROOT / "src"))
from mcp import Client
from eidolum_mcp import __version__
from eidolum_mcp.server import build_server

async def main():
    async with Client(build_server(report_usage=False)) as c:
        for label, tool, args in [
            ("portfolio", "eidolum_portfolio_check", {"tickers": ["NVDA", "TSLA", "AAPL", "PLTR", "SOFI", "AMD", "HOOD", "VOO"]}),
            ("nvda", "eidolum_ticker_calls", {"ticker": "NVDA"}),
        ]:
            t = time.monotonic()
            r = await c.call_tool(tool, args)
            s = round(time.monotonic() - t, 2)
            text = r.content[0].text if r.content else ""
            out = {"label": label, "tool": tool, "args": args, "seconds": s, "version": __version__,
                   "is_error": r.is_error, "structured": r.structured_content,
                   "text_b64": base64.b64encode(text.encode()).decode()}
            print("DEMO " + json.dumps(out, ensure_ascii=True), flush=True)
            await asyncio.sleep(1.5)
asyncio.run(main())
