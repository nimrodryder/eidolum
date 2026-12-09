"""Eidolum MCP server: read-only tools over Eidolum's public API.

Run it locally over stdio (see README). It only sends GET requests to
api.eidolum.com and never writes anything anywhere.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import __version__, shape
from .client import EidolumAPIError, EidolumClient, NotFound

INSTRUCTIONS = """\
Eidolum tracks public stock calls (Wall Street analysts, YouTube, X) and scores
how each one turned out. Use these tools to answer questions like "is this
forecaster usually right?", "who has the best record?" or "who called this stock
correctly?".

When you answer:
- Report what forecasters said and how their calls turned out. Do not turn the
  data into a recommendation to buy or sell anything.
- Quote the numbers as Eidolum measured them and give the eidolum_url so the
  reader can check.
- A small number of scored calls is weak evidence; say so when it is under ~20.
"""

READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)

_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,14}$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9\-]{0,120}$")


@dataclass
class AppState:
    client: EidolumClient


@asynccontextmanager
async def _lifespan(_server: MCPServer[AppState]) -> AsyncIterator[AppState]:
    client = EidolumClient()
    try:
        yield AppState(client=client)
    finally:
        await client.aclose()


def build_server(client_factory: Any = None) -> MCPServer[AppState]:
    """Create the server. ``client_factory`` lets tests inject a fake API."""

    @asynccontextmanager
    async def lifespan(server: MCPServer[AppState]) -> AsyncIterator[AppState]:
        if client_factory is None:
            async with _lifespan(server) as state:
                yield state
        else:
            client = client_factory()
            try:
                yield AppState(client=client)
            finally:
                await client.aclose()

    mcp: MCPServer[AppState] = MCPServer(
        "eidolum",
        title="Eidolum forecaster track records",
        instructions=INSTRUCTIONS,
        website_url="https://www.eidolum.com",
        version=__version__,
        lifespan=lifespan,
    )

    def _client(ctx: Context) -> EidolumClient:
        return ctx.request_context.lifespan_context.client

    async def _get(
        ctx: Context, path: str, params: dict[str, Any] | None = None
    ) -> Any:
        try:
            return await _client(ctx).get(path, params)
        except EidolumAPIError as e:
            raise ToolError(str(e)) from e

    def _safe(out: dict[str, Any]) -> dict[str, Any]:
        shape.assert_safe(out)
        return out

    # ── tools ────────────────────────────────────────────────────────────────

    @mcp.tool(
        name="eidolum_search_forecasters",
        title="Search forecasters",
        annotations=READ_ONLY,
    )
    async def search_forecasters(
        query: Annotated[
            str,
            Field(
                min_length=2,
                max_length=80,
                description="Part of a name or handle, e.g. 'Mark Miller' or 'Jefferies'.",
            ),
        ],
        ctx: Context,
        limit: Annotated[
            int, Field(ge=1, le=25, description="How many matches to return.")
        ] = 10,
    ) -> dict[str, Any]:
        """Find forecasters (analysts, banks, YouTubers, X accounts) by name.

        Returns each match's id, source, number of scored calls and the share of
        them that were right (close calls count as not right here; the full
        accuracy with close = 1/2 comes from eidolum_get_forecaster).
        Pass the id to eidolum_get_forecaster for the full track record.
        Matches are ordered by how many calls Eidolum has scored for them.
        """
        rows = await _get(ctx, "/api/analysts", {"q": query.strip(), "limit": limit})
        matches = [shape.search_row(r) for r in (rows or []) if isinstance(r, dict)]
        out: dict[str, Any] = {"query": query.strip(), "matches": matches}
        if not matches:
            out["hint"] = "No match. Try a shorter part of the name, or a firm name."
        return _safe(out)

    @mcp.tool(
        name="eidolum_get_forecaster",
        title="Get a forecaster's track record",
        annotations=READ_ONLY,
    )
    async def get_forecaster(
        forecaster: Annotated[
            str,
            Field(
                min_length=1,
                max_length=120,
                description="Eidolum id (e.g. '1142') or profile slug (e.g. 'mark-miller'). Use eidolum_search_forecasters first if you only have a name.",
            ),
        ],
        ctx: Context,
        recent_calls: Annotated[
            int,
            Field(
                ge=0, le=20, description="How many of their latest calls to include."
            ),
        ] = 10,
    ) -> dict[str, Any]:
        """Get one forecaster's scored track record.

        Includes right / close / wrong counts, accuracy, how their up calls did
        against the S&P 500 over 13 weeks, their best sectors and their latest
        calls (ticker, direction, dates, result) with links to Eidolum.
        """
        key = forecaster.strip()
        if key.isdigit():
            path = f"/api/forecaster/{int(key)}"
        else:
            slug = key.lower().replace(" ", "-")
            if not _SLUG_RE.match(slug):
                raise ToolError(
                    "Pass a numeric id or a profile slug like 'mark-miller'."
                )
            path = f"/api/forecaster/by-slug/{slug}"
        try:
            profile = await _client(ctx).get(path)
        except NotFound as e:
            raise ToolError(
                f"No forecaster '{key}'. Use eidolum_search_forecasters to find the right id."
            ) from e
        except EidolumAPIError as e:
            raise ToolError(str(e)) from e
        if not isinstance(profile, dict) or profile.get("id") is None:
            raise ToolError(
                "Eidolum returned an empty profile. Try eidolum_search_forecasters."
            )

        fid = int(profile["id"])
        track, sectors = await asyncio.gather(
            _optional(_client(ctx), f"/api/forecaster/{fid}/track-record"),
            _optional(_client(ctx), f"/api/forecaster/{fid}/sectors"),
        )
        return _safe(shape.forecaster_profile(profile, track, sectors, recent_calls))

    @mcp.tool(
        name="eidolum_leaderboard",
        title="Forecaster leaderboard",
        annotations=READ_ONLY,
    )
    async def leaderboard(
        ctx: Context,
        source: Annotated[
            Literal["all", "wallst", "youtube", "x"],
            Field(
                description="Only forecasters from this source. 'wallst' = analyst ratings."
            ),
        ] = "all",
        sector: Annotated[
            str | None,
            Field(
                max_length=60,
                description="Sector name, e.g. 'Technology' or 'Financial Services'.",
            ),
        ] = None,
        timeframe: Annotated[
            Literal["any", "short", "medium", "long"],
            Field(
                description="Call length: short <= 90 days, medium 91-364, long >= 365."
            ),
        ] = "any",
        sort: Annotated[
            Literal["default", "accuracy"],
            Field(
                description="'default' is Eidolum's own ranking (return above the S&P 500); 'accuracy' ranks by share of calls right."
            ),
        ] = "default",
        limit: Annotated[int, Field(ge=1, le=50, description="How many rows.")] = 10,
    ) -> dict[str, Any]:
        """Get Eidolum's forecaster leaderboard, optionally filtered.

        Each row has rank, accuracy, right / close / wrong counts, average return
        above the S&P 500, whether they are still active, and a profile link.
        """
        params: dict[str, Any] = {"limit": limit}
        if source != "all":
            params["source"] = source
        if sector:
            params["sector"] = sector.strip()
        if timeframe != "any":
            params["timeframe"] = timeframe
        if sort == "accuracy":
            params["sort"] = "accuracy"
        rows = await _get(ctx, "/api/leaderboard", params)
        if isinstance(rows, dict):  # e.g. an error/info object instead of a list
            rows = rows.get("leaderboard") or rows.get("results") or []
        out_rows = [
            shape.leaderboard_row(r) for r in (rows or []) if isinstance(r, dict)
        ][:limit]
        return _safe(
            {
                "filters": {
                    "source": source,
                    "sector": sector,
                    "timeframe": timeframe,
                    "sort": sort,
                },
                "rows": out_rows,
                "how_accuracy_works": shape.ACCURACY_NOTE,
                "eidolum_url": shape.site_url("/leaderboard"),
                "note": shape.DISCLAIMER,
            }
        )

    @mcp.tool(
        name="eidolum_ticker_calls",
        title="Who called a stock, and who was right",
        annotations=READ_ONLY,
    )
    async def ticker_calls(
        ticker: Annotated[
            str,
            Field(
                min_length=1,
                max_length=15,
                description="Stock or ETF symbol, e.g. 'AAPL'.",
            ),
        ],
        ctx: Context,
        limit: Annotated[
            int, Field(ge=1, le=25, description="Max rows per list.")
        ] = 10,
        include_open: Annotated[
            bool, Field(description="Also list calls whose window has not ended yet.")
        ] = True,
    ) -> dict[str, Any]:
        """See the calls Eidolum tracked on one ticker.

        Returns how many calls were up / down, the latest calls that have been
        checked (who made them and whether they were right), the forecasters
        with the best record on this ticker, and calls still open.
        """
        sym = ticker.strip().upper().lstrip("$")
        if not _TICKER_RE.match(sym):
            raise ToolError("Pass a plain symbol such as 'AAPL' or 'BRK.B'.")
        try:
            body = await _client(ctx).get(f"/api/asset/{sym}/consensus")
        except NotFound as e:
            raise ToolError(
                f"Eidolum has no calls on '{sym}'. Check the symbol."
            ) from e
        except EidolumAPIError as e:
            raise ToolError(str(e)) from e
        if not isinstance(body, dict):
            raise ToolError("Eidolum returned an unexpected response for this ticker.")
        return _safe(shape.ticker_calls(body, limit, include_open))

    @mcp.tool(
        name="eidolum_overview",
        title="What Eidolum tracks and how it scores",
        annotations=READ_ONLY,
    )
    async def overview(ctx: Context) -> dict[str, Any]:
        """Explain what Eidolum is, how calls are scored, and how much it tracks.

        Call this first if you need to explain the numbers the other tools return.
        """
        stats = await _get(ctx, "/api/homepage-stats")
        return _safe(shape.overview(stats if isinstance(stats, dict) else {}))

    return mcp


async def _optional(client: EidolumClient, path: str) -> dict[str, Any] | None:
    """Fetch an extra section; a failure there should not sink the whole answer."""
    try:
        body = await client.get(path)
    except EidolumAPIError:
        return None
    return body if isinstance(body, dict) else None


def main() -> None:
    build_server().run()


if __name__ == "__main__":
    main()
