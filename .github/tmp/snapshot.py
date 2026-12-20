"""Before/after snapshot for the PR 158/159 merge. Read-only. Prints SNAP lines."""
import asyncio, json, pathlib, sys, urllib.request, urllib.error
MCP = pathlib.Path(__file__).resolve().parents[2] / "mcp"
sys.path.insert(0, str(MCP / "src"))
from mcp import Client
from eidolum_mcp.server import build_server

def say(k, v): print("SNAP " + json.dumps({k: v}, ensure_ascii=False, default=str), flush=True)

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "snapshot/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:500]
    except Exception as e:
        return None, repr(e)

async def main():
    async with Client(build_server(report_usage=False)) as c:
        for t in ["AAPL", "NVDA", "TSLA", "PLTR", "AMD"]:
            r = await c.call_tool("eidolum_ticker_calls", {"ticker": t})
            say("ticker_calls_" + t, r.structured_content if not r.is_error else {"error": r.content[0].text})
        r = await c.call_tool("eidolum_check_call", {"forecaster": "Meet Kevin", "ticker": "PLTR", "direction": "up"})
        say("check_call_kevin_pltr", r.structured_content if not r.is_error else {"error": r.content[0].text})
    A = "https://api.eidolum.com/api"
    for path in ["/record/labels?ids=781400,781045,1", "/simple/ticker/PLTR", "/simple/best-experts-now", "/record/check/781400"]:
        s, b = get(A + path)
        try: b = json.loads(b)
        except Exception: b = b[:300]
        say("api " + path, {"status": s, "body": b})
    for u in ["https://www.eidolum.com/record/check/781400", "https://www.eidolum.com/record/check/999999999", "https://www.eidolum.com/"]:
        s, b = get(u)
        say("site " + u, {"status": s, "head": b[:200]})

asyncio.run(main())
