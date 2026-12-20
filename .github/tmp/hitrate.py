"""G0: first-answer hit rate by entry door, on main, in-process, live API. Read-only.

Inputs are public lists named in HIT_RATE_2026-12-20.md, used in their own
order (nothing hand-picked). Prints one HIT line of JSON per item.
"""
import asyncio, json, pathlib, sys, time, re, datetime as dt
import httpx

ROOT = pathlib.Path(__file__).resolve().parents[2] / "mcp"
sys.path.insert(0, str(ROOT / "src"))
from mcp import Client
from eidolum_mcp import __version__
from eidolum_mcp.server import build_server

# slickcharts.com/sp500 rows 1-30 (read 2026-12-20) + etfbeacon.com largest ETFs 1-10.
STOCKS = ["AAPL", "NVDA", "MSFT", "AMZN", "AVGO", "META", "GOOGL", "GOOG", "TSLA", "BRK.B",
          "LLY", "WMT", "MU", "AMD", "JPM", "V", "XOM", "JNJ", "MA", "CSCO",
          "ABBV", "PLTR", "COST", "PG", "KO", "PANW", "CVX", "ORCL", "GE", "MRK"]
ETFS = ["VOO", "IVV", "SPY", "VTI", "QQQ", "VEA", "VUG", "VTV", "SPYM", "IEFA"]

# vloggingpro.com best finance YouTubers 2026 (all 25), then
# videos.feedspot.com stock market YouTube channels in page order, repeats skipped, to 50.
YOUTUBE = ["Mark Tilbury", "The Ramsey Show Highlights", "Graham Stephan", "Andrei Jikh",
           "Erika Kullberg", "Minority Mindset", "Bloomberg Television", "Nischa", "Meet Kevin",
           "Your Rich BFF", "Humphrey Yang", "Marko - WhiteBoard Finance", "Nate O'Brien",
           "Yahoo Finance", "The Plain Bagel", "New Money", "Casper Capital", "Ben Felix",
           "Investing Simplified - Professor G", "Savvy Finance", "Damien Talks Money",
           "Rob Berger", "The Finance Storyteller", "Nick Invests", "Finance with Alex & Allen",
           "Pushkar Raj Thakur", "pranjal kamra", "CA Rachana Phadke Ranade", "Asset Yogi",
           "Ross Cameron - Warrior Trading", "Sunil Minglani", "Ricky Gutierrez", "Patrick Wieland",
           "Rakesh Bansal", "Trading Chanakya", "Timothy Sykes", "Stock Pro", "Stocks with Josh",
           "Akash Prasad", "Pankaj Jain", "Sasha the Options Coach", "Brian Shannon",
           "Balraj Trading Tech", "Steve Miller", "D K SINHA", "Stock Market Mentor", "Trade Risk",
           "Charting Wealth", "Denis Stelmak", "Anne-Marie Baiynd"]

# thecfoclub.com top 26 finance Twitter accounts 2026 (all), then
# wallstreetmojo.com finance Twitter profiles in page order, repeats skipped, to 30.
X_ACCOUNTS = ["Aswath Damodaran", "Claudia Sahm", "Lyn Alden", "Mohamed El-Erian", "Morgan Housel",
              "Meb Faber", "Nouriel Roubini", "Liz Ann Sonders", "Kyla Scanlon", "The Secret CFO",
              "Barry Ritholtz", "Joe Weisenthal", "Tracy Alloway", "Cullen Roche", "OnlyCFO",
              "Jim Bianco", "Michael Batnick", "Ben Carlson", "Jason Zweig", "Justin Wolfers",
              "Brian Feroldi", "Ray Dalio", "Jared Dillian", "Matt Turck", "Dave Kellogg",
              "Ian Shepherdson", "Paul Kedrosky", "Goldman Sachs", "David Schawel", "Dheeraj Vaidya"]

API = "https://api.eidolum.com"
WALLST_VERIFIED = {"massive_benzinga", "benzinga_api", "fmp_ratings", "fmp_grades", "fmp_pt",
                   "fmp_daily_grades", "alphavantage", "benzinga_rss", "marketbeat_rss", "yfinance"}


def emit(**kw):
    print("HIT " + json.dumps(kw, ensure_ascii=True), flush=True)


