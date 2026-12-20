"""Count API requests per plug-in answer during the standard sweep, deep set and bank.
Read-only, in-process, against api.eidolum.com. Prints INSTR lines."""
import asyncio, json, pathlib, sys, time
ROOT = pathlib.Path(__file__).resolve().parents[2] / "mcp"
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))
import live_sweep
from eidolum_mcp.client import EidolumClient
from eidolum_mcp.server import LOCAL_CACHE_SECONDS

LOG = []
class Counting(EidolumClient):
    async def get(self, path, params=None):
        clean = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        key = (path, tuple(sorted((str(k), str(v)) for k, v in clean.items())))
        hit = self._cache.get(key)
        warm = self._cache_seconds > 0 and hit is not None and hit[0] > time.monotonic()
        t = time.monotonic()
        try:
            return await super().get(path, params)
        finally:
            LOG.append({"path": path, "warm": warm, "s": round(time.monotonic() - t, 3)})

Base = live_sweep.Client
class C(Base):
    async def call_tool(self, name, args=None, *a, **k):
        LOG.clear(); t = time.monotonic()
        try:
            return await super().call_tool(name, args, *a, **k)
        finally:
            gets = list(LOG)
            print("INSTR " + json.dumps({"tool": name, "args": args, "s": round(time.monotonic() - t, 3),
                  "gets": len(gets), "network": sum(1 for g in gets if not g["warm"]),
                  "net_s": round(sum(g["s"] for g in gets if not g["warm"]), 3),
                  "paths": [g["path"] + ("*" if g["warm"] else "") for g in gets]}), flush=True)
live_sweep.Client = C
factory = lambda: Counting(cache_seconds=LOCAL_CACHE_SECONDS)
for label, kw in [("standard", {}), ("bank", {"bank": True})] + [(f"deep{i}", {"deep": True, "part": (i, 4)}) for i in range(1, 5)]:
    print("INSTR " + json.dumps({"set": label}), flush=True)
    asyncio.run(live_sweep.run(factory, pause=live_sweep.PAUSE_SECONDS, **kw))
