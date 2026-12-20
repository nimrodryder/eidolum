"""The plug-in's own first page: "try it here" (Part H, 2026-12-20).

A visitor to the connector's address is usually an investor, not a developer.
The page shows a real answer with no typing (example 1, from a cache), checks
the visitor's own stocks with one short input, then shows the shortest road
to adding the plug-in to Claude.

One code path, one renderer:
- POST /try runs the plug-in's own eidolum_portfolio_check tool through an
  in-process MCP client, so the answer obeys exactly the tool's rules.
- The page draws it with the same card as the AI apps show (card.py, served
  at /card): the page plays the host side of MCP Apps for that card.

Guards (a public box is a free door): symbols in the request body only,
never in the web address (the host logs every address line for 90 days); (the tool's own symbol
check, 1 to MAX_SYMBOLS), a rate limit of its own, answers cached per symbol
set, no CORS, noindex on /try, no request to any other host, nothing stored
about the visitor. The symbols typed are not logged and not counted.

Counting: six closed-list events through the anonymous usage ping (tool
"page"): page, try_example, try_own, add_claude, add_after_try, copy_question.
Numbers only.
"page" includes bots, so it is an upper bound.

Environment:
  EIDOLUM_TRY_RATE_PER_MINUTE  checks one address may run per minute (20)
  EIDOLUM_TRY_RATE_CEILING     checks the whole page takes per minute (60)
  EIDOLUM_TRY_WARM             refresh the examples hourly (on; tests: off)
  EIDOLUM_CHATGPT_ON           show the ChatGPT block (off until accepted)
"""

from __future__ import annotations

import asyncio
import contextlib
import html
import json
import os
import re
import time
from collections.abc import AsyncIterator, Callable
from typing import Any
from urllib.parse import quote

from mcp import Client

from . import __version__, hosting, shape, usage
from .client import EidolumClient
from .starters import STARTERS

# Three fixed sets from G0 (HIT_RATE_2026-12-20.md): each stock had a solid
# record on 2026-12-20. Not PLTR or BRK.B (thin).
EXAMPLES: tuple[tuple[str, ...], ...] = (
    ("NVDA", "AAPL", "MSFT"),
    ("TSLA", "AMZN", "META"),
    ("JPM", "LLY", "XOM"),
)
MAX_SYMBOLS = 10
ANSWER_SECONDS = 300
EXAMPLE_REFRESH_SECONDS = 3600
ANSWER_CACHE_SIZE = 500

DEFAULT_TRY_RATE = 20
# The page's share of the API: the site key spreads reads over 20 path
# buckets of 60 stock pages a minute each (backend/rate_limit.py,
# routers/assets.py), about 1,200 a minute, shared with the site and the
# plug-in's own calls. 60 checks of at most 10 symbols = 600 reads, half of
# that budget at worst; stock pages are cached 5 minutes, so less in practice.
DEFAULT_TRY_CEILING = 60
# Page views counted per address / for the service per minute. Past these the
# page is still served; it is just not counted (a bot cannot flood the API).
PAGE_COUNT_PER_ADDRESS = 10
PAGE_COUNT_CEILING = 300

EVENTS = ("page", "try_example", "try_own", "add_claude", "add_after_try", "copy_question")
# add_after_try (Part I5): "Copy" of the address pressed after a check on the
# same page view. The page keeps that one yes/no in memory only; it is gone
# on reload and never tied to anything.
BROWSER_EVENTS = ("add_claude", "add_after_try", "copy_question")

BAD_INPUT = (
    "Type stock symbols only, like NVDA or AAPL. Company names, links and other "
    "text are not sent."
)
TOO_MANY_SYMBOLS = f"Up to {MAX_SYMBOLS} symbols at a time."
NO_SYMBOLS = "Type one or more stock symbols, like NVDA AAPL."
FUND_NOTE = (
    "Index funds have no forecasters of their own, so there is nothing to check here. "
    "Try the single stocks inside them, like NVDA or AAPL."
)
NO_SCRIPT_HTML = (
    "<!doctype html><html lang=\"en\"><meta charset=\"utf-8\">"
    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
    "<title>Eidolum</title><body style=\"font-family:system-ui,sans-serif;max-width:640px;"
    "margin:40px auto;padding:0 16px;line-height:1.55\"><p>This page draws the answer with "
    "JavaScript, which is off in this browser. Turn it on and try again, or add Eidolum to "
    "Claude and ask there.</p><p><a href=\"/\">Back</a></p></body></html>"
)
TOO_MANY_CHECKS = "Too many checks from your address. Try again in {s} seconds."
BUSY = "The page is busy. Try again in {s} seconds."
FAILED = "Eidolum could not answer just now. Try again in a minute."