def first_rows(obj):
    """First list of dicts that look like forecaster rows."""
    if isinstance(obj, dict):
        for v in obj.values():
            if isinstance(v, list) and v and isinstance(v[0], dict) and "id" in v[0]:
                return v
    return []


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).split()


async def call(c, tool, args):
    t = time.monotonic()
    r = await c.call_tool(tool, args)
    s = round(time.monotonic() - t, 2)
    await asyncio.sleep(1.0)
    return r.structured_content or {}, r.is_error, s


async def main():
    emit(kind="meta", version=__version__, at=dt.datetime.utcnow().isoformat())
    async with Client(build_server(report_usage=False)) as c:
        # Door 1: my stocks (portfolio_check checks the first 15 per call)
        allt = STOCKS + ETFS
        for i in range(0, len(allt), 15):
            chunk = allt[i:i + 15]
            out, err, s = await call(c, "eidolum_portfolio_check", {"tickers": chunk})
            got = {h.get("ticker"): h for h in out.get("holdings", [])}
            for t in chunk:
                h = got.get(t) or {}
                emit(kind="stock", ticker=t, etf=t in ETFS, coverage=h.get("coverage", "missing"),
                     analysts=len(h.get("most_accurate_wall_st") or []),
                     total_calls=(h.get("call_counts") or {}).get("total"),
                     newest_open=h.get("newest_open_call_date"), seconds=s, error=err)

        # Door 2: a person
        for kind, names in (("youtube", YOUTUBE), ("x", X_ACCOUNTS)):
            for name in names:
                out, err, s = await call(c, "eidolum_search_forecasters", {"query": name, "limit": 3})
                rows = first_rows(out)
                top = rows[0] if rows else {}
                q = norm(name)
                same = bool(top) and all(w in norm(top.get("name")) for w in q)
                emit(kind="person", list=kind, query=name, matches=len(rows),
                     top=[{k: r.get(k) for k in ("id", "name", "source", "scored_calls")} for r in rows[:3]],
                     same_name=same, seconds=s, error=err)

        # Door 3: a tip. Newest open calls in the last 30 days on the 30 stocks.
        since = (dt.date.today() - dt.timedelta(days=30)).isoformat()
        wall, tube = [], []
        async with httpx.AsyncClient(base_url=API, timeout=30) as http:
            for t in STOCKS:
                try:
                    body = (await http.get(f"/api/asset/{t}/consensus")).json()
                except Exception as e:  # noqa: BLE001
                    emit(kind="consensus_error", ticker=t, error=str(e)[:100])
                    continue
                for p in body.get("pending_predictions") or []:
                    d = (p.get("prediction_date") or "")[:10]
                    if d < since:
                        continue
                    f = p.get("forecaster") or {}
                    row = {"date": d, "ticker": t, "forecaster_id": f.get("id"), "name": f.get("name"),
                           "direction": p.get("direction")}
                    if p.get("source_type") == "youtube":
                        tube.append(row)
                    elif p.get("source_type") == "article" or p.get("verified_by") in WALLST_VERIFIED:
                        wall.append(row)
                await asyncio.sleep(1.0)
        emit(kind="tip_pool", wallst=len(wall), youtube=len(tube), since=since)
        for kind, pool in (("wallst", wall), ("youtube", tube)):
            pool.sort(key=lambda r: (r["date"], r["ticker"]), reverse=True)
            seen, picked = set(), []
            for r in pool:
                key = (r["forecaster_id"], r["ticker"])
                if key in seen:
                    continue
                seen.add(key)
                picked.append(r)
                if len(picked) == 20:
                    break
            for r in picked:
                d = {"bullish": "up", "bearish": "down"}.get(r["direction"])
                args = {"forecaster": str(r["forecaster_id"]), "ticker": r["ticker"]}
                if d:
                    args["direction"] = d
                out, err, s = await call(c, "eidolum_check_call", args)
                here = out.get("on_this_stock") or {}
                overall = out.get("overall") or {}
                n_here = here.get("scored_calls") or 0
                n_all = (overall.get("accuracy") or {}).get("scored_calls") or overall.get("scored_calls") or 0
                verdict = "on_this_stock" if n_here else ("overall_only" if n_all else "nothing")
                emit(kind="tip", source=kind, **r, verdict=verdict, on_stock_scored=n_here,
                     overall_scored=n_all, record=out.get("record"), seconds=s, error=err)


asyncio.run(main())
