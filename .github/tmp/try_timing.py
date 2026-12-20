"""Part H: page weight and own-check speed through real HTTP on the runner (live API)."""
import json, statistics, time, httpx
A = "http://127.0.0.1:8801"
SETS = ["AAPL MSFT", "GOOGL AMZN", "META AVGO", "TSLA JPM", "LLY XOM", "V MA", "UNH HD", "COST PG",
        "JNJ ABBV", "WMT NFLX", "CRM ORCL", "AMD INTC", "BAC WFC", "KO PEP", "CVX MRK", "ADBE CSCO",
        "NVDA AAPL MSFT GOOGL AMZN", "TSLA META AVGO JPM LLY", "XOM V MA UNH HD", "COST PG JNJ ABBV WMT"]
with httpx.Client(timeout=60) as h:
    w = {p: len(h.get(A + p).content) for p in ("/", "/try.js", "/try.css", "/try-fonts.css")}
    print("WEIGHT", json.dumps(w), "total", sum(w.values()), "card", len(h.get(A + "/card").content))
    h.post(A + "/try", json={"tickers": "NVDA"})  # warm the process
    first, again = [], []
    for s in SETS:
        t = time.monotonic(); r = h.post(A + "/try", json={"tickers": s}); first.append(time.monotonic() - t)
        assert r.status_code == 200, (s, r.status_code, r.text[:200])
        hold = r.json()["result"]["structuredContent"]["holdings"]
        print("CHECK", s, f"{first[-1]:.2f}s", [x["coverage"] for x in hold])
    for s in SETS:
        t = time.monotonic(); h.post(A + "/try", json={"tickers": s}); again.append(time.monotonic() - t)
    q = lambda xs, p: sorted(xs)[max(0, int(round(p * len(xs))) - 1)]
    print("SPEED first-time sets: median %.2f s, p95 %.2f s, max %.2f s" % (statistics.median(first), q(first, .95), max(first)))
    print("SPEED same set again (cached): median %.3f s, p95 %.3f s" % (statistics.median(again), q(again, .95)))

# HR5: one in-process client serves every request. 50 different checks at
# once through real HTTP: all 200, each answer's symbols equal its request's.
import asyncio, itertools
POOL = ["AAPL", "MSFT", "GOOGL", "AMZN", "META", "AVGO", "TSLA", "JPM", "LLY", "XOM", "V", "MA",
        "UNH", "HD", "COST", "PG", "JNJ", "ABBV", "WMT", "NFLX", "CRM", "ORCL", "AMD", "BAC"]
combos = list(itertools.combinations(POOL, 3))[::37][:50]
async def one(c, s):
    t = time.monotonic()
    r = await c.post(A + "/try", json={"tickers": " ".join(s)})
    took = time.monotonic() - t
    ok = r.status_code == 200 and r.json()["symbols"] == list(s) and \
        [h["ticker"] for h in r.json()["result"]["structuredContent"]["holdings"]] == list(s)
    return ok, took, r.status_code
async def burst():
    async with httpx.AsyncClient(timeout=60, limits=httpx.Limits(max_connections=60)) as c:
        return await asyncio.gather(*(one(c, s) for s in combos))
res = asyncio.run(burst())
times = [t for _, t, _ in res]
print("CONCURRENT 50 different checks at once: %d of %d matched their request (codes %s), median %.2f s, p95 %.2f s, max %.2f s"
      % (sum(ok for ok, _, _ in res), len(res), sorted({c for _, _, c in res}), statistics.median(times), q(times, .95), max(times)))