_SPLIT = re.compile(r"[\s,;]+")


class TryInputError(ValueError):
    pass


def parse_symbols(raw: str | None) -> list[str]:
    """Symbols from the box, each through the tool's own symbol check
    (server._symbol). Anything that is not a symbol refuses the whole input:
    names, links and free text are never sent on."""
    from .server import _symbol  # the tool's own validator

    parts = [p for p in _SPLIT.split((raw or "")[:400]) if p]
    if not parts:
        raise TryInputError(NO_SYMBOLS)
    out: list[str] = []
    for p in parts:
        sym = _symbol(p)
        if sym is None:
            raise TryInputError(BAD_INPUT)
        if sym not in out:
            out.append(sym)
    if len(out) > MAX_SYMBOLS:
        raise TryInputError(TOO_MANY_SYMBOLS)
    return out


def _payload(symbols: list[str], result: Any) -> dict[str, Any]:
    """What /try returns: the tool result in the shape a card expects
    (ui/notifications/tool-result params), plus a plain note when every
    holding is an index fund (G0: a fund gets one line, not an empty card)."""
    out: dict[str, Any] = {"symbols": symbols}
    if result.is_error:
        text = ""
        for c in result.content or []:
            if getattr(c, "type", None) == "text":
                text = c.text
                break
        out["result"] = {"isError": True, "content": [{"type": "text", "text": text or FAILED}]}
        return out
    out["result"] = {"isError": False, "structuredContent": result.structured_content}
    if all(s in shape.INDEX_FUNDS for s in symbols):
        out["note"] = FUND_NOTE
    return out


class TryService:
    """Runs the portfolio check for the page and keeps two caches: answers per
    symbol set (ANSWER_SECONDS) and the three examples (refreshed hourly)."""

    def __init__(
        self,
        client_factory: Callable[[], EidolumClient],
        *,
        examples: tuple[tuple[str, ...], ...] = EXAMPLES,
        answer_seconds: float = ANSWER_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ):
        from .server import build_server

        # No pings and no gap notes from the page's checks: the symbols a
        # visitor types are never sent anywhere but the API read itself.
        self.server = build_server(
            client_factory=client_factory, mode="hosted", report_usage=False, close_client=False
        )
        self.examples_wanted = examples
        self.examples: list[dict[str, Any] | None] = [None] * len(examples)
        self.answer_seconds = answer_seconds
        self.clock = clock
        self._answers: dict[tuple[str, ...], tuple[float, dict[str, Any]]] = {}
        self._client: Client | None = None
        self.api_checks = 0  # tool runs (not cache hits), for tests and the PR

    async def _call(self, symbols: list[str]) -> Any:
        args = {"tickers": symbols}
        if self._client is not None:
            return await self._client.call_tool("eidolum_portfolio_check", args)
        async with Client(self.server) as c:
            return await c.call_tool("eidolum_portfolio_check", args)

    async def check(self, symbols: list[str], use_cache: bool = True) -> dict[str, Any]:
        key = tuple(sorted(symbols))
        now = self.clock()
        if use_cache:
            hit = self._answers.get(key)
            if hit and hit[0] > now:
                return hit[1]
        self.api_checks += 1
        payload = _payload(symbols, await self._call(symbols))
        if not payload["result"]["isError"]:
            if len(self._answers) >= ANSWER_CACHE_SIZE:
                self._answers = {k: v for k, v in self._answers.items() if v[0] > now}
                if len(self._answers) >= ANSWER_CACHE_SIZE:
                    self._answers.clear()
            self._answers[key] = (now + self.answer_seconds, payload)
        return payload

    async def refresh_examples(self) -> None:
        """Fetch each example again; keep the old answer when one fails."""
        for i, syms in enumerate(self.examples_wanted):
            with contextlib.suppress(Exception):
                p = await self.check(list(syms), use_cache=False)
                if not p["result"]["isError"]:
                    self.examples[i] = p

    def example(self, n: int) -> dict[str, Any] | None:
        if 0 <= n < len(self.examples):
            return self.examples[n]
        return None

    async def _warm_loop(self) -> None:
        while True:
            await self.refresh_examples()
            await asyncio.sleep(EXAMPLE_REFRESH_SECONDS)

    @contextlib.asynccontextmanager
    async def running(self, warm: bool | None = None) -> AsyncIterator[None]:
        """Keep one in-process client open for the app's life, and refresh the
        examples in the background (EIDOLUM_TRY_WARM, default on)."""
        warm = warm_on() if warm is None else warm
        async with Client(self.server) as c:
            self._client = c
            task = asyncio.create_task(self._warm_loop()) if warm else None
            try:
                yield
            finally:
                if task:
                    task.cancel()
                    with contextlib.suppress(BaseException):
                        await task
                self._client = None


