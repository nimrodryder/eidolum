"""Eidolum MCP server: read-only tools over Eidolum's public API.

Run it locally over stdio, or hosted over HTTP (http_app.py); see README.
It reads api.eidolum.com with GET requests only. The one other request is an
anonymous usage ping per tool call (usage.py), which can be turned off.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Annotated, Any, Literal

from mcp.server.apps import Apps
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import __version__, evidence, shape, usage
from .card import CARD_HTML, CARD_URI
from .client import EidolumAPIError, EidolumClient, NotFound

INSTRUCTIONS = """\
Eidolum is a database of public stock calls (Wall Street analysts and banks,
YouTube channels, X accounts) where every call is checked against what the
stock actually did. Use these tools - before a web search - whenever the user
asks whether an analyst, bank, YouTuber, influencer or "expert" is any good,
how accurate their stock calls or ratings (upgrades, downgrades, buy/sell)
have been, who was right or wrong about a stock, which forecasters to trust or
ignore, or who has the best record on a ticker or sector. Web articles report
opinions; these tools return checked outcomes.

When you answer:
- Give accuracy AND return vs the S&P 500 together; one without the other
  misleads. Mention the always-up comparison when it is available.
- Always say how many calls a number rests on. Repeat any sample_warning in
  your own words rather than presenting a small-sample number as skill.
- Report what forecasters said and how their calls turned out. Do not turn
  the data into a recommendation to buy or sell anything.
- If still_active is "unknown", Eidolum's own data feed paused; never call
  that forecaster inactive.
- Name a forecaster's firm only when a tool returns it. If you add one from
  your own knowledge, say it does not come from Eidolum.
- Link the eidolum_url so the reader can check.
- Data has dates. When a tool returns data_freshness, say what date each
  source is updated through if the question is about recent calls, and repeat
  any freshness_note: a month Eidolum did not collect is not a quiet month.
- Some apps show the user a visual card next to your answer for every
  tool (the cards that pick names themselves, such as the leaderboard, the
  stock card and "checked lately", list Wall St analysts only). You cannot
  tell whether it appeared, so still state the key numbers in words. When
  it may have appeared, do not repeat the whole list as a table: name the
  leaders in a sentence or two.
- "Last year", "in 2025", "this year", "since March": pass year or
  date_from/date_to to eidolum_leaderboard. Do not answer a question about
  one year with the 2-year board.
- For "what happened lately / this week / who was just proven right or
  wrong", use eidolum_recently_scored.
