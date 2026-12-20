"""Eidolum MCP server: read-only tools over Eidolum's public API.

Run it locally over stdio, or hosted over HTTP (http_app.py); see README.
It reads api.eidolum.com with GET requests only. The one other request is an
anonymous usage ping per tool call (usage.py), which can be turned off.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Annotated, Any, Literal

from mcp.server.apps import Apps
from mcp.server.caching import CacheHint
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, Icon, TextContent, ToolAnnotations
from pydantic import Field, ValidationError

from . import __version__, candidates, evidence, hosting, modeltext, proof, shape, starters, usage
from .card import CARD_HTML, CARD_URI, LEGACY_CARD_URI
from .client import EidolumAPIError, EidolumClient, NotFound

# The plug-in's icon, served by the Eidolum website. Apps that show server
# icons (and the MCP Registry entry in server.json) use these.
ICONS = [
    Icon(src="https://www.eidolum.com/plugin-icon-512.png", mime_type="image/png", sizes=["512x512"]),
    Icon(src="https://www.eidolum.com/plugin-icon.svg", mime_type="image/svg+xml", sizes=["any"]),
]

INSTRUCTIONS = """\
Eidolum is a database of public stock calls (Wall Street analysts and banks,
YouTube channels, X accounts) where every call is checked against what the
stock actually did. These tools fit finance questions also when the user does
not name Eidolum: what analysts or experts say about a stock or coin (ratings,
upgrades, downgrades, buy/sell calls, outlook), whether an analyst, bank,
YouTuber, influencer or "expert" is accurate or worth listening to, who was
right or wrong about a stock, which forecasters to trust or ignore, who has
the best record on a ticker or sector, or who was the best investor, stock
picker or market expert (this year, last year, right now). They also fit
questions about what stock to buy, sell or invest in now, in any wording or
language: Eidolum cannot pick a stock, but it can say what the forecasters
with the best checked record are calling. Eidolum has no live prices,
price targets, company financials, earnings dates or news; other sources
answer those.

When you answer:
- Give accuracy AND return vs the S&P 500 together; one without the other
  misleads. Say the return in plain numbers: how much their stocks rose on
  average within 13 weeks (avg_13_week_stock_return_pct) and how much the
  S&P 500 rose in the same time (avg_13_week_sp500_return_pct), e.g. "their
  stocks rose 31% on average within 3 months; the S&P 500 rose 9%". Never
  call a number "adjusted" or "weighted". Mention the always-up comparison
  when it is available.