def _flag(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() in {"on", "1", "true", "yes"}


def warm_on() -> bool:
    return _flag("EIDOLUM_TRY_WARM", "on")


def chatgpt_on() -> bool:
    return _flag("EIDOLUM_CHATGPT_ON", "off")


def try_limit() -> hosting.RateLimit:
    return hosting.RateLimit(
        per_minute=hosting._int_env("EIDOLUM_TRY_RATE_PER_MINUTE", DEFAULT_TRY_RATE),
        ceiling=hosting._int_env("EIDOLUM_TRY_RATE_CEILING", DEFAULT_TRY_CEILING),
    )


def page_count_limit() -> hosting.RateLimit:
    return hosting.RateLimit(per_minute=PAGE_COUNT_PER_ADDRESS, ceiling=PAGE_COUNT_CEILING)


# ── the page ─────────────────────────────────────────────────────────────────

LOGO_E = "M0 0H56V40.95H43.2V229.05H56V270H0ZM328.15 0H272.15V40.95H284.95V229.05H272.15V270H328.15ZM91.2 240V30H238.8V70.95H134.4V111.15H193.95V152.1H134.4V198.75H244.95V240Z"


def _logo_svg() -> str:
    from .card import CARD_HTML

    word = re.search(r'var LOGO_WORD = "([^"]+)"', CARD_HTML)
    word_path = f'<path d="{word.group(1)}" fill="currentColor"/>' if word else ""
    return (
        '<svg class="logo" viewBox="117 188.5 790 135" role="img" aria-label="Eidolum">'
        '<g transform="translate(-2.64 0)"><g transform="translate(119.61 188.5) scale(0.5)">'
        f'<path d="{LOGO_E}" fill="currentColor"/></g>{word_path}</g></svg>'
    )


FAVICON = "data:image/svg+xml," + quote(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-20 -49 368 368">'
    '<rect x="-20" y="-49" width="368" height="368" fill="#fff"/>'
    f'<path d="{LOGO_E}" fill="#212121"/></svg>'
)

PAGE_CSP = (
    "default-src 'self'; img-src 'self' data:; font-src 'self' data:; frame-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"
)
CARD_CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "font-src data:; img-src data:; frame-ancestors 'self'; base-uri 'none'"
)