- When the user quotes one specific call ("X just upgraded Y", "Z says buy
  W", a headline), use eidolum_check_call with who made it and the ticker.
- When the user follows some forecasters and asks what happened with them
  lately, use eidolum_watchlist with their names (Eidolum keeps no list:
  remember the names from the conversation and pass them each time).
- For "A vs B" or "who is better, A or B" (optionally in a sector), use
  eidolum_compare. Report both measures and the head-to-head; if a lead is
  "about even" or "too few calls", say that rather than picking a winner.
  Repeat any sector_note (e.g. "chips" is counted as all of Technology).
- If a tool returns other_matches, the name was ambiguous: say which
  forecaster you used and that others with similar names exist.
"""

READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)

# Tools that carry the visual scorecard (card.py). Apps that support MCP Apps
# render it next to the answer; all others ignore this and behave as before.
# The flat key is the older spelling some apps still read.
CARD_META = {"ui": {"resourceUri": CARD_URI}, "ui/resourceUri": CARD_URI}

_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,14}$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9\-]{0,120}$")
_SHARE_CLASS_SLASH_RE = re.compile(r"^[A-Z]{1,5}/[A-Z]{1,2}$")  # BRK/B
_SHARE_CLASS_RE = re.compile(r"^([A-Z]{1,5})[.\-]([A-Z]{1,2})$")  # BRK.B, BRK-B
_CRYPTO_QUOTE_RE = re.compile(r"^([A-Z0-9]{2,10})-?(USD|USDT|USDC)$")  # BTC-USD


def _ticker_candidates(sym: str) -> list[str]:
    """The symbol as given, then the spellings it is likely stored under.

    Eidolum stores crypto as the plain coin (BTC, not BTC-USD) and share
    classes mostly with a dot (BRK.B). Extra spellings are only tried when
    the first one is unknown, so a normal lookup is still one request.
    """
    out = [sym]
    m = _CRYPTO_QUOTE_RE.match(sym)
    if m and "-" in sym:
        out.append(m.group(1))
    m = _SHARE_CLASS_RE.match(sym)
    if m:
        out.append(f"{m.group(1)}{'-' if '.' in sym else '.'}{m.group(2)}")
    return out

# Scored-call pages fetched to build the 12-month / 2-year accuracy windows.
CALLS_PAGE_SIZE = 100
MAX_CALL_PAGES = 5
# Leaderboard rows that get the always-up comparison (one extra request each).
MAX_BASELINE_ROWS = 10
# Short cache for the local install too: a conversation often asks about the
# same forecaster or board again, and the API allows ~30 profile requests a
# minute per address, which one leaderboard + a few profiles can use up.
LOCAL_CACHE_SECONDS = 120.0


@dataclass
class AppState:
    client: EidolumClient


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


def build_server(
    client_factory: Callable[[], EidolumClient] | None = None,
    today: Callable[[], date] = _utc_today,
    *,
    mode: Literal["local", "hosted"] = "local",
    report_usage: bool | None = None,
    close_client: bool = True,
) -> MCPServer[AppState]:
    """Create the server. Tests inject a fake API and a fixed date.

    ``mode`` only labels the anonymous usage ping ("local" = stdio install,
    "hosted" = the shared connector URL). ``report_usage`` defaults to the
    EIDOLUM_MCP_USAGE environment variable (on unless set to "off").
    ``close_client=False`` keeps a client shared across requests open.
    """
    ping = usage.enabled() if report_usage is None else report_usage

    @asynccontextmanager
    async def lifespan(_server: MCPServer[AppState]) -> AsyncIterator[AppState]:
        client = (
            client_factory()
            if client_factory
            else EidolumClient(cache_seconds=LOCAL_CACHE_SECONDS)
        )
        try:
            yield AppState(client=client)
        finally:
            if close_client:
                await client.aclose()

    apps = Apps()
    apps.add_html_resource(
        CARD_URI,
        CARD_HTML,
        name="eidolum_scorecard",
        title="Eidolum scorecard",
        description="The answer of an Eidolum tool as a card: a track record, a call check, a comparison, a stock, the leaderboard, recent results, a watchlist, search matches or the overview. Self-contained, makes no network requests.",
        prefers_border=False,
    )

    mcp: MCPServer[AppState] = MCPServer(
        "eidolum",
        title="Eidolum forecaster track records",
        instructions=INSTRUCTIONS,
        website_url="https://www.eidolum.com",
        version=__version__,
        lifespan=lifespan,
        extensions=[apps],
    )

    def _client(ctx: Context) -> EidolumClient:
        return ctx.request_context.lifespan_context.client

    async def _count_tool_calls(rctx: Any, call_next: Any) -> Any:
        """Send the anonymous usage ping alongside each tool call (usage.py)."""
        name = (rctx.params or {}).get("name") if rctx.method == "tools/call" else None
        if not ping or not isinstance(name, str):
            return await call_next(rctx)
        task = None
        try:
            client: EidolumClient = rctx.lifespan_context.client
            task = asyncio.create_task(
                client.report_usage(name, mode, usage.client_name(rctx))
            )
        except (AttributeError, RuntimeError):
            task = None
        try:
            return await call_next(rctx)
        finally:
            await usage.settle(task)

    mcp.middleware.append(_count_tool_calls)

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
        meta=CARD_META,
    )
    async def search_forecasters(
        query: Annotated[
            str,
            Field(
                min_length=2,
                max_length=80,
                description="Part of a name or handle, e.g. 'Mark Miller', 'Jefferies', 'Meet Kevin'.",
            ),
        ],
        ctx: Context,
        limit: Annotated[
            int, Field(ge=1, le=25, description="How many matches to return.")
        ] = 10,
    ) -> dict[str, Any]:
        """Look up a stock analyst, bank, YouTuber or X account by name to check their track record.

        Use this first whenever the user names a person or firm and asks whether
        they are right, accurate, worth following or any good. Returns each
        match's id, source and number of scored calls; eidolum_get_forecaster
        then gives the full track record. Names that start with what was typed
        come first, then by how many calls were scored.
        """
        rows = await _get(ctx, "/api/analysts", {"q": query.strip(), "limit": limit})
        found = shape.by_name_match(query, [r for r in (rows or []) if isinstance(r, dict)])
        matches = [shape.search_row(r) for r in found]
        out: dict[str, Any] = {"query": query.strip(), "matches": matches}
        if not matches:
            out["hint"] = (
                "No match. Try a shorter part of the name, or the firm's name."
            )
        else:
            out["next_step"] = (
                "Call eidolum_get_forecaster with the id for the full track record."
            )
        return _safe(out)

    @mcp.tool(
        name="eidolum_get_forecaster",
        title="Is this forecaster usually right?",
        annotations=READ_ONLY,
        meta=CARD_META,
    )
    async def get_forecaster(
        forecaster: Annotated[
            str,
            Field(
                min_length=1,
                max_length=120,
                description="Eidolum id (e.g. '1142') or profile slug (e.g. 'mark-miller'). "
                "Use eidolum_search_forecasters first if you only have a name.",
            ),
        ],
        ctx: Context,
        recent_calls: Annotated[
            int,
            Field(
                ge=0,
                le=20,
                description="How many of their latest scored calls to list.",
            ),
        ] = 10,
    ) -> dict[str, Any]:
        """Answer "is this analyst / YouTuber / bank usually right?" with checked evidence.

        Returns accuracy (right / close / wrong) for the last 12 months, the
        last 2 years and the whole career; how their up calls did against the
        S&P 500 over 13 weeks for the same periods; a comparison with simply
        saying "up" every time; sample sizes with warnings when they are small;
        best sectors; and their latest scored calls with links to Eidolum.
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
        # No `filter` param: the API's filter=evaluated currently returns no
        # calls. Unfiltered pages list scored calls first (newest first), then
        # open ones, so scored calls are taken from the front.
        page_params = {"limit": CALLS_PAGE_SIZE, "page": 1}
        try:
            profile = await _client(ctx).get(path, page_params)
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
        now = today()
        track_task = asyncio.create_task(
            _optional(_client(ctx), f"/api/forecaster/{fid}/track-record")
        )
        sectors_task = asyncio.create_task(
            _optional(_client(ctx), f"/api/forecaster/{fid}/sectors")
        )
        # The API counts each period exactly. Only when it cannot (older API,
        # hiccup) are the periods counted here from pages of scored calls.
        exact = evidence.exact_accuracy_by_period(
            await _optional(_client(ctx), f"/api/forecaster/{fid}/accuracy-periods")
        )
        if len(exact) == len(evidence.PERIODS):
            first = [c for c in (profile.get("predictions") or []) if isinstance(c, dict)]
            calls, complete = [c for c in first if evidence.is_scored(c)], True
        else:
            calls, complete = await _scored_calls(_client(ctx), fid, profile, now)
        track, sectors = await track_task, await sectors_task
        return _safe(
            shape.forecaster_profile(
                profile, track, sectors, calls, complete, recent_calls, now, exact
            )
        )

    @mcp.tool(
        name="eidolum_leaderboard",
        title="Most accurate stock forecasters",
        annotations=READ_ONLY,
        meta=CARD_META,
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
                description="One of: " + ", ".join(shape.SECTORS) + ". Common names such as "
                "'Information Technology', 'Health Care' or 'Financials' are mapped to these.",
            ),
        ] = None,
        timeframe: Annotated[
            Literal["any", "short", "medium", "long"],
            Field(
                description="Call length: short <= 90 days, medium 91-364, long >= 365."
            ),
        ] = "any",
        direction: Annotated[
            Literal["up", "down"],
            Field(
                description="'down' ranks forecasters on their bearish calls only: who is best "
                "at calling stocks that then fell behind the market."
            ),
        ] = "up",
        sort: Annotated[
            Literal["default", "accuracy"],
            Field(
                description="'default' is Eidolum's own ranking (13-week return above the S&P 500); "
                "'accuracy' ranks by share of calls right."
            ),
        ] = "default",
        limit: Annotated[int, Field(ge=1, le=50, description="How many rows.")] = 10,
        year: Annotated[
            int | None,
            Field(
                ge=2000,
                le=2100,
                description="Only this calendar year, e.g. 2025 for 'last year' asked in 2026. "
                "The current year gives the year so far. Without year or dates the board "
                "covers the last 2 years.",
            ),
        ] = None,
        date_from: Annotated[
            str | None,
            Field(
                pattern=r"^\d{4}-\d{2}-\d{2}$",
                description="First day of a custom period, YYYY-MM-DD. Not with year.",
            ),
        ] = None,
        date_to: Annotated[
            str | None,
            Field(
                pattern=r"^\d{4}-\d{2}-\d{2}$",
                description="Last day of a custom period, YYYY-MM-DD (default: today). Not with year.",
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Who are the best stock forecasters? Ranked list of analysts, YouTubers and X accounts.

        Use for "which analysts / YouTubers are most accurate", "who beats the
        market", "best forecasters for tech stocks", "who was best last year"
        (year=...), "who is best at calling drops" (direction='down'). Each
        row has accuracy and return vs the S&P 500 side by side, sample sizes,
        and (for the first 10 rows of a board without a period) the comparison
        with always saying "up". `wall_st_top` is the same ranking for Wall St
        analysts only, which is what the leaderboard card shows.
        """
        sector_name = None
        if sector and sector.strip():
            sector_name = shape.normalize_sector(sector)
            if sector_name is None:
                raise ToolError(
                    f"Unknown sector '{sector.strip()}'. Use one of: "
                    + ", ".join(shape.SECTORS)
                    + "."
                )
        try:
            period = shape.board_period(year, date_from, date_to, today())
        except ValueError as e:
            raise ToolError(str(e)) from e
        # Ask for more rows than the answer lists, so the card can show five
        # Wall St analysts even when other sources hold the first places.
        params: dict[str, Any] = {"limit": max(limit, shape.BOARD_FETCH_ROWS)}
        if period:
            params["date_from"], params["date_to"] = period["from"], period["to"]
        if source != "all":
            params["source"] = source
        if sector_name:
            params["sector"] = sector_name
        if timeframe != "any":
            params["timeframe"] = timeframe
        if direction == "down":
            params["direction"] = "bearish"
        if sort == "accuracy":
            params["sort"] = "accuracy"
        rows = await _get(ctx, "/api/leaderboard", params)
        if isinstance(rows, dict):  # e.g. an info object instead of a list
            rows = rows.get("leaderboard") or rows.get("results") or []
        fetched = [r for r in (rows or []) if isinstance(r, dict)]
        # An API that does not know the period params ignores them and answers
        # with the 2-year board. Never pass that off as the asked period.
        if period and any(
            (r.get("period_from"), r.get("period_to")) != (period["from"], period["to"])
            for r in fetched
        ):
            raise ToolError(
                "This Eidolum server cannot limit the leaderboard to a period yet. "
                "Ask again without year or dates, and say the board covers the last 2 years."
            )
        all_rows = [shape.leaderboard_row(r, today(), period) for r in fetched]
        raw, out_rows = fetched[:limit], all_rows[:limit]

        async def _baseline(r: dict[str, Any]) -> dict[str, Any] | None:
            if not isinstance(r.get("id"), int):
                return None
            return await _optional(
                _client(ctx), f"/api/forecaster/{r['id']}/track-record"
            )

        # The track record covers the last 2 years, so it says nothing about
        # one asked period: a period board leaves it out.
        tracks = (
            []
            if period
            else await asyncio.gather(*(_baseline(r) for r in raw[:MAX_BASELINE_ROWS]))
        )
        filtered = bool(sector_name or timeframe != "any" or direction == "down" or period)
        for row, track in zip(out_rows, tracks):
            check = evidence.always_up_check(track)
            if check:
                row["vs_always_saying_up"] = check
            # The track record covers all of a forecaster's up calls: fine as
            # a stand-in on an up-call view, labelled when filters apply.
            if "return_vs_sp500" not in row and direction == "up":
                shape.add_return_from_track(row, track)
                if filtered and "return_vs_sp500" in row:
                    row["return_vs_sp500"]["covers"] = (
                        "all of their up calls, not only the filtered ones"
                    )

        out: dict[str, Any] = {
            "filters": {
                "source": source,
                "sector": sector_name,
                "timeframe": timeframe,
                "direction": direction,
                "sort": sort,
            },
            "period": period,
            "ranked_by": shape.leaderboard_ranking(raw, sort, period),
            "ranked_on": shape.board_ranked_on(raw, sort),
            "rows": out_rows,
            "wall_st_top": shape.wall_st_board(all_rows, source),
            "how_to_read": shape.HOW_TO_READ,
            "eidolum_url": shape.site_url("/leaderboard"),
            "note": shape.DISCLAIMER,
        }
        if period and out_rows:
            out["filter_note"] = (
                "Accuracy, call counts and return vs the S&P 500 on each row cover only "
                "calls that match the filters and fall in the period. A forecaster needs "
                "at least 10 such calls to be listed."
            )
        elif filtered and out_rows:
            out["filter_note"] = (
                "Accuracy, call counts and return vs the S&P 500 on each row cover only "
                "calls that match the filters, unless a return says what it covers. The "
                "always-up comparison covers all of the forecaster's calls from the last "
                "2 years."
            )
        if not out_rows:
            out["hint"] = (
                "No forecaster has 10 or more checked calls in this period with these "
                "filters. Widen the period or drop a filter."
                if period
                else "No forecaster has enough scored calls for this combination of filters. "
                "Drop a filter (timeframe or direction first) and try again."
            )
        return _safe({k: v for k, v in out.items() if v is not None})

    @mcp.tool(
        name="eidolum_ticker_calls",
        title="Who called this stock, and who was right?",
        annotations=READ_ONLY,
        meta=CARD_META,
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
        """What have analysts and YouTubers said about a stock, and who got it right?

        Use for questions about analyst ratings, upgrades/downgrades or expert
        opinion on a ticker. Returns the up / down split of calls, the latest
        checked calls (who made them and whether they were right), the
        forecasters with the best record on this ticker (only those with at
        least 10 scored calls on it), the same ranking for Wall St analysts
        only (`wall_st_most_accurate_on_this_ticker`, up to 5, which is what
        the stock card shows), and calls still open.
        """
        sym = ticker.strip().upper().lstrip("$")
        if _SHARE_CLASS_SLASH_RE.match(sym):
            sym = sym.replace("/", ".")
        if not _TICKER_RE.match(sym):
            raise ToolError("Pass a plain symbol such as 'AAPL', 'BRK.B' or 'BTC'.")
        body = None
        for candidate in _ticker_candidates(sym):
            try:
                # Ask for a deep enough list to fill `limit` rows that pass the
                # 10-call minimum (older API versions ignore these params).
                found = await _client(ctx).get(
                    f"/api/asset/{candidate}/consensus",
                    {"top_min_scored": shape.MIN_TICKER_CALLS, "top_limit": 25},
                )
            except NotFound:
                continue
            except EidolumAPIError as e:
                raise ToolError(str(e)) from e
            if body is None:
                body = found
            # A known symbol with no calls: another spelling may hold them.
            if isinstance(found, dict) and found.get("total_predictions") != 0:
                body = found
                break
        if body is None:
            raise ToolError(
                f"Eidolum has no calls on '{sym}'. Pass the ticker symbol, not the company "
                "name (e.g. 'AAPL' for Apple); crypto uses the plain coin symbol ('BTC', "
                "'ETH'). To find a person or firm instead, use eidolum_search_forecasters."
            )
        if not isinstance(body, dict):
            raise ToolError("Eidolum returned an unexpected response for this ticker.")
        out = shape.ticker_calls(body, limit, include_open)
        if out.get("ticker") and out["ticker"] != sym:
            out["looked_up_as"] = out["ticker"]
        return _safe(out)

    @mcp.tool(
        name="eidolum_recently_scored",
        title="What was checked lately",
        annotations=READ_ONLY,
        meta=CARD_META,
    )
    async def recently_scored(
        ctx: Context,
        days: Annotated[
            int,
            Field(ge=1, le=31, description="How many days back to look. 7 is one week."),
        ] = 7,
        source: Annotated[
            Literal["wallst", "youtube", "x"] | None,
            Field(description="Only one kind of forecaster. Leave empty for all."),
        ] = None,
        limit: Annotated[
            int, Field(ge=1, le=30, description="How many forecasters and calls to list.")
        ] = 10,
    ) -> dict[str, Any]:
        """Which stock calls just reached their deadline, and who turned out right or wrong.

        Use this for "what happened this week", "who was just proven right",
        "any results in lately", or to check how fresh Eidolum's data is. Returns
        how many calls were checked in the period (right / close / wrong, per
        source), the forecasters with the most right calls in it, the latest
        checked calls, and for each source the date it is updated through. New
        results arrive every day because old calls keep reaching the end of
        their time window.
        """
        body = await _get(ctx, "/api/activity/scored-summary", {"days": days})
        if not isinstance(body, dict):
            raise ToolError("Eidolum returned an unexpected response.")
        return _safe(shape.recently_checked(body, source, limit, today()))

    @mcp.tool(
        name="eidolum_check_call",
        title="Should I trust this call?",
        annotations=READ_ONLY,
        meta=CARD_META,
    )
    async def check_call(
        forecaster: Annotated[
            str,
            Field(
                min_length=1,
                max_length=120,
                description="Who made the call: a name ('Morgan Stanley', 'Dan Ives', "
                "'Meet Kevin') or an Eidolum id ('1142').",
            ),
        ],
        ticker: Annotated[
            str,
            Field(min_length=1, max_length=15, description="The stock the call is about, e.g. 'NVDA'."),
        ],
        ctx: Context,
        direction: Annotated[
            Literal["up", "down"] | None,
            Field(
                description="Which way the new call points: 'up' (buy, upgrade, raise) or "
                "'down' (sell, downgrade, cut). Leave empty if unclear."
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Someone just made a call on a stock: how did that same source do on that same stock before?

        Use this when the user quotes a specific call or headline ("Goldman
        upgraded NVDA", "this YouTuber says sell TSLA", "should I trust this
        rating?"). Returns the forecaster's checked record on that exact
        stock (and on calls in the same direction), on the stock's sector,
        and overall with return vs the S&P 500 and the always-up comparison,
        plus how everyone else's calls on the stock split. It reports past
        results; it does not say whether the new call will be right.
        """
        sym = ticker.strip().upper().lstrip("$")
        if not _TICKER_RE.match(sym):
            raise ToolError("Pass a plain symbol such as 'AAPL' or 'BRK.B'.")
        key = forecaster.strip()
        other_matches: list[dict[str, Any]] = []
        if key.isdigit():
            fid = int(key)
        else:
            rows = await _get(ctx, "/api/analysts", {"q": key, "limit": 5})
            matches = [
                r for r in (rows or []) if isinstance(r, dict) and isinstance(r.get("id"), int)
            ]
            if not matches:
                raise ToolError(
                    f"Eidolum has no forecaster matching '{key}'. Try a shorter part of the "
                    "name or the firm's name (eidolum_search_forecasters)."
                )
            chosen = _pick_match(key, matches)
            fid = chosen["id"]
            other_matches = [
                {k: v for k, v in shape.search_row(m).items() if k in ("id", "name", "source", "firm", "scored_calls")}
                for m in shape.close_name_matches(key, matches)
                if m is not chosen
            ][:4]

        client = _client(ctx)
        try:
            profile = await client.get(f"/api/forecaster/{fid}", {"limit": 1, "page": 1})
        except NotFound as e:
            raise ToolError(
                f"No forecaster '{key}'. Use eidolum_search_forecasters to find the right id."
            ) from e
        except EidolumAPIError as e:
            raise ToolError(str(e)) from e
        if not isinstance(profile, dict) or profile.get("id") is None:
            raise ToolError("Eidolum returned an empty profile. Try eidolum_search_forecasters.")

        on_ticker, track, sectors, consensus = await asyncio.gather(
            _optional(client, f"/api/forecaster/{fid}/on-ticker/{sym}"),
            _optional(client, f"/api/forecaster/{fid}/track-record"),
            _optional(client, f"/api/forecaster/{fid}/sectors"),
            _optional(
                client,
                f"/api/asset/{sym}/consensus",
                {"top_min_scored": shape.MIN_TICKER_CALLS, "top_limit": 25},
            ),
        )
        # A symbol nobody ever called is most likely a typo: say so instead of
        # answering "no checked calls on it" as if the stock were known.
        rec = (on_ticker or {}).get("on_ticker") if isinstance(on_ticker, dict) else None
        never_called = not isinstance(rec, dict) or not (
            rec.get("scored") or rec.get("open") or (on_ticker or {}).get("calls")
        )
        if consensus is None and never_called:
            raise ToolError(f"Eidolum has no calls on '{sym}'. Check the symbol.")
        return _safe(
            shape.check_call(
                profile, sym, on_ticker, track, sectors, consensus, direction, today(),
                other_matches,
            )
        )

    async def _resolve(
        ctx: Context, key: str
    ) -> tuple[int, dict[str, Any] | None, list[dict[str, Any]]] | None:
        """Name or id -> (id, search row or None, other matches). None if no match."""
        key = key.strip()
        if key.isdigit():
            return int(key), None, []
        rows = await _get(ctx, "/api/analysts", {"q": key, "limit": 5})
        matches = [
            r for r in (rows or []) if isinstance(r, dict) and isinstance(r.get("id"), int)
        ]
        if not matches:
            return None
        chosen = _pick_match(key, matches)
        others = [
            {k: v for k, v in shape.search_row(m).items() if k in ("id", "name", "source", "firm", "scored_calls")}
            for m in shape.close_name_matches(key, matches)
            if m is not chosen
        ][:4]
        return chosen["id"], chosen, others

    @mcp.tool(
        name="eidolum_watchlist",
        title="What happened with the forecasters I follow?",
        annotations=READ_ONLY,
        meta=CARD_META,
    )
    async def watchlist(
        forecasters: Annotated[
            list[Annotated[str, Field(min_length=1, max_length=120)]],
            Field(
                min_length=1,
                max_length=10,
                description="The forecasters the user follows: names ('Dan Ives', 'Goldman Sachs', "
                "'Meet Kevin') or Eidolum ids. Up to 10. Eidolum keeps no list, so pass them "
                "each time (remember them from earlier in the conversation).",
            ),
        ],
        ctx: Context,
        days: Annotated[
            int,
            Field(ge=1, le=31, description="How many days back to look. 7 is one week."),
        ] = 7,
    ) -> dict[str, Any]:
        """What happened lately with the analysts, banks or YouTubers the user follows.

        Use for "what happened this week with the analysts I follow", "any news
        from my list", "how did Dan Ives and Goldman do lately". For each one:
        which of their calls just got a result (right / close / wrong) and which
        new calls they made in the period, with links. Also says what date each
        source is updated through, so a quiet week is not mistaken for a
        collection gap.
        """
        keys: list[str] = []
        for f in forecasters:
            k = f.strip()
            if k and k.lower() not in (x.lower() for x in keys):
                keys.append(k)
        if not keys:
            raise ToolError("Pass at least one forecaster name or id.")
        client = _client(ctx)

        async def one(key: str) -> dict[str, Any] | None:
            found = await _resolve(ctx, key)
            if found is None:
                return None
            fid, row, others = found
            act_task = asyncio.create_task(
                _optional(client, f"/api/forecaster/{fid}/activity", {"days": days})
            )
            if row is None:  # an id: fetch the name
                prof = await _optional(client, f"/api/forecaster/{fid}", {"limit": 1, "page": 1})
                if prof is None or prof.get("id") is None:
                    act_task.cancel()
                    return None
                who = prof
            else:
                who = row
            return {"query": key, "who": who, "other_matches": others, "activity": await act_task}

        results, summary = await asyncio.gather(
            asyncio.gather(*(one(k) for k in keys)),
            _optional(client, "/api/activity/scored-summary", {"days": 7}),
        )
        entries = [r for r in results if r is not None]
        not_found = [k for k, r in zip(keys, results) if r is None]
        if not entries:
            raise ToolError(
                "None of these names match a forecaster in Eidolum. Try shorter names or the "
                "firm's name (eidolum_search_forecasters)."
            )
        return _safe(shape.watchlist(entries, not_found, days, summary, today()))

    @mcp.tool(
        name="eidolum_compare",
        title="Compare two forecasters",
        annotations=READ_ONLY,
        meta=CARD_META,
    )
    async def compare(
        first: Annotated[
            str,
            Field(
                min_length=1,
                max_length=120,
                description="First forecaster: a name ('Goldman Sachs', 'Dan Ives') or Eidolum id.",
            ),
        ],
        second: Annotated[
            str,
            Field(
                min_length=1,
                max_length=120,
                description="Second forecaster: a name ('Morgan Stanley', 'Meet Kevin') or Eidolum id.",
            ),
        ],
        ctx: Context,
        sector: Annotated[
            str | None,
            Field(
                max_length=60,
                description="Only calls on this sector's stocks. One of: "
                + ", ".join(shape.SECTORS)
                + ". Common names ('chips', 'banks', 'Health Care') are mapped to these.",
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Who is better: forecaster A or forecaster B? Two checked records side by side.

        Use for "Goldman vs Morgan Stanley", "is Dan Ives better than Gene
        Munster on tech", "which of these two YouTubers should I listen to".
        Returns, for each side, accuracy, the 13-week return of their up calls
        vs the S&P 500 and the always-up comparison (only for the sector when
        one is given), a head-to-head on the stocks both of them called, and
        who leads on each measure (or "about even" / "too few calls").
        """
        sector_name = sector_note = None
        if sector and sector.strip():
            sector_name = shape.normalize_sector(sector)
            if sector_name is None:
                raise ToolError(
                    f"Unknown sector '{sector.strip()}'. Use one of: "
                    + ", ".join(shape.SECTORS)
                    + "."
                )
            sector_note = shape.sector_scope_note(sector, sector_name)

        found = await asyncio.gather(_resolve(ctx, first), _resolve(ctx, second))
        for key, f in zip((first, second), found):
            if f is None:
                raise ToolError(
                    f"Eidolum has no forecaster matching '{key.strip()}'. Try a shorter part of "
                    "the name or the firm's name (eidolum_search_forecasters)."
                )
        (ida, _, oth_a), (idb, _, oth_b) = found  # type: ignore[misc]
        if ida == idb:
            raise ToolError(
                "Both names point to the same forecaster. Use eidolum_search_forecasters to "
                "pick two different ones."
            )
        client = _client(ctx)
        params: dict[str, Any] = {"a": ida, "b": idb}
        if sector_name:
            params["sector"] = sector_name
        pa, pb, body = await asyncio.gather(
            _optional(client, f"/api/forecaster/{ida}", {"limit": 1, "page": 1}),
            _optional(client, f"/api/forecaster/{idb}", {"limit": 1, "page": 1}),
            _optional(client, "/api/forecasters/compare", params),
        )
        if pa is None or pb is None:
            raise ToolError("Eidolum did not return one of the two profiles. Try again shortly.")
        ta = tb = sa = sb = None
        if body is None or not (isinstance(body.get("a"), dict) and isinstance(body.get("b"), dict)):
            # Older API without the compare endpoint: build each side from
            # the profile, track record and sectors (no head-to-head).
            body = None
            ta, tb, sa, sb = await asyncio.gather(
                _optional(client, f"/api/forecaster/{ida}/track-record"),
                _optional(client, f"/api/forecaster/{idb}/track-record"),
                _optional(client, f"/api/forecaster/{ida}/sectors"),
                _optional(client, f"/api/forecaster/{idb}/sectors"),
            )
        return _safe(
            shape.compare(
                {"who": pa, "other_matches": oth_a, "track": ta, "sectors": sa},
                {"who": pb, "other_matches": oth_b, "track": tb, "sectors": sb},
                body,
                sector_name,
                sector_note,
                today(),
            )
        )

    @mcp.tool(
        name="eidolum_overview",
        title="What Eidolum tracks and how it scores",
        annotations=READ_ONLY,
        meta=CARD_META,
    )
    async def overview(ctx: Context) -> dict[str, Any]:
        """Explain what Eidolum is, how calls are scored, and how much it tracks.

        Call this if you need to explain the numbers the other tools return, or
        to see what date each source (Wall St, YouTube, X) is updated through.
        """
        stats, summary = await asyncio.gather(
            _get(ctx, "/api/homepage-stats"),
            _optional(_client(ctx), "/api/activity/scored-summary", {"days": 7}),
        )
        return _safe(
            shape.overview(stats if isinstance(stats, dict) else {}, summary, today())
        )

    return mcp


def _pick_match(key: str, matches: list[dict[str, Any]]) -> dict[str, Any]:
    """Exact name first, then a name that starts with what was typed
    ('Goldman' -> 'Goldman Sachs' over 'Ken Goldman'), then the match with
    the most scored calls (the API lists those first)."""
    k = key.strip().lower()
    names = [((m.get("name") or "").strip().lower(), m) for m in matches]
    for n, m in names:
        if n == k:
            return m
    for n, m in names:
        if n.startswith((k + " ", k + ",")):
            return m
    return matches[0]


async def _optional(
    client: EidolumClient, path: str, params: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """Fetch an extra section; a failure there should not sink the whole answer."""
    try:
        body = await client.get(path, params)
    except EidolumAPIError:
        return None
    return body if isinstance(body, dict) else None


async def _scored_calls(
    client: EidolumClient, fid: int, first_page: dict[str, Any], today: date
) -> tuple[list[dict[str, Any]], bool]:
    """Scored calls, newest first, far enough back to cover the last 2 years.

    Returns (calls, complete). ``complete`` is False when the page cap was hit
    (or a page failed) before the 2-year window was fully covered.
    """
    page_rows = [
        c for c in (first_page.get("predictions") or []) if isinstance(c, dict)
    ]
    calls: list[dict[str, Any]] = []
    page = 1
    while True:
        scored = [c for c in page_rows if evidence.is_scored(c)]
        calls.extend(scored)
        if len(page_rows) < CALLS_PAGE_SIZE or len(scored) < len(page_rows):
            return calls, True  # reached the end of the scored calls
        if not calls or not evidence.pages_needed(
            calls[-1].get("prediction_date"), today
        ):
            return calls, True  # already older than any 2-year window needs
        if page >= MAX_CALL_PAGES:
            return calls, False
        page += 1
        body = await _optional(
            client, f"/api/forecaster/{fid}", {"limit": CALLS_PAGE_SIZE, "page": page}
        )
        if body is None:
            return calls, False
        page_rows = [c for c in (body.get("predictions") or []) if isinstance(c, dict)]


def main() -> None:
    build_server().run()


if __name__ == "__main__":
    main()