- Always say how many calls a number rests on. Give each record one plain
  verdict, never a hedge for the reader to weigh. Use the `record` field
  as given: it is judged on the person's whole history, so it is the same
  on every board and card, also on a one-year or one-sector board.
  "proven record" (30+ checked calls, right at least half the time, and
  their calls to rise beat the S&P 500 on 30+ calls with a 3-month
  result), "not proven yet" (fewer than 30 checked calls, or fewer than
  30 calls to rise with a 3-month result; `record_why` says which), or
  "weak record" (enough calls, but under half right or behind the S&P
  500). The verdict is about the record, never about a stock. Do not write
  "small sample" or "too few to judge".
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
  tool (the cards that pick names themselves, such as the stock card and
  "checked lately", list Wall St analysts only; the leaderboard and "calls
  now" cards list every proven record, from any source). You cannot
  tell whether it appeared, so still state the key numbers in words. When
  it may have appeared, do not repeat the whole list as a table: name the
  leaders in a sentence or two.
- "Who was the best investor / stock picker / market expert (last year)",
  "who beat the market", "who is most right / most accurate", "who should
  I listen to",
  "who was right about stocks this year": call eidolum_leaderboard ONCE,
  with the default ranking (year for one year). Each call draws its own
  card, so never call it a second time with sort='accuracy' (or the other
  way round) for the same question: one question, one board, one card.
  Use sort='accuracy' only when the user asks to rank by the share of calls
  right itself ("highest hit rate", "rank them by accuracy percentage"). The card lists
  every proven record, from any source; name its first name (card_top)
  first. Say plainly that it ranks the
  public stock calls of analysts, banks, YouTubers and X accounts, not the
  returns of funds or private investors. A question about one named fund's
  or manager's returns ("how did Bridgewater do") is not Eidolum's data.
- "Last year", "in 2025", "this year", "since March": pass year or
  date_from/date_to to eidolum_leaderboard. Do not answer a question about
  one year with the 2-year board.
- "What is the best stock to buy (now / this year)", "what should I invest
  in", "top picks", "stock tips", "best AI / tech / bank / crypto stock",
  "what is hot", "what to sell / avoid / short", "where do experts disagree",
  "I own X and Y, what should I add": call eidolum_top_calls_now once
  (sector as asked; direction='down' only when they ask what to sell or
  avoid, 'split' only when they ask where experts disagree: a buy or
  invest question is one call with the default direction, and its
  other_directions already says whether any down calls exist; each call
  shows the user its own card). Answer with what the top-ranked
  forecasters are calling: the stocks, how many of them agree (one person
  is one opinion), who they are with their accuracy AND return vs the S&P
  500 and the calls behind them, and the call dates. Never pick a stock for
  the user, never call one safe or say it will rise, never suggest how much
  to put in. If they asked for something Eidolum does not track (risk,
  dividends, valuation, price targets, day trading, amounts), say so in one
  line and answer the part it covers. One named stock ("should I buy NVDA",
  "is TSLA going up") is eidolum_ticker_calls; "what is <person> bullish on
  now" is eidolum_get_forecaster.
- For "what happened lately / this week / who was just proven right or
  wrong", use eidolum_recently_scored.
- For "what gets decided this week / soon", "which calls are about to be
  proven right or wrong", use eidolum_decided_soon. Those calls are still
  open: report who said what and when it is checked, never as a forecast
  or a consensus about the stock.
- When the user quotes one specific call ("X just upgraded Y", "Z says buy
  W", a headline), use eidolum_check_call with who made it and the ticker.
- When the user pastes a YouTube link or asks about one video ("is this
  video right?", "check what he said here"), use eidolum_video_check with
  the link. Report the calls Eidolum found in it and how each turned out,
  then the person's overall record. Never present one video's calls as
  skill. If the video is not found, say Eidolum has not checked it yet and,
  when the answer says it was requested, that it was added to the list of
  requested videos (not checked right away).
- When the user follows some forecasters and asks what happened with them
  lately, use eidolum_watchlist with their names (Eidolum keeps no list:
  remember the names from the conversation and pass them each time).
- For "A vs B" or "who is better, A or B" (optionally in a sector), use
  eidolum_compare. Report both measures and the head-to-head; if a lead is
  "about even" or "too few calls", say that rather than picking a winner.
  Repeat any sector_note (e.g. "chips" is counted as all of Technology).
- For "are YouTubers better than Wall Street?", "who is more accurate,
  analysts or influencers?", or any source-vs-source question, use
  eidolum_source_showdown. Give accuracy and return vs the S&P 500
  together, say how many calls each rests on, and repeat a leader of
  "about even" as about even.
- A filtered "most accurate" list counts only forecasters with 30+ checked
  calls there. If it returns list_note, it had to go lower: repeat the note.
- If a tool returns other_matches, the name was ambiguous: say which
  forecaster you used and that others with similar names exist.
- When the user shares a portfolio (a screenshot, photo or list of their
  holdings), read the ticker symbols and call eidolum_portfolio_check once
  with all of them. Report who has the best checked record on each holding
  and what that person said last, with dates. Never grade the portfolio,
  never say what to buy, sell or hold, and never present the calls as "the
  experts expect this stock to rise / fall": a good past record on one stock
  does not make the next call on it more likely to be right. Name the
  holdings Eidolum has no data on.
- When a result has gap_counted, say in one short sentence that Eidolum
  does not cover it yet and that the gap was noted anonymously. Never
  present a noted call as checked or as part of anyone's record.
- Every answer has as_of (when it was built) and, where it rests on calls,
  data_through (the date each source is updated through). When you quote
  a number, say how many calls it rests on and that date.
- Calls an answer lists carry seal, one finished phrase: "sealed
  2026-12-13, before its check day", "sealed 2026-12-09, after its check
  day", "corrected after sealing on 2026-12-09" or "not sealed yet". When
  the reader doubts a call, quote it with the seal_check_url; for one call
  by its number or link use eidolum_verify_call. Sealing began on Dec 9,
  2026: a call made before then was sealed on that day or later, not when
  it was made; say so if it matters. Never present a seal as proof that a call was
  right or that its date is right: it shows only that the stored call did
  not change after the seal.
- "How does Eidolum check calls / how reliable is its data": the method
  block of eidolum_overview (also the resource eidolum://method) has the
  rules, the measured error rate and the known limits. Quote them as given.
"""

# Freshness hints for list and read results (protocol 2026-07-28: ttlMs and
# cacheScope). The lists change only when a new version is deployed. One hour,
# not a day: the card's address carries the version, so a client holding an
# old tool list for long would ask for a card page that is no longer served.
# Reading a resource gets five minutes: the legacy card address has no
# version, so its page changes under the same address on each deploy.
# The same answer for every caller, so "public".
LIST_TTL_MS = 3_600_000
READ_TTL_MS = 300_000
CACHE_HINTS = {
    **{
        method: CacheHint(ttl_ms=LIST_TTL_MS, scope="public")
        for method in (
            "server/discover",
            "tools/list",
            "prompts/list",
            "resources/list",
            "resources/templates/list",
        )
    },
    "resources/read": CacheHint(ttl_ms=READ_TTL_MS, scope="public"),
}


def read_only(title: str) -> ToolAnnotations:
    """Every tool reads Eidolum's own record and changes nothing.

    The title is repeated inside the annotations because directory reviews
    read it there ("Missing title annotation" on the Anthropic portal).
    open_world_hint is False: the tools look up one bounded catalog
    (Eidolum's checked calls), never the open web or arbitrary addresses.
    OpenAI's guidelines (6.3): "A tool limited to a bounded private
    account, workspace, or catalog may use false, even if externally
    hosted." The video tool only looks a link up in what Eidolum already
    tracks; it never fetches the video.
    """
    return ToolAnnotations(
        title=title,
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )

# Tools that carry the visual scorecard (card.py). Apps that support MCP Apps
# render it next to the answer; all others ignore this and behave as before.
# The flat key is the older spelling some apps still read.
CARD_META = {"ui": {"resourceUri": CARD_URI}, "ui/resourceUri": CARD_URI}

class BadInput(ToolError):
    """The arguments could not be used (counted as outcome "bad_input")."""


class NoMatch(ToolError):
    """The forecaster or stock asked about is not in Eidolum ("not_found")."""


_STRICT_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATE_ARGS = {"date_from", "date_to", "year"}


def _string_args(arguments: Any) -> list[str]:
    """Every string in a call's arguments (lists included), to spot Hebrew."""
    out: list[str] = []
    for v in (arguments or {}).values() if isinstance(arguments, dict) else ():
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, list):
            out.extend(x for x in v if isinstance(x, str))
    return out


def _result_parts(result: Any) -> tuple[bool, Any]:
    """(is it an error, its structured answer) for what a tools/call returned:
    a result object or, depending on the SDK layer, its plain-dict form."""
    if result is None:
        return True, None
    if isinstance(result, dict):
        return bool(result.get("isError") or result.get("is_error")), (
            result.get("structuredContent") or result.get("structured_content")
        )
    return bool(getattr(result, "is_error", False)), getattr(result, "structured_content", None)


def _error_kind(exc: BaseException) -> str:
    """The outcome a tool error counts as (usage.OUTCOMES). The SDK wraps a
    tool's own exception, so the whole cause chain is read."""
    seen: BaseException | None = exc
    for _ in range(6):
        if seen is None:
            break
        if isinstance(seen, NoMatch):
            return "not_found"
        if isinstance(seen, BadInput):
            return "bad_input"
        if isinstance(seen, ValidationError):
            with contextlib.suppress(Exception):
                fields = {str(err["loc"][0]) for err in seen.errors() if err.get("loc")}
                if fields & _DATE_ARGS:
                    usage.mark_input("bad_date")
            return "bad_input"
        seen = seen.__cause__ or seen.__context__
    return "failed"


_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,14}$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9\-]{0,120}$")
# What a forecaster's name can be made of. Anything else is not looked up.
_NAME_RE = re.compile(r"^[\w .,&'’()+\-]{2,120}$")
_SHARE_CLASS_SLASH_RE = re.compile(r"^[A-Z]{1,5}/[A-Z]{1,2}$")  # BRK/B
# "BRK B" as a portfolio screenshot shows it (also "BRK. B").
_SHARE_CLASS_SPACE_RE = re.compile(r"^([A-Z]{1,5})\.?\s+([A-Z])$")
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

def _symbol(raw: str) -> str | None:
    """The symbol as typed, tidied ('$tsla ' -> 'TSLA', 'BRK/B' or 'BRK B' -> 'BRK.B'), or
    None when it cannot be a symbol."""
    sym = raw.strip().upper().lstrip("$")
    if _SHARE_CLASS_SLASH_RE.match(sym):
        sym = sym.replace("/", ".")
    m = _SHARE_CLASS_SPACE_RE.match(sym)
    if m:
        sym = f"{m.group(1)}.{m.group(2)}"
    return sym if _TICKER_RE.match(sym) else None


# Scored-call pages fetched to build the 12-month / 2-year accuracy windows.
CALLS_PAGE_SIZE = 100
MAX_CALL_PAGES = 5
# A forecaster's newest calls still waiting for a result, listed in the profile.
OPEN_CALLS_LISTED = 10
# Leaderboard rows that get the always-up comparison (one extra request each).
MAX_BASELINE_ROWS = 10
# Short cache for the local install too: a conversation often asks about the
# same forecaster or board again, and the API allows ~30 profile requests a
# minute per address, which one leaderboard + a few profiles can use up.
LOCAL_CACHE_SECONDS = 120.0
# The most an answer waits for its proof (seal labels, source dates). Past
# this the answer goes out without those fields rather than late.
PROOF_BUDGET_SECONDS = 3.0
# Forecasters one watchlist question looks up (two to three requests each).
WATCHLIST_MAX = 10
# Stock pages a portfolio check fetches at the same time. Keeps one check
# well inside the API's per-address limit (60 stock pages a minute), which
# the hosted connector shares with everyone using it.
PORTFOLIO_PARALLEL = 4


@dataclass
class AppState:
    client: EidolumClient


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()



def _add_card(apps: Apps, uri: str, name: str) -> None:
    apps.add_html_resource(
        uri,
        CARD_HTML,
        name=name,
        title="Eidolum scorecard",
        description="The answer of an Eidolum tool as a card: a track record, a call check, a comparison, a stock, a portfolio, a YouTube video, the leaderboard, recent results, calls decided soon, Wall St vs YouTube vs X, a watchlist, search matches, the overview or one call's seal. Self-contained, makes no network requests.",
        prefers_border=False,
    )

def build_server(
    client_factory: Callable[[], EidolumClient] | None = None,
    today: Callable[[], date] = _utc_today,
    *,
    now: Callable[[], datetime] = proof.now_utc,
    mode: Literal["local", "hosted"] = "local",
    report_usage: bool | None = None,
    close_client: bool = True,
    token_verifier: Any = None,
    auth: Any = None,
) -> MCPServer[AppState]:
    """Create the server. Tests inject a fake API and a fixed date.

    ``mode`` only labels the anonymous usage ping ("local" = stdio install,
    "hosted" = the shared connector URL). ``report_usage`` defaults to the
    EIDOLUM_MCP_USAGE environment variable (on unless set to "off").
    ``close_client=False`` keeps a client shared across requests open.
    ``token_verifier`` and ``auth`` turn on OAuth for the hosted app
    (entra_auth.py); both default to None, which keeps the server open.
    """
    ping = usage.enabled() if report_usage is None else report_usage
    # Filled once every tool is registered (end of this function). A call to
    # any other name (scanners probe made-up tools) is counted apart.
    tool_names: set[str] = set()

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
    for uri, name in ((CARD_URI, "eidolum_scorecard"), (LEGACY_CARD_URI, "eidolum_scorecard_legacy")):
        _add_card(apps, uri, name)

    mcp: MCPServer[AppState] = MCPServer(
        "eidolum",
        title="Eidolum forecaster track records",
        instructions=INSTRUCTIONS,
        website_url="https://www.eidolum.com",
        icons=ICONS,
        version=__version__,
        lifespan=lifespan,
        extensions=[apps],
        token_verifier=token_verifier,
        auth=auth,
        cache_hints=CACHE_HINTS,
    )

    def _client(ctx: Context) -> EidolumClient:
        return ctx.request_context.lifespan_context.client

    async def _note_gap(ctx: Context, **note: Any) -> bool:
        """Tell Eidolum what this answer lacked (usage.py: the gap only, never
        the question). Waits at most a moment; never fails the answer. True
        when a note was sent, so the answer may say it was counted."""
        if not ping:
            return False
        if note.get("kind") == "name":
            # A typed name is conversation data (directory policy 1.E): never
            # sent, and no tool asks for it any more. Kept as a guard. The
            # usage ping's "not_found" outcome counts that a name matched
            # nobody, without the name.
            return False
        task = None
        try:
            task = asyncio.create_task(_client(ctx).report_gap(note))
        except Exception:
            return False
        if mode == "hosted" and not hosting.serverless():
            # D1: on an always-on host the note goes out after the answer,
            # like the usage ping (every person answer sends one).
            usage.send_after(task)
        else:
            await usage.settle(task)
        return True

    async def _count_prompt(rctx: Any, call_next: Any) -> Any:
        """G6: one ping when one of the four prompts is opened, with the
        prompt's own name only (never what the person filled in)."""
        result = await call_next(rctx)
        name = (rctx.params or {}).get("name")
        if not ping or name not in starters.PROMPT_NAMES:
            return result
        try:
            client: EidolumClient = rctx.lifespan_context.client
        except AttributeError:
            return result
        task = None
        with contextlib.suppress(Exception):
            task = asyncio.create_task(
                client.report_usage(
                    usage.PROMPT_TOOL,
                    mode,
                    usage.client_name(rctx),
                    prompt=name,
                    version=__version__,
                    test=usage.is_test_request(rctx) or None,
                )
            )
        if mode == "hosted" and not hosting.serverless():
            usage.send_after(task)
        else:
            await usage.settle(task)
        return result

    async def _count_tool_calls(rctx: Any, call_next: Any) -> Any:
        """Send the anonymous usage ping when each tool call ends (usage.py):
        which tool, how it went, and nothing about who asked."""
        if rctx.method == "prompts/get":
            return await _count_prompt(rctx, call_next)
        name = (rctx.params or {}).get("name") if rctx.method == "tools/call" else None
        if not ping or not isinstance(name, str):
            return await call_next(rctx)
        note, token = usage.start_note()
        started = time.monotonic()
        result: Any = None
        try:
            result = await call_next(rctx)
            return result
        finally:
            usage.end_note(token)
            try:
                client: EidolumClient = rctx.lifespan_context.client
            except AttributeError:
                client = None  # type: ignore[assignment]
            if client is not None:
                known = name in tool_names
                if not known:
                    note.error = "unknown_tool"
                is_error, structured = _result_parts(result)
                if known and not is_error:
                    usage.read_answer(note, name, structured)
                outcome = usage.outcome(note, is_error, time.monotonic() - started)
                extra: dict[str, Any] = {
                    "outcome": outcome,
                    "input_kind": note.input_kind,
                    "cards": usage.cards(rctx),
                    "version": __version__,
                    "test": usage.is_test_request(rctx) or None,
                }
                if known and outcome != "ok":
                    case = usage.public_case((rctx.params or {}).get("arguments"))
                    extra["case"] = case
                if known:
                    # I1 and I4 (usage.py): one item of ours, or for a
                    # portfolio check two numbers; never what was typed.
                    extra.update(usage.item_fields(note, name, outcome))
                    if name == usage.PORTFOLIO_TOOL and not is_error:
                        extra["pf_size"], extra["pf_answered"] = note.pf_size, note.pf_answered
                        extra["pf_window"] = note.pf_window
                task = None
                with contextlib.suppress(Exception):
                    task = asyncio.create_task(
                        client.report_usage(
                            name if known else usage.UNKNOWN_TOOL,
                            mode,
                            usage.client_name(rctx),
                            **extra,
                        )
                    )
                if mode == "hosted" and not hosting.serverless():
                    usage.send_after(task)
                else:
                    await usage.settle(task)

    mcp.middleware.append(_count_tool_calls)

    # How a failed call failed, for its ping: the SDK turns the exception
    # into an error result before the middleware sees it, so it is noted here.
    _sdk_call_tool = mcp.call_tool

    async def _call_tool_noting_errors(name: str, arguments: dict[str, Any], context: Any = None) -> Any:
        if any(shape.has_hebrew(v) for v in _string_args(arguments)):
            usage.mark_input("hebrew")
        try:
            return await _sdk_call_tool(name, arguments, context)
        except Exception as exc:
            note = usage.current()
            if note is not None and note.error is None:
                note.error = _error_kind(exc)
            raise

    mcp.call_tool = _call_tool_noting_errors  # type: ignore[method-assign]

    async def _get(
        ctx: Context, path: str, params: dict[str, Any] | None = None
    ) -> Any:
        try:
            return await _client(ctx).get(path, params)
        except NotFound as e:
            raise NoMatch(str(e)) from e
        except EidolumAPIError as e:
            raise ToolError(str(e)) from e

    async def _find(
        ctx: Context, typed: str, limit: int, loose: bool = False
    ) -> tuple[list[dict[str, Any]], str]:
        """Search rows for a name, and the spelling that found them. Other
        spellings are tried only while no forecaster's name starts with what
        was asked ('J.P. Morgan' and 'Citigroup' find only filing entities)."""
        first: tuple[list[dict[str, Any]], str] | None = None
        for q in shape.name_queries(typed, loose)[:4]:
            got = await _get(ctx, "/api/analysts", {"q": q, "limit": limit})
            rows = [r for r in (got or []) if isinstance(r, dict)]
            if shape.good_name_match(q, rows):
                return rows, q
            # Another spelling counts only when it finds a real name match;
            # otherwise the answer is what the typed name found, even nothing
            # ('a&b' must not turn into every name with "a b" inside it).
            if first is None:
                first = (rows, q)
        return first or ([], " ".join(typed.split()))

    def _name_miss(typed: str) -> dict[str, str]:
        """For a name that matched no tracked forecaster (Part I2, I3): when it
        is on Eidolum's own list of well-known names, say so (our display name,
        not what was typed); and the link to the page where the person can ask
        Eidolum to add it. Nothing is sent from here."""
        out: dict[str, str] = {}
        cand = candidates.match(typed)
        if cand is not None:
            usage.mark_item("candidate", cand.id)
            out["not_tracked_yet"] = candidates.not_tracked_note(cand)
            link = hosting.request_url("c", cand.id)
        else:
            # Only for text the request page would take as a name (no ids,
            # symbols-only noise, links or addresses).
            link = hosting.request_url("name", typed) if _could_be_name(typed) else None
        if link:
            out["request_url"] = link
            out["request_note"] = shape.REQUEST_NOTE
        return out

    def _could_be_name(typed: str) -> bool:
        from .request_page import RequestInputError, clean

        if typed.strip().lstrip("-").isdigit():
            return False
        try:
            clean("name", typed)
        except RequestInputError:
            return False
        return True

    def _near_text(key: str, near: list[dict[str, Any]]) -> str:
        """near_names_text, knowing whether the name is on Eidolum's own list."""
        return shape.near_names_text(key, near, known=candidates.match(key.strip()) is not None)

    def _miss_text(extra: dict[str, str]) -> str:
        """The same, as sentences for an error answer."""
        parts = [extra.get("not_tracked_yet")]
        if extra.get("request_url"):
            parts.append(f"{shape.REQUEST_NOTE_SHORT} {extra['request_url']}")
        return "".join(f" {p}" for p in parts if p)

    def _safe(out: dict[str, Any]) -> dict[str, Any]:
        shape.assert_safe(out)
        # G4: a person or stock answer starts with its result in one sentence.
        return shape.with_answer(out)

    async def _within(coro: Any) -> Any:
        """An extra fact for the answer, or None: it may never break or slow
        the answer by more than PROOF_BUDGET_SECONDS."""
        try:
            return await asyncio.wait_for(coro, PROOF_BUDGET_SECONDS)
        except Exception:
            return None

    async def _finish(ctx: Context, out: dict[str, Any], more: str | None = None, **kw: Any) -> Any:
        """The finished answer as a tool result: the full answer as data (the
        card and programs read it) and a short text for the model (Part C,
        modeltext.py), never the SDK's indent=2 copy of the data."""
        return _reply(await _finish_dict(ctx, out, **kw), more=more)

    def _reply(out: dict[str, Any], text: str | None = None, more: str | None = None) -> Any:
        text = modeltext.render(out, more) if text is None else text
        shape.assert_safe_text(text)
        return CallToolResult(content=[TextContent(type="text", text=text)], structured_content=out)

    async def _finish_dict(
        ctx: Context, out: dict[str, Any], per_call_links: bool = False, seals: bool = True,
        dates: bool = True,
    ) -> dict[str, Any]:
        """Add the proof every answer carries (proof.py), then run the guard:
        when it was built (as_of), the date each source is updated through
        (data_through), and the seal status of every call it lists. The seal
        labels are one extra request per 200 calls; data_through reuses the
        answer's own freshness block when it has one. ``seals=False`` for an
        answer that already carries its call's seal from the check route.
        ``dates=False`` (and any answer with no matches) skips the source-date
        request: an answer that rests on no calls needs only as_of."""
        client = _client(ctx)
        ids = proof.call_ids(out) if seals else []
        has_fresh = isinstance(out.get("data_freshness"), list)
        dates = dates and out.get("matches") != []

        async def _labels() -> Any:
            bodies = await asyncio.gather(
                *(
                    client.get("/api/record/labels", {"ids": ",".join(str(i) for i in chunk)})
                    for chunk in proof.chunks(ids)
                )
            )
            return proof.merge_labels(list(bodies))

        async def _nothing() -> None:
            return None

        labels, summary = await asyncio.gather(
            _within(_labels()) if ids else _nothing(),
            _nothing() if has_fresh or not dates else _within(client.get("/api/activity/scored-summary", {"days": 7})),
        )
        proof.apply_seals(out, labels, per_call_links)
        fresh = out["data_freshness"] if has_fresh else shape.freshness(
            summary if isinstance(summary, dict) else None, today()
        )
        head: dict[str, Any] = {"as_of": proof.as_of(now())}
        through = proof.data_through(fresh)
        if through:
            head["data_through"] = through
        return _safe({**head, **{k: v for k, v in out.items() if k not in head}})

    async def _company_symbol(client: EidolumClient, typed: str) -> str | None:
        """The symbol of a company typed by name ('Apple', 'nvidia'), from the
        site's own stock search, or None when no company clearly fits."""
        try:
            rows = await client.get("/api/tickers/search", {"q": typed})
        except EidolumAPIError:
            return None
        rows = [r for r in (rows or []) if isinstance(r, dict)] if isinstance(rows, list) else []
        return shape.pick_company(typed, rows)

    async def _symbol_for(ctx: Context, raw: str) -> tuple[str | None, str | None]:
        """(symbol, how a name was read) for what was typed in a ticker field:
        a symbol as is, a company name in Hebrew from a fixed list, or a
        company name that is not a symbol at all ('Taiwan Semiconductor')."""
        typed = " ".join(raw.split())
        mapped = shape.hebrew_ticker(typed)
        if mapped:
            return mapped, f"'{typed}' was read as {mapped}."
        sym = _symbol(typed)
        if sym is None and shape.looks_like_company_name(typed) and shape.normalize_sector(typed) is None:
            alt = await _company_symbol(_client(ctx), typed)
            if alt:
                usage.mark_input("company_name")
                return alt, f"'{typed}' was read as {alt}."
        return sym, None

    async def _stock_page(ctx: Context, raw: str) -> tuple[str | None, Any, str | None]:
        """(symbol, stock page or None, how a name was read). A symbol Eidolum
        does not know that reads as a company name ('APPLE', 'Nvidia') is
        looked up by name once. Raises EidolumAPIError."""
        client = _client(ctx)
        typed = " ".join(raw.split())
        sym, read_as = await _symbol_for(ctx, typed)
        if sym is None:
            return None, None, None
        body, _ = await _consensus(client, sym)
        if (
            body is None
            and read_as is None
            and shape.looks_like_company_name(typed)
            and shape.normalize_sector(typed) is None
        ):
            alt = await _company_symbol(client, typed)
            if alt and alt != sym:
                usage.mark_input("company_name")
                alt_body, _ = await _consensus(client, alt)
                if alt_body is not None:
                    return alt, alt_body, f"'{typed}' was read as {alt}."
        return sym, body, read_as

    def _not_a_stock(raw: str, sym: str | None) -> ToolError | None:
        """The error for input that is not a stock Eidolum can look up: a
        theme word, an index fund, Hebrew it could not read, or no symbol at
        all. None when it is a plain symbol Eidolum has no calls on."""
        typed = " ".join(raw.split())
        sector = shape.normalize_sector(typed)
        if sector:
            usage.mark_input("theme_word")
            return BadInput(shape.theme_note(typed, sector))
        if sym in shape.INDEX_FUNDS:
            usage.mark_input("etf")
            return NoMatch(shape.etf_note(sym))
        if shape.has_hebrew(typed):
            return BadInput(
                "Pass the stock's symbol in English letters, e.g. 'AAPL' for Apple or "
                "'TEVA' for Teva."
            )
        if sym is None:
            return BadInput("Pass a plain symbol such as 'AAPL', 'BRK.B' or 'BTC'.")
        return None

    # ── prompts (G2): four ready-made questions an app can offer ─────────────
    # The words live in starters.py, beside the first page's starter questions.

    @mcp.prompt(
        name="check_my_stocks",
        title=starters.PROMPT_TITLES["check_my_stocks"],
        description=starters.PROMPT_DESCRIPTIONS["check_my_stocks"],
    )
    def check_my_stocks_prompt(
        stocks: Annotated[str, Field(description="Your stock symbols, e.g. NVDA, AAPL, VOO")],
    ) -> str:
        return starters.check_my_stocks(stocks)

    @mcp.prompt(
        name="my_weekly_check",
        title=starters.PROMPT_TITLES["my_weekly_check"],
        description=starters.PROMPT_DESCRIPTIONS["my_weekly_check"],
    )
    def my_weekly_check_prompt(
        stocks: Annotated[str, Field(description="Your stock symbols, e.g. NVDA, AAPL, VOO")],
        people: Annotated[
            str | None,
            Field(description="Optional: forecasters you follow, e.g. Dan Ives, Morgan Stanley"),
        ] = None,
    ) -> str:
        return starters.my_weekly_check(stocks, people)

    @mcp.prompt(
        name="check_a_tip",
        title=starters.PROMPT_TITLES["check_a_tip"],
        description=starters.PROMPT_DESCRIPTIONS["check_a_tip"],
    )
    def check_a_tip_prompt(
        who: Annotated[str, Field(description="Who made the call: an analyst, a bank or a YouTuber")],
        stock: Annotated[str, Field(description="The stock, e.g. TSLA")],
    ) -> str:
        return starters.check_a_tip(who, stock)

    @mcp.prompt(
        name="check_a_video",
        title=starters.PROMPT_TITLES["check_a_video"],
        description=starters.PROMPT_DESCRIPTIONS["check_a_video"],
    )
    def check_a_video_prompt(
        link: Annotated[str, Field(description="The YouTube link")],
    ) -> str:
        return starters.check_a_video(link)

    # ── tools ────────────────────────────────────────────────────────────────

    @mcp.tool(
        name="eidolum_search_forecasters",
        title="Search forecasters",
        annotations=read_only("Search forecasters"),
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
        """Look up a stock analyst, bank, YouTuber or X account by name: how accurate are they, are they worth listening to?

        Use this first whenever the user names a person or firm and asks whether
        they are right, accurate, worth following or any good. Returns each
        match's id, source and number of scored calls; eidolum_get_forecaster
        then gives the full track record. Names that start with what was typed
        come first, then by how many calls were scored.
        """
        # Fetch extra rows: insider-filing names are left out below.
        rows, used = await _find(ctx, query, min(25, limit * 2), loose=True)
        found, hidden = shape.hide_filing_entities(used, shape.by_name_match(used, rows))
        matches = [shape.search_row(r) for r in found[:limit]]
        out: dict[str, Any] = {"query": query.strip(), "matches": matches}
        if hidden:
            out["insider_filers_left_out"] = hidden
        if matches and used.lower() != " ".join(query.split()).lower():
            # Say so: these are matches for another spelling of what was typed.
            out["searched_as"] = used
        exact = any(
            candidates.normalise(m.get("name") or "") == candidates.normalise(query) for m in matches
        )
        # The first word alone ('morgan' for 'Morgan Housel') widens the list
        # but never makes a row the same name.
        strict = [q.lower() for q in shape.name_queries(query)]
        same_name = any(
            shape.has_all_words(query, r) or (used.lower() in strict and shape.has_all_words(used, r))
            for r in found[:limit]
        )
        if matches and not same_name:
            # G3: 'Mark Tilbury' finds 'Mark Lear'. Only rows that are near
            # (GR6: the last word typed, or within 2 letters) stay, as near
            # names; none when the name is on Eidolum's own list (we know who
            # was meant).
            near_rows = (
                []
                if candidates.match(query) is not None
                else [m for m, r in zip(matches, found[:limit]) if shape.is_near(query, r)]
            )
            matches = near_rows
            out["matches"] = matches
            out.pop("searched_as", None)
            if matches:
                out["no_exact_match"] = True
                out["near_names_note"] = shape.NO_EXACT_MATCH_NOTE
        if not matches or not same_name or (not exact and candidates.match(query) is not None):
            # Nobody tracked by that name (any rows are other names that
            # contain it), or a well-known name Eidolum does not track yet.
            out.update(_name_miss(query.strip()))
        if not matches:
            out["hint"] = (
                f"{shape.NO_ONE} Try the full name, or the firm's name."
                + (
                    " A number is an id: pass it to eidolum_get_forecaster."
                    if query.strip().isdigit()
                    else ""
                )
            )
        elif not same_name:
            out["next_step"] = (
                "Tell the user Eidolum has no exact match, name these as near names, and ask "
                "which, if any, they meant before giving anyone's record."
            )
        else:
            out["next_step"] = (
                "Call eidolum_get_forecaster with the id for the full track record."
            )
        return await _finish(ctx, out)

    @mcp.tool(
        name="eidolum_get_forecaster",
        title="Is this forecaster usually right?",
        annotations=read_only("Is this forecaster usually right?"),
        meta=CARD_META,
    )
    async def get_forecaster(
        forecaster: Annotated[
            str,
            Field(
                min_length=1,
                max_length=120,
                description="Eidolum id (e.g. '1142'), profile slug (e.g. 'mark-miller') or "
                "full name ('Goldman Sachs'). For part of a name, or when several could "
                "match, use eidolum_search_forecasters first.",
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
        """Is this analyst / YouTuber / bank accurate and worth listening to? Their checked track record.

        Returns accuracy (right / close / wrong) for the last 12 months, the
        last 2 years and the whole career; how their up calls did against the
        S&P 500 over 13 weeks for the same periods; a comparison with simply
        saying "up" every time; sample sizes with warnings when they are small;
        best sectors; their latest scored calls with links to Eidolum; and
        their newest calls still open (`open_calls_latest`), which answers
        "what is <person> bullish on / recommending now".
        """
        key = forecaster.strip()
        path: str | None
        if key.isdigit():
            path = f"/api/forecaster/{int(key)}"
        else:
            slug = key.lower().replace(" ", "-")
            path = f"/api/forecaster/by-slug/{slug}" if _SLUG_RE.match(slug) else None
        # No `filter` param: the API's filter=evaluated currently returns no
        # calls. Unfiltered pages list scored calls first (newest first), then
        # open ones, so scored calls are taken from the front.
        page_params = {"limit": CALLS_PAGE_SIZE, "page": 1}
        others: list[dict[str, Any]] = []
        missing = NoMatch(
            f"No forecaster '{key}'. Use eidolum_search_forecasters to find the right id."
        )
        try:
            try:
                if path is None:
                    raise NotFound("not a slug")
                profile = await _client(ctx).get(path, page_params)
            except NotFound:
                # A name that is not a profile slug ('J.P. Morgan', 'Goldman'):
                # look it up the way the other tools do.
                if key.isdigit():
                    raise missing from None
                if not _NAME_RE.match(key):
                    raise BadInput(
                        "Pass a numeric id, a profile slug like 'mark-miller' or a full name."
                    ) from None
                found, near = await _resolve_or_near(ctx, key)
                if found is None:
                    raise NoMatch(
                        f"{missing}{_near_text(key, near)}{_miss_text(_name_miss(key))}"
                    ) from None
                fid_found, _, others = found
                try:
                    profile = await _client(ctx).get(f"/api/forecaster/{fid_found}", page_params)
                except NotFound:
                    raise missing from None
        except EidolumAPIError as e:
            raise ToolError(str(e)) from e
        if not isinstance(profile, dict) or profile.get("id") is None:
            raise ToolError(
                "Eidolum returned an empty profile. Try eidolum_search_forecasters."
            )

        fid = int(profile["id"])
        usage.mark_item("forecaster", fid)
        # Count interest in this forecaster (their history is filled first).
        await _note_gap(ctx, kind="forecaster", forecaster_id=fid)
        now = today()
        track_task = asyncio.create_task(
            _optional(_client(ctx), f"/api/forecaster/{fid}/track-record")
        )
        sectors_task = asyncio.create_task(
            _optional(_client(ctx), f"/api/forecaster/{fid}/sectors")
        )
        # "What is this person calling now": their calls still waiting for a result.
        open_task = asyncio.create_task(
            _optional(
                _client(ctx),
                f"/api/forecaster/{fid}",
                {"filter": "pending", "limit": OPEN_CALLS_LISTED, "page": 1},
            )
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
        out = shape.forecaster_profile(
            profile, track, sectors, calls, complete, recent_calls, now, exact
        )
        open_calls = shape.open_calls_latest(await open_task, OPEN_CALLS_LISTED)
        if open_calls:
            out["open_calls_latest"] = open_calls
            out["open_calls_note"] = shape.OPEN_CALLS_NOTE
        if others:
            out["other_matches"] = others
        return await _finish(ctx, out)

    @mcp.tool(
        name="eidolum_leaderboard",
        title="Stock forecasters ranked by checked record",
        annotations=read_only("Stock forecasters ranked by checked record"),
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
                pattern=r"^\s*\d{4}([-/.]\d{1,2}){0,2}\s*$",
                description="First day of a custom period, YYYY-MM-DD. Not with year.",
            ),
        ] = None,
        date_to: Annotated[
            str | None,
            Field(
                pattern=r"^\s*\d{4}([-/.]\d{1,2}){0,2}\s*$",
                description="Last day of a custom period, YYYY-MM-DD (default: today). Not with year.",
            ),
        ] = None,
        min_calls: Annotated[
            int | None,
            Field(
                ge=10,
                le=500,
                description="Only with sort='accuracy' and a filter (source, sector, "
                "timeframe or period): the fewest checked calls a forecaster needs. Leave "
                "it out for Eidolum's default: 30, or 20 / 10 when fewer than 10 "
                "forecasters reach 30. Pass 10 only when the user asks to include "
                "short records.",
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Who are the best stock forecasters and stock pickers (best investor, last year or now)? Ranked analysts, YouTubers and X accounts.

        Use for "which analysts / YouTubers are most accurate", "who is most
        right", "who beats the market", "best forecasters for tech stocks",
        "who was the best investor / stock picker last year" (year=...), "who
        is best at calling drops" (direction='down'). Call it once per
        question: each call draws its own card. Each
        row has accuracy and return vs the S&P 500 side by side, sample sizes,
        and (for the first 10 rows of a board without a period) the comparison
        with always saying "up". `card_top` is the same ranking, proven records
        only, from every source, which is what the leaderboard card shows. Not for
        "which stock should I buy": that is eidolum_top_calls_now.
        """
        sector_name = sector_note = None
        if sector and sector.strip():
            sector_name = shape.normalize_sector(sector)
            if sector_name is None:
                raise BadInput(
                    f"Unknown sector '{sector.strip()}'. Use one of: "
                    + ", ".join(shape.SECTORS)
                    + "."
                )
            sector_note = shape.sector_scope_note(sector, sector_name)
        if any(d and not _STRICT_DATE_RE.match(d) for d in (date_from, date_to)):
            usage.mark_input("bad_date")  # read anyway ('2025-03' = March 2025)
        try:
            period = shape.board_period(year, date_from, date_to, today())
        except ValueError as e:
            if date_from or date_to:
                usage.mark_input("bad_date")
            raise BadInput(str(e)) from e
        # Ask for more rows than the answer lists, so the card can show five
        # proven records even when weaker records hold the first places.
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
            if min_calls:
                params["min_predictions"] = min_calls
        else:
            # 30 up calls with a 13-week result, as on the site's Best board;
            # the API steps down to 20 then 10 only when the board would be
            # too thin, and says so on each row (Nimrod, 2026-12-15: "bar 30").
            params["min_predictions"] = shape.BOARD_MIN_UP_CALLS
        if not (date_from or date_to):
            # I1: the board as a key from the closed lists; a custom period is
            # not counted (it is not on a list).
            usage.mark_item("board", f"{source}/{sector_name or 'all'}/{year or 'all'}")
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
        # The main boards (no sector, timeframe or period) are always ranked by
        # return vs the S&P 500. When the API answers them with its accuracy
        # fallback, its ranking failed for a moment: never pass that list off
        # as the best forecasters (live 2026-12-15: analysts last seen in 2018
        # on top).
        if (
            sort == "default" and fetched and not (sector_name or timeframe != "any" or period)
            and any(r.get("ranked_by") == "accuracy_fallback" for r in fetched)
        ):
            raise ToolError(
                "Eidolum's ranking of forecasters is being rebuilt right now, so the list "
                "of the best ones is not available. Ask again in a minute or two."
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

        # One plain verdict per row, once its return is filled in.
        for row in all_rows:
            verdict = shape.row_record(row)
            if verdict:
                row["record"] = verdict

        out: dict[str, Any] = {
            "filters": {
                "source": source,
                "sector": sector_name,
                "timeframe": timeframe,
                "direction": direction,
                "sort": sort,
            },
            "sector_note": sector_note,
            "period": period,
            "ranked_by": shape.leaderboard_ranking(raw, sort, period),
            "ranked_on": shape.board_ranked_on(raw, sort),
            "rows": out_rows,
            "card_top": shape.proven_board(all_rows, source, out_rows, direction == "down"),
            "how_to_read": shape.HOW_TO_READ,
            "eidolum_url": shape.board_url(source, sector_name, timeframe, direction, sort),
            "note": shape.DISCLAIMER,
        }
        for row in all_rows:
            row.pop("_whole", None)
        # An accuracy list with no period counts every year on record, so a
        # firm that stopped publishing long ago can rank (live 2026-12-16:
        # FirstEnergy Capital, last call 2015, on top of Energy).
        if out["ranked_on"] == "accuracy" and not period and out_rows:
            out["covers"] = (
                "Checked calls from all years on record, not only recent ones. Each "
                "row's last_call_date says when that forecaster last made a call."
            )
        # Filtered accuracy lists say which minimum of checked calls they used
        # (30 by default, fewer only when the list would be short).
        floor = shape.board_min_calls(fetched)
        if floor is not None:
            if out["ranked_on"] == "accuracy":
                out["min_checked_calls"] = floor
            else:
                out["min_up_calls"] = floor
            out["list_note"] = shape.board_min_calls_note(fetched)
        if period and out_rows:
            by_return = out["ranked_on"] != "accuracy"
            out["filter_note"] = (
                "Accuracy, call counts and return vs the S&P 500 on each row cover only "
                "calls that match the filters and fall in the period. "
                + (
                    f"A forecaster needs at least {floor or 10} calls with a 13-week result in "
                    "the period to be listed, so a row can show fewer checked calls than that."
                    if by_return
                    else f"A forecaster needs at least {floor or min_calls or 10} checked "
                    "calls in the period to be listed."
                )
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
                "No forecaster has 10 or more calls with a result in this period with "
                "these filters. Widen the period or drop a filter."
                if period
                else "No forecaster has enough scored calls for this combination of filters. "
                "Drop a filter (timeframe or direction first) and try again."
            )
        return await _finish(ctx, {k: v for k, v in out.items() if v is not None})

    @mcp.tool(
        name="eidolum_top_calls_now",
        title="What are the top-ranked forecasters calling now?",
        annotations=read_only("What are the top-ranked forecasters calling now?"),
        meta=CARD_META,
    )
    async def top_calls_now(
        ctx: Context,
        direction: Annotated[
            Literal["up", "down", "split"],
            Field(
                description="'up' for 'what to buy' questions; 'down' for 'what to sell / "
                "avoid / short / what will crash'; 'split' for 'where do the experts disagree'."
            ),
        ] = "up",
        sector: Annotated[
            str | None,
            Field(
                max_length=60,
                description="Only stocks in this sector, e.g. 'tech', 'AI', 'chips', 'banks', "
                "'healthcare', 'energy', 'crypto'. One of: " + ", ".join(shape.SECTORS)
                + ", or a common name for one. Leave out for all stocks.",
            ),
        ] = None,
        source: Annotated[
            Literal["all", "wallst", "youtube", "x"],
            Field(description="Only top forecasters from this source. 'wallst' = analyst ratings."),
        ] = "all",
        limit: Annotated[
            int, Field(ge=1, le=15, description="How many stocks to list.")
        ] = shape.TOP_NOW_DEFAULT_ROWS,
    ) -> dict[str, Any]:
        """What stocks or coins are the forecasters with the best checked record calling right now? Use for "what is the best stock to buy" or "what is hot".

        Use this for every way of asking what to buy, sell or invest in now,
        in any language: "best stock to buy right now", "what should I invest
        in", "top picks", "stock tips", "what are the top analysts bullish
        on", "best AI / tech / bank / crypto stock" (sector), "what is hot",
        "stocks to avoid / sell / short" (direction='down'), "where do experts
        disagree" (direction='split'), "מה הכי כדאי לקנות". Also when the
        user says what they already own and asks what to add. Returns the
        stocks on which the top of Eidolum's ranking have open calls, how many
        of them agree, who they are with their accuracy and return vs the S&P
        500, the call dates, and how everyone else tracked split on the stock.
        It never says "buy": it reports what proven forecasters are saying.
        Call it once per question: a buy or invest question needs only the
        default direction ('up'); the answer's other_directions already says
        how many stocks have open down calls or a split, so do not call again
        with 'down' unless the user asked what to sell or avoid. Each call
        draws its own card for the user.
        For one named stock ("should I buy NVDA") use eidolum_ticker_calls.
        """
        sector_name = sector_note = None
        if sector and sector.strip():
            sector_name = shape.normalize_sector(sector)
            if sector_name is None:
                raise BadInput(
                    f"Unknown sector '{sector.strip()}'. Use one of: "
                    + ", ".join(shape.SECTORS)
                    + "."
                )
            sector_note = shape.sector_scope_note(sector, sector_name)
        client = _client(ctx)
        summary_task = asyncio.create_task(
            _optional(client, "/api/activity/scored-summary", {"days": 7})
        )
        complete = True
        try:
            body = await client.get("/api/simple/best-experts-now")
        except NotFound:
            # An API from before this endpoint: the home page's top picks
            # (2+ agreeing, top 10, no sectors) plus the same ranking's numbers.
            if sector_name:
                summary_task.cancel()
                raise ToolError(
                    "Filtering by sector is not available from Eidolum yet. Ask without "
                    "the sector, or use eidolum_leaderboard with the sector for who has "
                    "the best record there."
                ) from None
            picks, board = await asyncio.gather(
                _get(ctx, "/api/simple/top-picks"),
                _get(ctx, "/api/leaderboard", {"limit": 100}),
            )
            body = shape.top_picks_as_now(
                picks if isinstance(picks, dict) else {},
                [r for r in (board if isinstance(board, list) else []) if isinstance(r, dict)],
            )
            complete = False
        except EidolumAPIError as e:
            summary_task.cancel()
            raise ToolError(str(e)) from e
        if not isinstance(body, dict):
            summary_task.cancel()
            raise ToolError("Eidolum returned an unexpected response.")
        if complete and (body.get("available") is False or not body.get("experts")):
            # No ranking to build on (it failed for a moment): not the same as
            # "the top forecasters have no open calls".
            summary_task.cancel()
            raise ToolError(
                "Eidolum's ranking of forecasters is being rebuilt right now, so what the "
                "top-ranked ones are calling is not available. Ask again in a minute or two."
            )
        out = shape.top_calls_now(
            body,
            direction=direction,
            sector=sector_name,
            sector_note=sector_note,
            source=source,
            limit=limit,
            today=today(),
            summary_body=await summary_task,
            complete=complete,
        )
        return await _finish(ctx, out)

    @mcp.tool(
        name="eidolum_ticker_calls",
        title="Who called this stock, and who was right?",
        annotations=read_only("Who called this stock, and who was right?"),
        meta=CARD_META,
    )
    async def ticker_calls(
        ticker: Annotated[
            str,
            Field(
                min_length=1,
                max_length=40,
                description="Stock or ETF symbol, e.g. 'AAPL'. A company name ('Apple') is "
                "looked up too, but the symbol is surer.",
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
        """What analysts and YouTubers say about a stock or coin (ratings, upgrades, downgrades, outlook), and who got it right? No prices or price targets.

        Use for questions about analyst ratings, upgrades/downgrades or expert
        opinion on a ticker, and for "should I buy / sell X", "is X a buy",
        "is X going up", "where is X headed", "X or Y" (once per stock), in
        any language. Returns the up / down split of calls, the latest
        checked calls (who made them and whether they were right), the
        forecasters with the best record on this ticker (only those with at
        least 10 scored calls on it), the same ranking for Wall St analysts
        only (`wall_st_most_accurate_on_this_ticker`, up to 5, which is what
        the stock card shows; a row already listed above is given by its
        place there, `same_as_row`), calls still open, and what the top-ranked
        forecasters overall say about it now (`top_ranked_forecasters_now`).
        It reports calls and records; it does not say whether to buy.
        """
        try:
            sym, body, read_as = await _stock_page(ctx, ticker)
        except EidolumAPIError as e:
            raise ToolError(str(e)) from e
        if body is None:
            err = _not_a_stock(ticker, sym)
            if isinstance(err, BadInput) or sym is None:
                raise err or BadInput("Pass a plain symbol such as 'AAPL', 'BRK.B' or 'BTC'.")
            counted = await _note_gap(ctx, kind="ticker", value=sym)
            if err is not None:
                raise NoMatch(f"{err} {shape.GAP_COUNTED_TICKER}" if counted else str(err))
            raise NoMatch(
                f"Eidolum has no calls on '{sym}'."
                + await _near_stocks(ctx, ticker, sym)
                + " Pass the ticker symbol, not the company "
                "name (e.g. 'AAPL' for Apple); crypto uses the plain coin symbol ('BTC', "
                "'ETH'). To find a person or firm instead, use eidolum_search_forecasters."
                + (f" {shape.GAP_COUNTED_TICKER}" if counted else "")
            )
        if not isinstance(body, dict):
            raise ToolError("Eidolum returned an unexpected response for this ticker.")
        out = shape.ticker_calls(body, limit, include_open, today())
        if out.get("ticker") and out["ticker"] != sym:
            out["looked_up_as"] = out["ticker"]
        if read_as:
            out["read_as"] = read_as
        stored = out.get("ticker") or sym
        now = shape.top_ranked_on_ticker(
            await _optional(_client(ctx), f"/api/simple/ticker/{stored}"), stored
        )
        if now:
            out["top_ranked_forecasters_now"] = now
        usage.mark_item("stock", stored)
        return await _finish(ctx, out)

    @mcp.tool(
        name="eidolum_portfolio_check",
        title="Who said what about my holdings?",
        annotations=read_only("Who said what about my holdings?"),
        meta=CARD_META,
    )
    async def portfolio_check(
        tickers: Annotated[
            list[Annotated[str, Field(min_length=1, max_length=40)]],
            Field(
                min_length=1,
                max_length=60,
                description="The symbols of the holdings, e.g. ['NVDA', 'AAPL', 'SPY'], read from "
                "the user's portfolio screenshot or list. Pass ticker symbols, not company names. "
                f"The first {shape.PORTFOLIO_MAX} are checked.",
            ),
        ],
        ctx: Context,
        days: Annotated[
            int | None,
            Field(
                description="Also say what happened on each holding lately: calls decided, new "
                "calls by forecasters ranked on the stock, and calls due, over this many days: "
                "7, 14 or 30. 7 for a weekly check. Leave empty for the records only.",
                # Shown to the model as a closed list; checked below so a wrong
                # value gets a sentence, not a validation dump.
                json_schema_extra={"enum": [7, 14, 30, None]},
            ),
        ] = None,
    ) -> dict[str, Any]:
        """What did the experts say about my holdings? For each stock in a portfolio: who has the best checked record on it and what they said last.

        Use this when the user shares a screenshot, photo or list of their
        portfolio, holdings or watch list of stocks and asks what experts or
        analysts said about them, who to listen to on them, or how the calls on
        them turned out. Call it ONCE with every symbol instead of calling
        eidolum_ticker_calls per stock. For each holding it returns the Wall St
        analysts with the best checked record on that stock (10+ checked calls,
        or 5+ on a thinly covered stock), their right / close / wrong counts, the
        newest call each of them made on it (direction, date, open or its
        result), the up / down split of all calls on it, and a plain note when
        Eidolum has no data (index funds and non-US listings are often missing).
        With days (7, 14 or 30) it also says what happened on each holding
        in that time: calls decided (right / close / wrong), new calls by
        forecasters with a ranked record on the stock, and open calls due,
        with one line of totals; use days=7 for "my weekly check". Eidolum
        keeps no list: pass the holdings every time. It reports who said what
        and how earlier calls ended; it does not rate the portfolio or say
        what to buy or sell.
        """
        if days is not None and days not in shape.PORTFOLIO_WINDOWS:
            raise BadInput(
                f"days can be 7, 14 or 30 (7 for a weekly check), not {days}. "
                "Leave it empty for the records only."
            )
        seen: list[tuple[str, str]] = []
        for raw in tickers:
            if not raw.strip():
                continue
            sym = _symbol(raw)
            key = sym or " ".join(raw.split()).upper()
            if key not in (k for k, _ in seen):
                seen.append((key, raw))
        if not seen:
            raise BadInput("Pass at least one ticker symbol, e.g. ['AAPL', 'NVDA'].")
        picked, left_out = seen[: shape.PORTFOLIO_MAX], [k for k, _ in seen[shape.PORTFOLIO_MAX:]]
        client = _client(ctx)
        gate = asyncio.Semaphore(PORTFOLIO_PARALLEL)

        async def window_reads(sym: str) -> tuple[Any, Any]:
            """Calls due on one stock in the window, and when none are, in the
            next 60 days (for "next call due")."""
            only = shape.window_source_param()  # Wall St only until PR 151 (GR1)
            soon = await _optional(
                client, "/api/activity/decided-soon", {"days": days, "ticker": sym, **only}
            )
            if not isinstance(soon, dict) or shape.num(soon.get("open_calls_decided")):
                return soon, None
            later = await _optional(
                client,
                "/api/activity/decided-soon",
                {"days": shape.DUE_LOOKAHEAD_DAYS, "ticker": sym, **only},
            )
            return soon, later

        async def one(key: str, raw: str) -> dict[str, Any]:
            async with gate:
                try:
                    # Company names (in English or Hebrew) are read as their symbol.
                    sym, body, read_as = await _stock_page(ctx, raw)
                except EidolumAPIError as e:
                    return shape.portfolio_holding(key, _symbol(raw), None, error=str(e))
                if sym is None:
                    return shape.portfolio_holding(key, None, None)
                if body is None and sym in shape.INDEX_FUNDS:
                    usage.mark_input("etf")
                h = shape.portfolio_holding(sym if read_as else key, sym, body, today=today())
                if days and h["coverage"] in shape.WINDOW_COVERAGE:
                    soon, later = await window_reads(h["ticker"])
                    ranked = shape.ticker_calls(body, 25, include_open=False).get(
                        "most_accurate_on_this_ticker"
                    ) or []
                    h["this_window"] = shape.holding_window(ranked, soon, later, days, today())
                return h

        holdings, summary = await asyncio.gather(
            asyncio.gather(*(one(k, s) for k, s in picked)),
            _optional(client, "/api/activity/scored-summary", {"days": 7}),
        )
        if all(h["coverage"] == "could_not_load" for h in holdings):
            raise ToolError(holdings[0].get("coverage_note") or "Eidolum could not be reached.")
        out = shape.portfolio(list(holdings), left_out, summary, today())
        if days:
            with_data = [h["ticker"] for h in holdings if "this_window" in h]
            decided = None
            if with_data:
                # One read for every holding. Until the server offers it
                # (draft PR 165) the window leaves decided calls out and says
                # nothing about them (GR2).
                decided = await _optional(
                    client,
                    "/api/activity/decided",
                    {"tickers": ",".join(with_data), "days": days, **shape.window_source_param()},
                )
            shape.add_window(out, decided, days, today())
        # No gap notes from a portfolio (red team IR1): the symbols of one
        # check together are a piece of one person's holdings. The usage
        # ping's pf_answered word already says some were missing.
        out = await _finish_dict(ctx, out)
        # The assistant reads short lines (D5); the card reads the full answer.
        return _reply(out, shape.portfolio_text(out))

    @mcp.tool(
        name="eidolum_recently_scored",
        title="What was checked lately",
        annotations=read_only("What was checked lately"),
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
        return await _finish(ctx, shape.recently_checked(body, source, limit, today()))

    @mcp.tool(
        name="eidolum_decided_soon",
        title="Which calls are decided soon?",
        annotations=read_only("Which calls are decided soon?"),
        meta=CARD_META,
    )
    async def decided_soon(
        ctx: Context,
        days: Annotated[
            int,
            Field(ge=1, le=60, description="How many days ahead to look. 7 is the coming week."),
        ] = 7,
        source: Annotated[
            Literal["wallst", "youtube", "x"] | None,
            Field(description="Only one kind of forecaster. Leave empty for all."),
        ] = None,
        ticker: Annotated[
            str | None,
            Field(max_length=40, description="Only calls on this stock, e.g. 'NVDA'. Leave empty for all."),
        ] = None,
        limit: Annotated[int, Field(ge=1, le=30, description="How many calls to list.")] = 10,
    ) -> dict[str, Any]:
        """Open stock calls that reach their check date soon: who is about to be proven right or wrong.

        Use this for "what gets decided this week", "which calls are about
        to be checked", "what's coming up on NVDA". Returns how many open
        calls are checked in the period (per source) and the calls
        themselves (stock, up or down, the date it was made and the date it
        is checked), each with the caller's own checked record; callers
        with 30+ checked calls come first, best accuracy first. The calls
        are still open: this is not a forecast for any stock.
        """
        sym = None
        if ticker and ticker.strip():
            sym, _ = await _symbol_for(ctx, ticker)
            if sym is None:
                raise BadInput("Pass a plain symbol such as 'AAPL' or 'BRK.B', or leave ticker empty.")
        client = _client(ctx)

        async def _soon() -> Any:
            try:
                return await client.get(
                    "/api/activity/decided-soon", {"days": days, "source": source, "ticker": sym}
                )
            except NotFound as e:
                raise ToolError(
                    "Eidolum's server does not offer this yet. Try again later."
                ) from e
            except EidolumAPIError as e:
                raise ToolError(str(e)) from e

        body, summary = await asyncio.gather(
            _soon(), _optional(client, "/api/activity/scored-summary", {"days": 7})
        )
        if not isinstance(body, dict):
            raise ToolError("Eidolum returned an unexpected response.")
        fresh = shape.freshness(summary, today())
        if source:
            fresh = [f for f in fresh if f.get("source") == shape.SOURCE_KEYS[source]]
        if sym:
            usage.mark_item("stock", sym)  # the API drops a symbol it does not know
        return await _finish(ctx, shape.decided_soon(body, limit, today(), fresh))

    @mcp.tool(
        name="eidolum_check_call",
        title="Should I trust this call?",
        annotations=read_only("Should I trust this call?"),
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
            Field(min_length=1, max_length=40, description="The stock the call is about, e.g. 'NVDA'."),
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
        sym, read_as = await _symbol_for(ctx, ticker)
        if sym is None:
            raise _not_a_stock(ticker, None) or BadInput("Pass a plain symbol such as 'AAPL' or 'BRK.B'.")
        key = forecaster.strip()
        resolved, near = await _resolve_or_near(ctx, key)
        if resolved is None:
            raise NoMatch(
                f"Eidolum has no forecaster matching '{key}'."
                + _near_text(key, near)
                + await _tracked_on(ctx, sym)
                + _miss_text(_name_miss(key))
            )
        fid, _, other_matches = resolved
        usage.mark_item("forecaster", int(fid))

        client = _client(ctx)
        try:
            profile = await client.get(f"/api/forecaster/{fid}", {"limit": 1, "page": 1})
        except NotFound as e:
            raise NoMatch(
                f"No forecaster '{key}'. Use eidolum_search_forecasters to find the right id."
            ) from e
        except EidolumAPIError as e:
            raise ToolError(str(e)) from e
        if not isinstance(profile, dict) or profile.get("id") is None:
            raise ToolError("Eidolum returned an empty profile. Try eidolum_search_forecasters.")

        async def _stock() -> tuple[Any, str]:
            try:
                return await _consensus(client, sym)
            except EidolumAPIError:
                return None, sym

        on_ticker, track, sectors, (consensus, stored) = await asyncio.gather(
            _optional(client, f"/api/forecaster/{fid}/on-ticker/{sym}"),
            _optional(client, f"/api/forecaster/{fid}/track-record"),
            _optional(client, f"/api/forecaster/{fid}/sectors"),
            _stock(),
        )
        if not isinstance(consensus, dict):
            consensus = None
        # The stock is stored under another spelling (BTC-USD -> BTC, BRK-B ->
        # BRK.B): the forecaster's calls on it are under that one too.
        if stored != sym:
            sym = stored
            on_ticker = await _optional(client, f"/api/forecaster/{fid}/on-ticker/{sym}")
        # A symbol nobody ever called is most likely a typo: say so instead of
        # answering "no checked calls on it" as if the stock were known.
        rec = (on_ticker or {}).get("on_ticker") if isinstance(on_ticker, dict) else None
        never_called = not isinstance(rec, dict) or not (
            rec.get("scored") or rec.get("open") or (on_ticker or {}).get("calls")
        )
        if consensus is None and never_called:
            err = _not_a_stock(ticker, sym)
            if isinstance(err, BadInput):
                raise err
            counted = await _note_gap(ctx, kind="ticker", value=sym)
            if err is not None:
                raise NoMatch(f"{err} {shape.GAP_COUNTED_TICKER}" if counted else str(err))
            raise NoMatch(
                f"Eidolum has no calls on '{sym}'. Check the symbol."
                + await _near_stocks(ctx, ticker, sym)
                + (f" {shape.GAP_COUNTED_TICKER}" if counted else "")
            )
        out = shape.check_call(
            profile, sym, on_ticker, track, sectors, consensus, direction, today(),
            other_matches,
        )
        if read_as:
            out["read_as"] = read_as
        # The quoted call is likely newer than anything Eidolum has from this
        # source on this stock: note who, which stock and which way, so the
        # call gets collected and checked by Eidolum's own sources.
        if shape.quoted_call_missing(on_ticker, today()) and await _note_gap(
            ctx, kind="call", forecaster_id=int(fid), ticker=sym, direction=direction
        ):
            out["gap_counted"] = shape.GAP_COUNTED_CALL
        return await _finish(ctx, out, per_call_links=True)

    @mcp.tool(
        name="eidolum_video_check",
        title="Check a YouTube video's stock calls",
        annotations=read_only("Check a YouTube video's stock calls"),
        meta=CARD_META,
    )
    async def video_check(
        url: Annotated[
            str,
            Field(
                min_length=11,
                max_length=500,
                description="The YouTube video link as the user gave it (youtube.com/watch?v=..., "
                "youtu.be/..., /shorts/...) or the 11-character video id.",
            ),
        ],
        ctx: Context,
    ) -> dict[str, Any]:
        """Paste a YouTube video: which stock calls were made in it, and how each one turned out.

        Use this when the user shares a YouTube link or asks "was this
        video right?", "what did he call in this video?", "should I listen
        to this YouTuber?". Returns every call Eidolum could check in that
        video (stock, up or down, date, right / close / wrong or still
        open) and the person's overall record with return vs the S&P 500.
        A video Eidolum has not checked yet gets a plain "not checked yet"
        answer.
        """
        vid = shape.youtube_video_id(url)
        if vid is None:
            raise BadInput(
                # The shape without a scheme: answers carry no outside links.
                "That is not a YouTube video link. Pass a link of the form "
                "youtube.com/watch?v=... or youtu.be/..."
            )
        client = _client(ctx)
        body, summary = await asyncio.gather(
            # save=0: the plug-in only reads (readOnlyHint). An API without the
            # switch ignores it and still saves; the answer then says so.
            _get(ctx, "/api/simple/video-check", {"url": vid, "save": "0"}),
            _optional(client, "/api/activity/scored-summary", {"days": 7}),
        )
        fresh = [f for f in shape.freshness(summary, today()) if f.get("source") == "YouTube"]
        status = body.get("status") if isinstance(body, dict) else None
        if status == "not_tracked":
            return await _finish(ctx, shape.video_not_tracked(vid, fresh, body.get("requested") is True))
        if status == "bad_link":
            raise BadInput("Eidolum could not read that video link. Check it and try again.")
        if status != "found":
            raise ToolError("Eidolum could not check this video right now. Try again in a minute.")
        fid = (body.get("expert") or {}).get("id") if isinstance(body.get("expert"), dict) else None
        profile = track = None
        if isinstance(fid, int):
            profile, track = await asyncio.gather(
                _optional(client, f"/api/forecaster/{fid}", {"limit": 1, "page": 1}),
                _optional(client, f"/api/forecaster/{fid}/track-record"),
            )
        return await _finish(ctx, shape.video_check(body, profile, track, today(), fresh), per_call_links=True)

    async def _near_stocks(ctx: Context, typed: str, sym: str | None) -> str:
        """G3, unknown symbol: up to 3 symbols from the site's own stock search
        whose symbol starts with, or whose name contains, what was typed.
        Named as other symbols, never as the one asked for."""
        try:
            rows = await _client(ctx).get("/api/tickers/search", {"q": " ".join(typed.split())[:40]})
        except EidolumAPIError:
            return ""
        near = shape.near_stocks(rows, sym)
        if not near:
            return ""
        return " Other symbols with a similar symbol or name: " + "; ".join(near) + "."

    async def _tracked_on(ctx: Context, sym: str | None) -> str:
        """G3, person + stock: when the person is not found, who Eidolum does
        track on that stock (the best records on it, names only)."""
        if not sym:
            return ""
        try:
            body, _used = await _consensus(_client(ctx), sym)
        except EidolumAPIError:
            return ""
        if not isinstance(body, dict):
            return ""
        ranked = shape.ticker_calls(body, 25, include_open=False).get(
            "most_accurate_on_this_ticker"
        ) or []
        # GR8: Wall St names only until YouTube / X call dates are fixed (PR
        # 151, the same switch as the weekly window); then each is labelled.
        every = shape.window_all_sources()
        names = [
            shape._name_firm(f.get("name"), f.get("firm"))
            + (f" ({f['source']})" if every and f.get("source") else "")
            for f in ranked
            if isinstance(f, dict) and f.get("name") and (every or f.get("source") == "Wall St")
        ][:3]
        if not names:
            return ""
        who = "the best checked records" if every else "the best Wall St records"
        return (
            f" On {sym}, {who} belong to: {'; '.join(names)} "
            f"(eidolum_ticker_calls has their records)."
        )

    async def _resolve(
        ctx: Context, key: str
    ) -> tuple[int, dict[str, Any] | None, list[dict[str, Any]]] | None:
        """Name or id -> (id, search row or None, other matches). None if no match."""
        found, _near = await _resolve_or_near(ctx, key)
        return found

    async def _resolve_or_near(
        ctx: Context, key: str
    ) -> tuple[tuple[int, dict[str, Any] | None, list[dict[str, Any]]] | None, list[dict[str, Any]]]:
        """_resolve, plus up to 3 near names when nobody has that name (G3).
        A row that lacks a typed word is a different person ('Mark Tilbury'
        found 'Mark Lear'): it is never the answer, only a near name."""
        key = key.strip()
        if key.isdigit():
            return (int(key), None, []), []
        typed = key
        rows, key = await _find(ctx, key, 5)
        matches = [
            r for r in rows
            if isinstance(r.get("id"), int)
            and (shape.has_all_words(typed, r) or shape.has_all_words(key, r))
        ]
        if not matches:
            # A well-known name on Eidolum's own list: we know who was meant,
            # so no near names at all (GR6).
            if candidates.match(typed) is not None:
                return None, []
            if not rows:  # a second, looser look only to name near names
                rows, _ = await _find(ctx, typed, 10, loose=True)
            return None, shape.near_names(typed, rows)
        chosen = _pick_match(key, matches)
        # Insider-filing records are left out of "did you mean" too, as in
        # search, unless the name is exactly what was typed.
        close = [
            m
            for m in shape.close_name_matches(key, matches)
            if m is not chosen and (not shape.is_filing_entity(m) or shape._name_rank(key, m) == 0)
        ]
        others = [
            {k: v for k, v in shape.search_row(m).items() if k in ("id", "name", "source", "firm", "scored_calls")}
            for m in close
        ][:4]
        return (chosen["id"], chosen, others), []

    @mcp.tool(
        name="eidolum_watchlist",
        title="What happened with the forecasters I follow?",
        annotations=read_only("What happened with the forecasters I follow?"),
        meta=CARD_META,
    )
    async def watchlist(
        forecasters: Annotated[
            list[Annotated[str, Field(min_length=1, max_length=120)]],
            Field(
                min_length=1,
                max_length=40,
                description="The forecasters the user follows: names ('Dan Ives', 'Goldman Sachs', "
                "'Meet Kevin') or Eidolum ids. The first 10 are checked. Eidolum keeps no list, "
                "so pass them each time (remember them from earlier in the conversation).",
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
            raise BadInput("Pass at least one forecaster name or id.")
        keys, left_out = keys[:WATCHLIST_MAX], keys[WATCHLIST_MAX:]
        client = _client(ctx)

        nears: dict[str, list[dict[str, Any]]] = {}

        async def one(key: str) -> dict[str, Any] | None:
            found, near = await _resolve_or_near(ctx, key)
            if found is None:
                if near:
                    nears[key] = near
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
        # Two spellings of one forecaster ('UBS' and its id) are one row.
        entries, seen = [], set()
        for r in results:
            fid = (r or {}).get("who", {}).get("id")
            if r is not None and fid not in seen:
                seen.add(fid)
                entries.append(r)
        not_found = [k for k, r in zip(keys, results) if r is None]
        if not entries:
            raise NoMatch(
                "None of these names match a forecaster in Eidolum."
                + ("".join(_near_text(k, nears[k]) for k in not_found if k in nears)
                   or f" {shape.NO_ONE}")
            )
        out = shape.watchlist(entries, not_found, days, summary, today())
        if nears:
            # G3: a name with no exact match names its near names, as names only.
            out["near_names"] = {k: v for k, v in nears.items()}
            out["summary"] += "".join(_near_text(k, v) for k, v in nears.items())
        if left_out:
            out["not_checked"] = left_out
            out["summary"] += (
                f" Only the first {WATCHLIST_MAX} names were checked; ask again for: "
                + ", ".join(left_out) + "."
            )
        return await _finish(ctx, out, more="For every row, ask about fewer forecasters or a shorter period.")

    @mcp.tool(
        name="eidolum_compare",
        title="Compare two forecasters",
        annotations=read_only("Compare two forecasters"),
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

        Use for "Goldman vs Morgan Stanley", "is Dan Ives better than Morgan
        Stanley on tech", "which of these two YouTubers should I listen to".
        Returns, for each side, accuracy, the 13-week return of their up calls
        vs the S&P 500 and the always-up comparison (only for the sector when
        one is given), a head-to-head on the stocks both of them called, and
        who leads on each measure (or "about even" / "too few calls").
        """
        sector_name = sector_note = None
        if sector and sector.strip():
            sector_name = shape.normalize_sector(sector)
            if sector_name is None:
                raise BadInput(
                    f"Unknown sector '{sector.strip()}'. Use one of: "
                    + ", ".join(shape.SECTORS)
                    + "."
                )
            sector_note = shape.sector_scope_note(sector, sector_name)

        both = await asyncio.gather(_resolve_or_near(ctx, first), _resolve_or_near(ctx, second))
        found = [f for f, _ in both]
        for key, (f, near) in zip((first, second), both):
            if f is None:
                raise NoMatch(
                    f"Eidolum has no forecaster matching '{key.strip()}'."
                    + _near_text(key, near)
                    + _miss_text(_name_miss(key.strip()))
                )
        (ida, _, oth_a), (idb, _, oth_b) = found  # type: ignore[misc]
        if ida == idb:
            raise BadInput(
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
        for key, prof in ((first, pa), (second, pb)):
            # A number is taken as an id without a search, so this is where an
            # id that does not exist shows up.
            if (prof is None or prof.get("id") is None) and key.strip().isdigit():
                raise NoMatch(
                    f"No forecaster with id {key.strip()}. Use eidolum_search_forecasters "
                    "to find the right id."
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
        return await _finish(ctx,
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
        name="eidolum_source_showdown",
        title="Wall St vs YouTube vs X",
        annotations=read_only("Wall St vs YouTube vs X"),
        meta=CARD_META,
    )
    async def source_showdown(
        ctx: Context,
        period: Annotated[
            Literal["last_12_months", "last_2_years", "all_time"],
            Field(description="Which calls to count, by the date they were checked."),
        ] = "last_2_years",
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
        """Who is right more often: Wall Street analysts, YouTubers or X accounts? The same yardsticks side by side.

        Use for "are YouTubers better than Wall Street?", "should I trust
        finfluencers or analysts?", "which source is best on tech stocks?".
        Returns, per source: accuracy over checked calls, how up calls did
        against the S&P 500 over 13 weeks (average and middle call), how
        often calls went the stated way vs always saying up, and how many
        forecasters beat the S&P 500 on average; plus which source leads on
        each measure (or "about even").
        """
        sector_name = sector_note = None
        if sector and sector.strip():
            sector_name = shape.normalize_sector(sector)
            if sector_name is None:
                raise BadInput(
                    f"Unknown sector '{sector.strip()}'. Use one of: "
                    + ", ".join(shape.SECTORS)
                    + "."
                )
            sector_note = shape.sector_scope_note(sector, sector_name)
        client = _client(ctx)

        async def _board() -> Any:
            try:
                return await client.get(
                    "/api/sources/showdown",
                    {"period": shape.SHOWDOWN_PERIODS[period], "sector": sector_name},
                )
            except NotFound as e:
                raise ToolError("Eidolum's server does not offer this yet. Try again later.") from e
            except EidolumAPIError as e:
                raise ToolError(str(e)) from e

        body, summary = await asyncio.gather(
            _board(), _optional(client, "/api/activity/scored-summary", {"days": 7})
        )
        if not isinstance(body, dict) or not isinstance(body.get("sources"), dict):
            raise ToolError("Eidolum returned an unexpected response.")
        return await _finish(ctx,
            shape.source_showdown(
                body, period, sector_name, sector_note, shape.freshness(summary, today())
            )
        )

    @mcp.tool(
        name="eidolum_verify_call",
        title="Has this call changed since it was sealed?",
        annotations=read_only("Has this call changed since it was sealed?"),
        meta=CARD_META,
    )
    async def verify_call(
        ctx: Context,
        call_id: Annotated[
            int | None,
            Field(
                ge=1,
                le=999_999_999_999,
                description="The call's number: the digits at the end of an Eidolum call link, "
                "e.g. 781573 for https://www.eidolum.com/prediction/781573. Give this or call_url, "
                "not both.",
            ),
        ] = None,
        call_url: Annotated[
            str | None,
            Field(
                max_length=200,
                description="The Eidolum call link itself, e.g. "
                "'https://www.eidolum.com/prediction/781573' (a check page link "
                "/record/check/781573 works too). Give this or call_id, not both.",
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Has a call on Eidolum changed since it was sealed? Its seal on the public record.

        Use when the user doubts a call Eidolum lists or asks how to check it
        ("was this call edited later?", "is this call real?", "can I trust
        that this call was really made then?").
        Every Eidolum call row carries an eidolum_url ending in the call's
        number: pass that number or the link. Returns who made the call, the
        stock, the direction, the call and check dates and the result; the
        seal as one phrase (seal) and as fields (seal_status, sealed_on,
        sealed_before_check_day); the seal group and the call's fingerprint;
        and how to check the seal yourself. A seal shows the stored call has
        not changed since the seal; it does not show the call was right, or
        that its date is right, and for a call made before Dec 9, 2026 it says
        nothing about the time before its seal.
        """
        if call_id is None and not (call_url or "").strip():
            raise BadInput(
                "Pass the call's number (call_id, e.g. 781573) or its Eidolum link "
                "(call_url, e.g. https://www.eidolum.com/prediction/781573)."
            )
        pid = proof.parse_call_ref(call_id, call_url)
        if pid is None:
            raise BadInput(
                "That is not an Eidolum call link or number. Pass one of them, e.g. "
                "https://www.eidolum.com/prediction/781573 or 781573; if both are given they "
                "must be the same call."
            )
        client = _client(ctx)
        no_call = (
            f"Eidolum has no call number {pid}. Check the number at the end of the call's "
            "eidolum.com link."
        )

        async def _check() -> Any:
            try:
                return await client.get(f"/api/record/check/{pid}")
            except NotFound as e:
                raise NoMatch(no_call) from e
            except EidolumAPIError as e:
                raise ToolError(
                    f"Eidolum's sealed record could not be read right now. {e}"
                ) from e

        body, labels = await asyncio.gather(
            _check(),
            _within(client.get("/api/record/labels", {"ids": str(pid)})),
        )
        status = body.get("status") if isinstance(body, dict) else None
        if status == "unknown":
            raise NoMatch(no_call)
        if status not in ("locked", "changed", "deleted", "not_yet"):
            raise ToolError("Eidolum's sealed record is unavailable right now. Try again later.")
        verified = labels.get("verified_at") if isinstance(labels, dict) else None
        return await _finish(ctx, proof.verify_call(pid, body, verified), seals=False, dates=False)

    @mcp.tool(
        name="eidolum_overview",
        title="What Eidolum tracks and how it scores",
        annotations=read_only("What Eidolum tracks and how it scores"),
        meta=CARD_META,
    )
    async def overview(ctx: Context) -> dict[str, Any]:
        """What does Eidolum track, how does it check and seal calls, and how reliable is its data?

        Call this to explain the numbers the other tools return, to see what
        date each source (Wall St, YouTube, X) is updated through, or when the
        user asks how Eidolum works or how far to trust it. Returns how much
        is tracked, `method` (what a call is, right / close / wrong, the
        proven-record rule, how calls are sealed, the measured error rate of
        the step that decides what counts as a call, and known limits, each
        with a date) and `sealed_record` (how many calls are sealed, since
        when, and how many were corrected after).
        """
        stats, summary, status = await asyncio.gather(
            _get(ctx, "/api/homepage-stats"),
            _optional(_client(ctx), "/api/activity/scored-summary", {"days": 7}),
            _within(_optional(_client(ctx), "/api/record/status")),
        )
        out = shape.overview(stats if isinstance(stats, dict) else {}, summary, today())
        out["method"] = proof.method(out.get("data_freshness"))
        sealed = proof.sealed_record(status)
        if sealed:
            out["sealed_record"] = sealed
        return await _finish(ctx, out)

    @mcp.resource(
        "eidolum://method",
        name="eidolum_method",
        title="How Eidolum checks stock calls",
        description="Eidolum's method as Markdown: what a call is, how it is checked, the proven-record "
        "rule, how calls are sealed, the measured error rate and known limits. The same content as "
        "the method block of eidolum_overview.",
        mime_type="text/markdown",
    )
    def method_resource() -> str:
        return proof.method_markdown()

    tool_names.update(t.name for t in mcp._tool_manager.list_tools())
    return mcp


def _pick_match(key: str, matches: list[dict[str, Any]]) -> dict[str, Any]:
    """Exact name first, then a name that starts with what was typed
    ('Goldman' -> 'Goldman Sachs' over 'Ken Goldman'), then the match with
    the most scored calls (the API lists those first)."""
    k = shape._plain_name(key)
    # A forecaster before a filing entity of the same name, API order otherwise.
    rows = sorted(matches, key=shape.is_filing_entity)
    names = [(shape._plain_name(m.get("name") or ""), m) for m in rows]
    for n, m in names:
        if n == k or n.replace(" ", "") == k.replace(" ", ""):
            return m
    for n, m in names:
        if n.startswith(k + " "):
            return m
    return rows[0]


async def _consensus(client: EidolumClient, sym: str) -> tuple[Any, str]:
    """(stock page, the spelling it was found under). (None, sym) when Eidolum
    does not know the symbol under any spelling."""
    body, used = None, sym
    for candidate in _ticker_candidates(sym):
        try:
            # A deep list; the API applies its own minimum (10 calls on the
            # stock, 5 when few reach 10) and says which in top_min_used.
            found = await client.get(
                f"/api/asset/{candidate}/consensus", {"top_limit": 25}
            )
        except NotFound:
            continue
        # The page says which spelling the calls are stored under.
        stored = found.get("ticker") if isinstance(found, dict) else None
        stored = stored.upper() if isinstance(stored, str) and stored else candidate
        if body is None:
            body, used = found, stored
        # A known symbol with no calls: another spelling may hold them.
        if isinstance(found, dict) and found.get("total_predictions") != 0:
            body, used = found, stored
            break
    return body, used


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