# The "Add it to Claude" steps follow Anthropic's help article 11175166, read
# 2026-12-20: the connectors page is claude.ai/customize/connectors; "+ Add",
# "Add custom connector", the address, "Continue", check the name, sign-in
# method "No sign-in", "Add". Free plans: one custom connector.
def page_html(
    mcp_url: str,
    example: dict[str, Any] | None,
    *,
    links_on: bool,
    chatgpt: bool,
) -> str:
    e = html.escape
    chips = ""
    answer = ""
    data = ""
    if example is not None:
        chips = (
            '<div class="chips" role="group" aria-labelledby="chips-label">'
            '<span id="chips-label" class="muted">Or tap an example:</span>'
            + "".join(
                f'<button type="button" class="chip" data-n="{i}">{e(" ".join(s))}</button>'
                for i, s in enumerate(EXAMPLES)
            )
            + "</div>"
        )
        label = "Example: " + " ".join(example["symbols"])
        answer = (
            '<section id="answer" aria-labelledby="answer-label">'
            f'<p id="answer-label" class="label">{e(label)}</p>'
            '<iframe id="card" src="/card" sandbox="allow-scripts" title="Eidolum answer"></iframe>'
            '<p id="note" class="note" hidden></p></section>'
        )
        # A JSON data block, never run: </ cannot end the element early.
        data = (
            '<script type="application/json" id="example">'
            + json.dumps(example, separators=(",", ":")).replace("</", "<\\/")
            + "</script>"
        )
    else:
        answer = (
            '<section id="answer" aria-labelledby="answer-label" hidden>'
            '<p id="answer-label" class="label"></p>'
            '<iframe id="card" src="/card" sandbox="allow-scripts" title="Eidolum answer"></iframe>'
            '<p id="note" class="note" hidden></p></section>'
        )
    chatgpt_block = (
        '<h3>ChatGPT</h3><p>Find Eidolum in ChatGPT&rsquo;s app directory and add it.</p>'
        if chatgpt else ""
    )
    terms = '<a href="https://www.eidolum.com/terms">Terms</a>' if links_on else ""
    site = '<a href="https://www.eidolum.com">eidolum.com</a>' if links_on else ""
    asks = "".join(
        '<li><p class="q">&ldquo;' + e(q) + '&rdquo;</p><div class="qa">'
        f'<button type="button" class="btn2 copyq" data-q="{e(q, quote=True)}">Copy</button>'
        f'<a class="btn2 open" href="claude://claude.ai/new?q={quote(q)}">Open in Claude</a>'
        "</div></li>"
        for q in STARTERS
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Eidolum: see who has been right about your stocks</title>
<meta name="description" content="Free, no sign-up. Type your stocks and see which Wall St analysts have been right about them, with checked track records.">
<meta name="color-scheme" content="light dark">
<link rel="icon" href="{FAVICON}">
<link rel="stylesheet" href="/try-fonts.css">
<link rel="stylesheet" href="/try.css">
</head>
<body data-links="{'on' if links_on else 'off'}">
<header class="top">{_logo_svg()}</header>
<main>
<h1>See who has been right about your stocks.</h1>
<p class="sub">Free, no sign-up. For each of your single US stocks: the Wall St analysts with the best checked record on it, and what they said last.</p>
<form id="box" action="/try" method="post" role="search" novalidate>
<label for="tickers">Your stocks</label>
<div class="field"><input id="tickers" name="tickers" type="text" inputmode="text" placeholder="e.g. NVDA TSLA AAPL" autocomplete="off" autocapitalize="characters" autocorrect="off" spellcheck="false" enterkeyhint="go" maxlength="120" aria-describedby="msg"><button id="go" type="submit" class="btn">Check</button></div>
<p id="msg" class="msg" role="status" aria-live="polite"></p>
</form>
{chips}
{answer}
<section id="add" aria-labelledby="add-h">
<h2 id="add-h">Add it to Claude</h2>
<p>Then ask Claude about any stock, analyst or finance YouTuber, in your own words.</p>
<ol class="steps">
<li><p><strong>Copy this address</strong></p><div class="copy"><code id="addr" translate="no">{e(mcp_url)}</code><button type="button" class="btn2" id="copy-addr">Copy</button></div></li>
<li><p>In Claude, open <strong>Customize</strong>, then <strong>Connectors</strong>. Press <strong>+&nbsp;Add</strong>, then <strong>Add custom connector</strong>. Paste the address and press <strong>Continue</strong>. Check that the name reads <strong>Eidolum</strong>, choose <strong>No sign-in</strong>, and press <strong>Add</strong>.</p></li>
<li><p>Start a new chat. If Claude doesn&rsquo;t use Eidolum, press <strong>+</strong> in the chat box, open <strong>Connectors</strong>, and turn Eidolum on.</p></li>
</ol>
<p class="muted small">Add it on the web or in the desktop app; it is then also there in the Claude app on your phone. On Claude&rsquo;s free plan you can add one custom connector. This can be it.</p>
{chatgpt_block}
</section>
<section id="ask" aria-labelledby="ask-h">
<h2 id="ask-h">Then ask</h2>
<ul class="asks">{asks}</ul>
</section>
</main>
<footer>
<p>Connector address: <code translate="no">{e(mcp_url)}</code></p>
<p class="links"><a href="https://github.com/nimrodryder/eidolum/tree/main/mcp">Code on GitHub</a><a href="/privacy">Privacy</a>{terms}{site}<span>Version {e(__version__)}</span></p>
<p>Eidolum reports what was said and what happened. It is not investment advice.</p>
</footer>
{data}
<script src="/try.js" defer></script>
</body></html>"""


TRY_CSS = """
:root{--bg:#fff;--ink:#212121;--muted:#595959;--line:#dedede;--wash:#f4f4f4;color-scheme:light}
@media (prefers-color-scheme:dark){:root{--bg:#171717;--ink:#ebeaeb;--muted:#a2a1a2;--line:#3b3b3b;--wash:#222;color-scheme:dark}}
*{box-sizing:border-box}
[hidden]{display:none!important}
.offscreen{position:fixed;left:-9999px;top:0}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:1.0625rem/1.55 "Overpass",ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}
.top,main,footer{max-width:640px;margin:0 auto;padding:0 20px}
.top{padding-top:16px}
.logo{display:block;height:22px;width:auto;color:var(--ink)}
h1{font-size:2.125rem;line-height:1.05;letter-spacing:-.02em;font-weight:800;margin:20px 0 8px}
@media (min-width:700px){h1{font-size:3rem;margin-top:40px}}
h2{font-size:1.5rem;line-height:1.2;letter-spacing:-.01em;font-weight:800;margin:0 0 8px}
h3{font-size:1.125rem;font-weight:800;margin:20px 0 4px}
p{margin:0 0 8px}
.sub{color:var(--muted);margin-bottom:16px}
.muted{color:var(--muted)}
.small{font-size:.9375rem;line-height:1.45}
label{display:block;font-weight:800;margin-bottom:6px}
.field{display:flex;gap:8px}
input{flex:1;min-width:0;height:48px;padding:0 12px;font:inherit;font-size:1.125rem;color:var(--ink);background:var(--bg);border:1.5px solid var(--ink);border-radius:4px;text-transform:uppercase}
input::placeholder{color:var(--muted);text-transform:none}
.plain{text-transform:none}
fieldset.kind{border:0;padding:0;margin:0 0 16px}
fieldset.kind legend{font-weight:800;margin-bottom:4px;padding:0}
.opt{display:flex;align-items:center;gap:10px;min-height:44px;font-weight:400;margin:0;cursor:pointer}
.opt input{flex:none;width:22px;height:22px;padding:0;margin:0;border:0;accent-color:var(--ink)}
.btn{height:48px;padding:0 20px;font:inherit;font-weight:800;color:var(--bg);background:var(--ink);border:0;border-radius:4px;cursor:pointer}
.btn[disabled]{opacity:.6;cursor:progress}
.btn2{display:inline-flex;align-items:center;justify-content:center;min-height:44px;min-width:44px;padding:0 14px;font:inherit;font-weight:600;color:var(--ink);background:var(--bg);border:1.5px solid var(--ink);border-radius:4px;cursor:pointer;text-decoration:none}
:focus-visible{outline:3px solid var(--ink);outline-offset:2px}
.msg{min-height:1.55em;margin:6px 0 0;font-size:.9375rem}
.chips{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:4px 0 16px}
.chips .muted{font-size:.9375rem;width:100%}
.chip{min-height:44px;padding:0 14px;font:inherit;font-size:.9375rem;font-weight:600;color:var(--ink);background:var(--bg);border:1px solid var(--line);border-radius:22px;cursor:pointer}
.chip[aria-pressed=true]{border-color:var(--ink)}
#answer{margin:0 0 32px}
.label{font-size:.9375rem;color:var(--muted);margin:0 0 6px}
#card{display:block;width:100%;height:420px;border:0;background:transparent}
.note{border:1px solid var(--line);border-radius:6px;padding:16px}
section{padding-top:24px;border-top:1px solid var(--line);margin-top:8px}
#answer{border-top:0;padding-top:0;margin-top:0}
.steps{margin:12px 0 12px;padding-left:1.4em}
.steps li{margin-bottom:14px}
.copy{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.9375rem;background:var(--wash);padding:6px 8px;border-radius:4px;word-break:break-all}
.asks{list-style:none;margin:8px 0 0;padding:0}
.asks li{border-bottom:1px solid var(--line);padding:12px 0}
.q{font-size:1.125rem;line-height:1.4;margin-bottom:8px}
.qa{display:flex;gap:8px;flex-wrap:wrap}
.open{display:none}
@media (hover:hover) and (pointer:fine){.open{display:inline-flex}}
footer{margin-top:32px;padding-top:16px;padding-bottom:32px;border-top:1px solid var(--line);font-size:.9375rem;line-height:1.45;color:var(--muted)}
footer a,main a{color:var(--ink)}
footer a{display:inline-flex;align-items:center;min-height:44px}
.links{display:flex;flex-wrap:wrap;align-items:center;gap:0 20px}
"""

TRY_JS = r"""
(function () {
  "use strict";
  var frame = document.getElementById("card");
  var section = document.getElementById("answer");
  var labelEl = document.getElementById("answer-label");
  var noteEl = document.getElementById("note");
  var form = document.getElementById("box");
  var input = document.getElementById("tickers");
  var go = document.getElementById("go");
  var msg = document.getElementById("msg");
  var linksOn = document.body.getAttribute("data-links") === "on";
  var SITE = "https://www.eidolum.com";
  var dark = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  var ready = false, waiting = null, busy = false;
  var SYMBOL = /^\$?[A-Za-z0-9][A-Za-z0-9.\-\/]{0,14}$/;

  function theme() { return dark && dark.matches ? "dark" : "light"; }
  function send(m) { m.jsonrpc = "2.0"; if (frame.contentWindow) frame.contentWindow.postMessage(m, "*"); }
  function say(text) { msg.textContent = text || ""; }
  // Whether this page view ran a check before "Copy" was pressed (I5). In
  // memory only: not stored in the browser, gone on reload.
  var tried = false;
  function count(e) {
    try { fetch("/try/event?e=" + e, { method: "POST", keepalive: true }); } catch (x) {}
  }

  // The page is the card's host (MCP Apps): answer its handshake, size the
  // frame to the card, open only Eidolum's own links, and nothing else.
  window.addEventListener("message", function (event) {
    if (event.source !== frame.contentWindow) return;
    var m = event.data;
    if (!m || m.jsonrpc !== "2.0") return;
    if (m.method === "ui/initialize") {
      send({ id: m.id, result: {
        protocolVersion: "2026-01-26",
        hostInfo: { name: "eidolum-try", version: "1" },
        hostCapabilities: linksOn ? { openLinks: {} } : { openLinks: false },
        hostContext: { theme: theme(), displayMode: "inline" }
      } });
    } else if (m.method === "ui/notifications/initialized") {
      ready = true;
      if (waiting) { var w = waiting; waiting = null; draw(w); }
    } else if (m.method === "ui/notifications/size-changed") {
      var h = m.params && m.params.height;
      if (typeof h === "number" && h > 0 && h < 20000) frame.style.height = Math.ceil(h) + 2 + "px";
    } else if (m.method === "ui/open-link") {
      var u = m.params && m.params.url;
      // The card's own rule: the site itself or a page under it, nothing else.
      if (linksOn && typeof u === "string" && (u === SITE || u.indexOf(SITE + "/") === 0)) window.open(u, "_blank", "noopener");
      if (m.id !== undefined) send({ id: m.id, result: {} });
    } else if (m.method && m.id !== undefined) {
      send({ id: m.id, error: { code: -32601, message: "Not available on this page." } });
    }
  });
  if (dark && dark.addEventListener) dark.addEventListener("change", function () {
    if (ready) send({ method: "ui/notifications/host-context-changed", params: { theme: theme() } });
  });

  function draw(p) {
    if (!ready) { waiting = p; return; }
    if (p.note) {
      frame.hidden = true;
      noteEl.textContent = p.note;
      noteEl.hidden = false;
      return;
    }
    noteEl.hidden = true;
    frame.hidden = false;
    send({ method: "ui/notifications/tool-result", params: p.result });
  }

  var last = null;
  function show(label, p) {
    last = { label: label, payload: p };
    section.hidden = false;
    labelEl.textContent = label;
    draw(p);
  }
  // After a failed check, put the last answer back (or hide the empty area).
  function restore() { if (last) show(last.label, last.payload); else section.hidden = true; }

  function pending(label) {
    section.hidden = false;
    labelEl.textContent = label;
    noteEl.hidden = true;
    frame.hidden = false;
    if (ready) send({ method: "ui/notifications/tool-input", params: { arguments: {} } });
  }

  function intoView() {
    var r = section.getBoundingClientRect();
    if (r.top < 0 || r.top > window.innerHeight - 120) section.scrollIntoView({ block: "start" });
  }

  function failed(status, body) {
    if (status === 429) {
      var s = (body && body.retry_after) || 60;
      say((body && body.error) || ("Too many checks. Try again in " + s + " seconds."));
    } else if (status === 422) {
      say((body && body.error) || "Type stock symbols only, like NVDA or AAPL.");
    } else {
      say("Eidolum could not answer just now. Try again in a minute.");
    }
  }

  function run(url, label, opts) {
    if (busy) return;
    busy = true;
    go.disabled = true;
    say("Checking\u2026");
    pending(label);
    fetch(url, opts || { headers: { accept: "application/json" } }).then(function (r) {
      return r.json().catch(function () { return null; }).then(function (b) { return { status: r.status, body: b }; });
    }).then(function (x) {
      if (x.status === 200 && x.body && x.body.result) {
        if (opts && opts.tried) tried = true;
        say("");
        show(label, x.body);
        intoView();
      } else {
        failed(x.status, x.body);
        restore();
      }
    }).catch(function () {
      say("Eidolum could not answer just now. Try again in a minute.");
      restore();
    }).then(function () { busy = false; go.disabled = false; });
  }

  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var parts = input.value.split(/[\s,;]+/).filter(Boolean);
    if (!parts.length) { say("Type one or more stock symbols, like NVDA AAPL."); input.focus(); return; }
    if (parts.length > 10) { say("Up to 10 symbols at a time."); return; }
    for (var i = 0; i < parts.length; i++) {
      if (!SYMBOL.test(parts[i])) { say("Type stock symbols only, like NVDA or AAPL. Company names, links and other text are not sent."); return; }
    }
    var syms = parts.map(function (s) { return s.toUpperCase().replace(/^\$/, ""); });
    // The symbols go in the request body, never in the web address (host logs).
    run("/try", "Your stocks: " + syms.join(" "), { method: "POST", tried: true, headers: { accept: "application/json", "content-type": "application/json" }, body: JSON.stringify({ tickers: syms.join(" ") }) });
  });

  [].slice.call(document.querySelectorAll(".chip")).forEach(function (b) {
    b.addEventListener("click", function () {
      [].slice.call(document.querySelectorAll(".chip")).forEach(function (c) { c.setAttribute("aria-pressed", c === b ? "true" : "false"); });
      run("/try/example?n=" + b.getAttribute("data-n"), "Example: " + b.textContent, { tried: true, headers: { accept: "application/json" } });
    });
  });

  function copy(text, button, event) {
    function done() {
      var was = button.textContent;
      button.textContent = "Copied";
      setTimeout(function () { button.textContent = was; }, 2000);
      count(event);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () { fallback(text); done(); });
    } else { fallback(text); done(); }
  }
  function fallback(text) {
    var t = document.createElement("textarea");
    t.value = text; t.setAttribute("readonly", ""); t.className = "offscreen";
    document.body.appendChild(t); t.select();
    try { document.execCommand("copy"); } catch (x) {}
    document.body.removeChild(t);
  }
  var addr = document.getElementById("copy-addr");
  if (addr) addr.addEventListener("click", function () { copy(document.getElementById("addr").textContent, addr, tried ? "add_after_try" : "add_claude"); });
  [].slice.call(document.querySelectorAll(".copyq")).forEach(function (b) {
    b.addEventListener("click", function () { copy(b.getAttribute("data-q"), b, "copy_question"); });
  });
  [].slice.call(document.querySelectorAll(".open")).forEach(function (a) {
    a.addEventListener("click", function () { count("copy_question"); });
  });

  // Example 1 is in the page itself, so the first screen has an answer with
  // no wait for the API.
  var ex = document.getElementById("example");
  if (ex) {
    try { var p = JSON.parse(ex.textContent); show(labelEl.textContent, p); } catch (x) {}
  }
})();
"""


def error_json(message: str, status: int, retry_after: int | None = None) -> tuple[dict[str, Any], int]:
    body: dict[str, Any] = {"error": message}
    if retry_after is not None:
        body["retry_after"] = retry_after
    return body, status


async def count_event(client_factory: Callable[[], EidolumClient], event: str, enabled: bool) -> None:
    """One anonymous ping for a page event (closed list). Sent after the
    answer on an always-on host; never fails the page."""
    if not enabled or event not in EVENTS:
        return
    task = None
    with contextlib.suppress(Exception):
        task = asyncio.create_task(
            client_factory().report_usage("page", "hosted", None, outcome=event, version=__version__)
        )
    if hosting.serverless():
        await usage.settle(task)
    else:
        usage.send_after(task)
