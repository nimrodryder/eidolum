"""The visual scorecard some AI apps show next to the answer (MCP Apps).

Apps that support MCP Apps (Claude, ChatGPT, VS Code and others) load this
page in a sandboxed frame and hand it the same result the assistant gets from
a tool, and the page draws the card that fits that result: a forecaster's
record, a call check, a comparison, a stock, a portfolio, a YouTube video,
calls decided soon, Wall St vs YouTube vs X, the leaderboard, what
top-ranked forecasters are calling now, what was checked lately, a watchlist,
search matches, the overview or one call's seal. Apps that do not support it ignore it; the
tools answer exactly the same either way.

Two kinds of card. A card for something the user named (a forecaster, a
comparison, a watchlist, a search, a video) shows what was asked, whatever
its source. A card that picks names itself (leaderboard, stock, portfolio,
checked lately, decided soon) lists Wall St analysts only; "calls now"
lists every proven record, with its source next to each name.

The page is one self-contained file: no network requests, no external
scripts, fonts or images (the brand font, Overpass, travels inside it as
data; see card_fonts.py). It only draws numbers that already passed the
allowlist in shape.py, and every value is written as text (never as HTML).
Links open through the host app and only if they point to eidolum.com, or
(one button on a video Eidolum has not checked) to the plug-in's own
"ask Eidolum to add it" page.
"""

from __future__ import annotations

from . import __version__
from .card_fonts import FONT_CSS

# The card's address carries the plug-in version. Apps such as Claude keep a
# copy of a card page by its address, so a fixed address kept showing an old
# card (old title, "stocks stocks") after an update. A new version now means a
# new address, which they have to fetch fresh. The old fixed address still
# serves the current card for clients that remember it.
CARD_URI = f"ui://eidolum/scorecard-{__version__}.html"
LEGACY_CARD_URI = "ui://eidolum/scorecard.html"

CARD_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Eidolum scorecard</title>
<style>
/*FONTS*/
:root {
  /* Approved brand (BRAND.md, 2026-12-15): one ink on white paper, no brand
     hue; colour only for a scored result, always with its word. The host's
     own colours win where it passes them. */
  --bg: var(--color-background-primary, #ffffff);
  --ink: var(--color-text-primary, #212121);
  --ink2: var(--color-text-secondary, #5e5e5e);
  --line: var(--color-border-secondary, rgba(33, 33, 33, .14));
  --track: rgba(33, 33, 33, .08);
  --accent: var(--ink);
  --good: #107932; --bad: #c72b2a;
  /* Up/down and the sign of a return are not results: they stay in ink. */
  --up: var(--ink); --down: var(--ink);
  color-scheme: light;
}
:root[data-theme="dark"] {
  --bg: var(--color-background-primary, #171717);
  --ink: var(--color-text-primary, #ebeaeb);
  --ink2: var(--color-text-secondary, #a2a1a2);
  --line: var(--color-border-secondary, #3b3b3b);
  --track: rgba(235, 234, 235, .10);
  --good: #5b9d66; --bad: #dd6d63;
  --up: var(--ink); --down: var(--ink);
  color-scheme: dark;
}
* { box-sizing: border-box; }
html, body { margin: 0; background: transparent; }
body { font: 14px/1.45 "Overpass", var(--font-sans, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif); color: var(--ink); font-variant-numeric: tabular-nums; }
#card { background: var(--bg); border: 1px solid var(--line); border-radius: 12px; padding: 16px; max-width: 560px; overflow-wrap: anywhere; }
#card:empty { display: none; }
/* The [E] Eidolum lockup, in ink (BRAND.md > Logo & Marks). */
.logo { display: block; height: 16px; width: auto; color: var(--ink); margin-bottom: 10px; }
h1 { font-size: 20px; line-height: 1.2; margin: 0; font-weight: 800; overflow-wrap: anywhere; }
.sub { color: var(--ink2); font-size: 13px; margin-top: 2px; }
.hero { display: flex; align-items: baseline; gap: 10px; margin: 14px 0 2px; flex-wrap: wrap; }
.hero b { font-size: 32px; line-height: 1; font-weight: 600; }
.hero span { color: var(--ink2); font-size: 13px; }
.rows { margin-top: 12px; display: grid; gap: 12px; }
.row .top { display: flex; justify-content: space-between; gap: 12px; align-items: baseline; }
.row .name { font-weight: 600; }
.row .val { white-space: nowrap; }
.row .val small { color: var(--ink2); font-size: 12px; }
.row .val b { font-weight: 600; }
.row .val b.up { color: var(--up); } .row .val b.down { color: var(--down); }
.split { color: var(--ink2); font-size: 13px; }
.who-line { color: var(--ink); font-size: 13px; font-weight: 600; margin-top: 6px; }
.new-call { color: var(--ink2); font-size: 13px; padding-left: 12px; }
/* The one verdict a card gives: the record passed the bar. A word with its colour, never colour alone. */
.badge.nope { color: var(--ink2); font-weight: 600; }
.badge.weak { color: var(--bad); }
.verdict { margin-top: 10px; font-size: 13px; }
.verdict .why { color: var(--ink2); }
.badge { color: var(--good); font-size: 12px; font-weight: 700; white-space: nowrap; }
.split span:not(.nb) + span:not(.nb) { margin-left: 10px; }
.split > span { white-space: nowrap; }
.row > .split > span { white-space: nowrap; }
.nb { white-space: nowrap; }
.partial { color: var(--ink2); font-size: 13px; margin-top: 2px; }
.fine { color: var(--ink2); font-size: 12px; margin-top: 12px; }
.lines { margin-top: 8px; display: grid; gap: 6px; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); column-gap: 16px; margin-top: 14px; }
.tile { border-top: 1px solid var(--line); padding: 10px 0 4px; }
.tile .label { color: var(--ink2); font-size: 12px; }
.tile .value { font-size: 20px; font-weight: 600; line-height: 1.2; margin-top: 2px; }
.tile .value.up { color: var(--up); } .tile .value.down { color: var(--down); }
.tile .foot { color: var(--ink2); font-size: 12px; margin-top: 2px; }
.caution { margin-top: 12px; font-size: 13px; color: var(--ink2); }
details.more { margin-top: 0; }
details.more > summary { cursor: pointer; color: var(--ink); font-size: 13px; font-weight: 600; min-height: 44px; display: flex; align-items: center; list-style: none; }
details.more > summary::-webkit-details-marker { display: none; }
details.more > summary::before { content: "+"; display: inline-block; width: 16px; }
details[open].more > summary::before { content: "\2212"; }
details.more > summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.more-rows { display: grid; gap: 12px; }
.more-rows[hidden] { display: none; }
button.more { font: inherit; font-size: 13px; font-weight: 600; color: var(--ink); background: none; border: 0; padding: 0; min-height: 44px; cursor: pointer; text-align: left; }
button.more::before { content: "+"; display: inline-block; width: 16px; }
button.more[aria-expanded="true"]::before { content: "\2212"; }
button.more:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.footer .asof { display: block; margin-bottom: 2px; }
.pending { color: var(--ink2); font-size: 13px; margin-top: 8px; }
.scope { margin-top: 14px; font-size: 12px; color: var(--ink2); }
.lede { margin-top: 8px; font-size: 13px; color: var(--ink); }
.footer { display: grid; justify-items: start; gap: 8px; margin-top: 14px; }
.footer small { color: var(--ink2); font-size: 12px; }
button.link { font: inherit; font-size: 14px; font-weight: 600; color: var(--accent); background: none; border: 1px solid var(--line); border-radius: 8px; padding: 10px 14px; min-height: 44px; cursor: pointer; }
button.name { font: inherit; font-weight: 600; color: var(--ink); background: none; border: 0; padding: 12px 0; margin: -12px 0; text-align: left; cursor: pointer; text-decoration: underline; text-decoration-color: var(--ink2); text-underline-offset: 3px; }
button.ask { font: inherit; font-size: 14px; font-weight: 600; color: var(--ink); background: none; border: 0; padding: 0; min-height: 44px; cursor: pointer; justify-self: start; text-align: left; text-decoration: underline; text-decoration-color: var(--ink2); text-underline-offset: 3px; }
.asks { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 4px; }
.req { margin-top: 10px; }
button.ask:hover { text-decoration-color: var(--ink); }
button.ask[aria-disabled="true"] { color: var(--ink2); cursor: default; }
button.ask:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
button.name:hover { text-decoration-color: var(--ink); }
button.name:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
button.link:hover { border-color: var(--accent); }
button.link:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
table.vs { width: 100%; border-collapse: collapse; margin-top: 12px; table-layout: fixed; }
table.vs th, table.vs td { text-align: left; vertical-align: top; padding: 8px 6px 8px 0; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
table.vs thead th, table.vs thead td { border-top: 0; font-size: 13px; }
table.vs th[scope=row] { color: var(--ink2); font-weight: 400; font-size: 13px; width: 34%; }
table.vs td b { font-size: 18px; font-weight: 600; }
table.vs td small { display: block; color: var(--ink2); font-size: 12px; }
/* A section head: dark rule under the words, like a register. */
h2 { font-size: 14px; font-weight: 800; margin: 18px 0 0; padding-bottom: 6px; border-bottom: 2px solid var(--ink); color: var(--ink); }
/* The record as four aligned columns: right, close, wrong, of N. */
.rec { display: grid; grid-template-columns: repeat(4, auto); justify-content: start; column-gap: 18px; margin-top: 4px; color: var(--ink2); font-size: 13px; }
.rec b { color: var(--ink); font-weight: 600; }
/* One call as a register entry: who and stock, the result word, then fixed fields. */
.entry { border-top: 1px solid var(--line); padding: 10px 0 2px; }
.entry:first-child { border-top: 0; }
.entry .head { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; }
.entry .res { font-size: 18px; font-weight: 800; white-space: nowrap; }
.res.right { color: var(--good); } .res.wrong { color: var(--bad); } .res.close { color: var(--ink); } .res.open { color: var(--ink2); }
.fields { display: flex; flex-wrap: wrap; gap: 4px 20px; margin-top: 4px; }
.fields div { font-size: 13px; }
.fields span { display: block; color: var(--ink2); font-size: 12px; }
.fields b { font-weight: 600; }
.btns { display: flex; gap: 8px; flex-wrap: wrap; }
</style>
</head>
<body>
<main id="card" aria-label="Eidolum record"></main>
<div id="live" role="status" aria-live="polite" style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)"></div>
<script>
(function () {
  "use strict";
  var host = window.parent, card = document.getElementById("card");
  var ready = false, nextId = 2;
  var SITE = "https://www.eidolum.com";

  function post(msg) { msg.jsonrpc = "2.0"; host.postMessage(msg, "*"); }
  var DATE = /(\d{4}-\d{2}(?:-\d{2})?)/;
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) addText(n, String(text));
    return n;
  }
  // Text with every YYYY-MM-DD date kept on one line.
  function addText(n, t) {
    t.split(DATE).forEach(function (part, i) {
      if (!part) return;
      if (i % 2) { var s = document.createElement("span"); s.className = "nb"; s.textContent = day(part); n.appendChild(s); }
      else n.appendChild(document.createTextNode(part));
    });
    return n;
  }
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function day(iso) {
    var m = /^(\d{4})-(\d{2})(?:-(\d{2}))?$/.exec(iso), mo = m ? MONTHS[+m[2] - 1] : null;
    if (!mo) return iso;
    return m[3] ? mo + " " + (+m[3]) + ", " + m[1] : mo + " " + m[1];
  }
  // "right" -> "Right": a result word is capitalised (brand).
  function cap(w) { w = String(w || ""); return w.charAt(0).toUpperCase() + w.slice(1); }
  // A host that says hostCapabilities.openLinks === false (the plug-in's own
  // first page while the site is down) gets no link buttons at all, so no
  // button on the card leads nowhere. Hosts that leave it out keep links.
  var linksOn = true;
  function linkOk(url) { return linksOn && typeof url === "string" && (url === SITE || url.indexOf(SITE + "/") === 0); }
  // The one other address a card may open: the plug-in's own "ask Eidolum
  // to add it" page, with what to add after "#" (nothing is sent on opening).
  var REQUEST = "https://mcp.eidolum.com/request#";
  function requestOk(url) { return linksOn && typeof url === "string" && url.indexOf(REQUEST) === 0 && url.indexOf(" ") < 0; }
  function open(url) { post({ id: nextId++, method: "ui/open-link", params: { url: url } }); }
  // A ticker asks the natural next question in the chat; the user sees it sent as theirs.
  var asking = {};
  function ask(text, done) {
    var id = nextId++;
    asking[id] = done;
    post({ id: id, method: "ui/message", params: { role: "user", content: [{ type: "text", text: text }] } });
  }
  // A chip that asks the next question in the chat, in the user's name; it says so on its face.
  // The button's text is the exact question it posts in the chat, in the user's name.
  var SHOW_ASKS = false;
  function askChip(question) {
    var b = el("button", "ask", "Ask: \u201C" + question + "\u201D");
    b.type = "button";
    function state(text, done) {
      b.textContent = text; b.setAttribute("aria-disabled", done ? "true" : "false");
      var live = document.getElementById("live");
      if (live) live.textContent = text;
      reportSize();
    }
    var q = "\u201C" + question + "\u201D", sent = false;
    b.addEventListener("click", function () {
      if (b.getAttribute("aria-disabled") === "true" || sent) return;
      state("Sending " + q + "\u2026", true);
      var t0 = setTimeout(function () { if (!sent) state("Not confirmed yet. Check the chat for " + q, true); }, 6000);
      var t1 = setTimeout(function () { if (!sent) state("Still not confirmed. If " + q + " is not in the chat, send it again", false); }, 20000);
      ask(question, function (ok) {
        clearTimeout(t0); clearTimeout(t1);
        if (ok) { sent = true; state("\u2713 Asked in the chat: " + q, true); }
        else state("Could not send " + q + ". Try again", false);
      });
    });
    return b;
  }
  function tickerNode(t, rest, question) {
    var w = el("span", "name");
    w.appendChild(el("b", "", t));
    if (rest) w.appendChild(document.createTextNode(rest));
    return w;
  }
  // A name that opens its record on Eidolum when the answer has the link.
  function nameNode(text, url) {
    if (!linkOk(url)) return el("span", "name", text);
    var b = el("button", "name", text);
    b.type = "button";
    b.setAttribute("aria-label", text + ", open on Eidolum");
    b.addEventListener("click", function () { open(url); });
    return b;
  }
  function isNum(x) { return typeof x === "number" && isFinite(x); }
  function pct(x) { return isNum(x) ? x.toFixed(1) + "%" : "n/a"; }
  function signed(x) { return (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x).toFixed(1) + "%"; }
  function signed0(x) { return (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x).toFixed(0) + "%"; }
  // The plain 13-week moves (about 3 months): how much their stocks went, and
  // the S&P 500 over the same days. Null when an older API sent only the gap.
  function plainRet(ret) {
    ret = ret || {};
    var st = ret.avg_13_week_stock_return_pct, sp = ret.avg_13_week_sp500_return_pct;
    return isNum(st) && isNum(sp) ? { stock: st, sp: sp } : null;
  }
  function spSame(p) { return "S&P 500 " + signed(p.sp) + " in the same 3 months"; }
  function fmt(n) { return isNum(n) ? n.toLocaleString("en-US") : "n/a"; }
  // "1 call", "1 result", "1 forecaster": the first plural word goes singular.
  function calls(n, what) { return fmt(n) + " " + (n === 1 ? (/calls/.test(what) ? what.replace("calls", "call") : what.replace(/s\b/, "")) : what); }
  function period(p) { return String(p || "").replace(/_/g, " "); }
  // "Technology stocks", but plain "Crypto".
  function sectorLabel(s) { return /^crypto/i.test(s) ? "Crypto" : s + " stocks"; }
  // A right / close / wrong block whose count is called calls_checked.
  function tally(b) {
    if (!b) return null;
    return { scored_calls: isNum(b.scored_calls) ? b.scored_calls : b.calls_checked,
             accuracy_pct: b.accuracy_pct, right: b.right, close: b.close, wrong: b.wrong };
  }
  // "Dec 9 to Dec 15", or one date when the period is one day.
  function fromTo(a, b) { return b && String(b) !== String(a) ? a + " to " + b : a; }
  // A period never ends after the Wall St data does.
  function endAt(to, d) {
    var w = (d && Array.isArray(d.data_freshness) ? d.data_freshness : []).filter(function (f) { return f && f.source === "Wall St" && f.updated_through; })[0];
    return w && to && String(w.updated_through) < String(to) ? w.updated_through : to;
  }

  function applyContext(ctx) {
    if (!ctx) return;
    if (ctx.theme === "dark" || ctx.theme === "light") document.documentElement.dataset.theme = ctx.theme;
    var vars = ctx.styles && ctx.styles.variables;
    if (vars) Object.keys(vars).forEach(function (k) {
      if (/^--[a-z0-9-]+$/.test(k) && typeof vars[k] === "string") document.documentElement.style.setProperty(k, vars[k]);
    });
  }

  // One record: name on the left, accuracy on the right, the right / close /
  // wrong counts below as four columns. Under 10 calls there is no percentage.
  function row(name, block, note, bare, url) {
    var r = el("div", "row"), top = el("div", "top");
    top.appendChild(nameNode(name, url));
    var n = block && isNum(block.scored_calls) ? block.scored_calls : null;
    var val = el("span", "val");
    // The four columns below end with "of N", so the top line does not repeat the count.
    var cols = n && isNum(block.right) && isNum(block.close) && isNum(block.wrong);
    if (n && bare) {
      if (!cols) val.appendChild(el("small", "", calls(n, "calls")));
    } else if (n && (n < 10 || !isNum(block.accuracy_pct)) && cols) {
      // Under 10 calls a percentage says too much: the four columns below say "2 right ... of 8".
    } else if (n && (n < 10 || !isNum(block.accuracy_pct)) && isNum(block.right)) {
      // Under 10 calls a percentage says too much: "2 of 8 right".
      val.appendChild(document.createTextNode(fmt(block.right) + " of " + fmt(n) + " "));
      val.appendChild(el("small", "", "Right" + (block.close ? ", " + fmt(block.close) + " Close" : "")));
    } else if (n) {
      val.appendChild(el("b", "", pct(block.accuracy_pct)));
      val.appendChild(document.createTextNode(" "));
      // A capped count is a floor, not the period's total: show it as "500+".
      // "accuracy", not "right": 72.5% beside "27 right of 40" read as a sum that
      // did not add up (close counts half). Red team carry-over, 2026-12-20.
      val.appendChild(el("small", "", cols && !block.coverage_note ? "accuracy" : "on " + (block.coverage_note ? fmt(n) + "+ calls" : calls(n, "calls"))));
    } else {
      val.appendChild(el("small", "", note || "no checked calls"));
    }
    top.appendChild(val);
    r.appendChild(top);
    // The split as four aligned columns where the right / close / wrong counts
    // are known: 46 right, 7 close, 41 wrong, of 94.
    var hasSplit = n && isNum(block.right) && isNum(block.close) && isNum(block.wrong);
    if (hasSplit) {
      r.appendChild(recCols(block));
      if (sampleFlag(n)) r.appendChild(el("div", "split", cap(sampleFlag(n))));
    } else if (sampleFlag(n)) {
      r.appendChild(el("div", "split", cap(sampleFlag(n))));
    }
    return r;
  }

  var NO_FLAG = false, HALF_SAID = false;
  // A record under 30 checked calls gets a plain verdict, not a warning to weigh
  // (Nimrod, 2026-12-16: people want "this one you can trust", not a hedge).
  function sampleFlag(n) {
    return NO_FLAG ? "" : !isNum(n) || n <= 0 ? "" : n < STRONG_MIN ? "not\u00A0proven\u00A0yet" : "";
  }
  // The one verdict on a whole record: Strong (30+ checked calls, right more
  // than half the time, and their calls to rise beat the S&P 500 over 3 months),
  // Not proven yet (under 30 checked calls, or too few calls to rise to measure),
  // or Weak (enough calls, but under half right or behind the S&P 500).
  // About the record only, never about a stock.
  var STRONG_MIN = 30;
  function recordVerdict(scored, accPct, upCalls, abovePct) {
    if (!isNum(scored) || scored < STRONG_MIN || !isNum(accPct)) return { cls: "nope", text: "Not proven yet", why: isNum(scored) && scored > 0 ? "only " + calls(scored, "checked calls") : "no checked calls yet" };
    var beat = isNum(upCalls) && upCalls >= STRONG_MIN && isNum(abovePct) ? abovePct > 0 : null;
    if (accPct < 50) return { cls: "weak", text: "\u2717 Weak record", why: "right under half the time" };
    if (beat === false) return { cls: "weak", text: "\u2717 Weak record", why: "the stocks they said would rise trailed the S&P 500" };
    if (beat === null) return { cls: "nope", text: "Not proven yet", why: "too few calls to rise to measure against the S&P 500" };
    return { cls: "", text: "\u2713 Proven record", why: null };
  }
  // The server's verdict on the whole record (one per person, the same on
  // every card); the numbers on the card only when an older server sends none.
  var VERDICT_TEXT = { proven: ["", "\u2713 Proven record"], weak: ["weak", "\u2717 Weak record"], not_proven: ["nope", "Not proven yet"] };
  function verdictOf(d, fallback) {
    var k = d && VERDICT_TEXT[d.record];
    return k ? { cls: k[0], text: k[1], why: d.record === "proven" ? null : (d.record_why || null) } : fallback();
  }
  function verdictNode(v, withWhy) {
    var w = el("div", "verdict");
    w.appendChild(el("span", "badge" + (v.cls ? " " + v.cls : ""), v.text));
    if (withWhy && v.why) w.appendChild(el("span", "why", ": " + v.why));
    return w;
  }
  // Company names come in the filer's casing ("SERVICENOW, INC.", "Amazon.Com Inc").
  function company(nm) {
    nm = String(nm || "");
    if (nm && nm === nm.toUpperCase() && /[A-Z]{3}/.test(nm))
      nm = nm.toLowerCase().replace(/\b([a-z])/g, function (m) { return m.toUpperCase(); });
    nm = nm.replace(/\s*[-,]?\s*(?:(?:Class|Series)\s+[A-Z]\s+)?(?:Common\s+Stock|Ordinary\s+Shares|Common\s+Shares|American\s+Depositary\s+(?:Shares|Receipts)|Depositary\s+Shares)\s*$/i, "") || nm;
    return nm.replace(/\.Com\b/g, ".com");
  }

  // One call as a register entry: who and stock, the result word, fixed fields.
  var RES = { right: "Right", close: "Close", wrong: "Wrong", open: "Waiting" };
  function entry(who, url, ticker, result, fields) {
    var e = el("div", "entry"), h = el("div", "head"), l = el("span");
    if (who) { l.appendChild(nameNode(who, url)); if (ticker) l.appendChild(document.createTextNode("\u2002")); }
    if (ticker) l.appendChild(el("b", "", ticker));
    h.appendChild(l);
    if (result && RES[result]) { var r = el("span", "res " + result, RES[result]); if (result === "close") r.setAttribute("data-close", "1"); h.appendChild(r); }
    e.appendChild(h);
    var fs = el("div", "fields");
    fields.filter(function (f) { return f && f[1]; }).forEach(function (f) {
      var c = el("div"); c.appendChild(el("span", "", f[0])); c.appendChild(addText(el("b"), String(f[1]))); fs.appendChild(c);
    });
    if (fs.firstChild) e.appendChild(fs);
    return e;
  }
  // A call's seal as one more field of its entry. Words from the brand:
  // "sealed" and "corrected" (never "locked"). A call made before sealing
  // began shows its seal date, which is after the date it was made.
  // The answer's seal is one phrase: "sealed 2026-12-13, before its check
  // day", "sealed 2026-12-09, after its check day", "sealed 2026-12-13",
  // "corrected after sealing on 2026-12-09" or "not sealed yet".
  var SEAL_RE = /^(?:(sealed)(?: (\d{4}-\d{2}-\d{2})(?:, (before|after) its check day)?)?|(corrected) after sealing(?: on (\d{4}-\d{2}-\d{2}))?|(not sealed yet))$/;
  function sealParts(c) {
    var m = c && typeof c.seal === "string" ? SEAL_RE.exec(c.seal) : null;
    if (!m) return null;
    if (m[6]) return { kind: "not yet" };
    if (m[4]) return { kind: "corrected", on: m[5] || null };
    return { kind: "sealed", on: m[2] || null, when: m[3] || null };
  }
  function sealField(c) {
    var p = sealParts(c);
    if (!p) return null;
    if (p.kind === "not yet") return ["Sealed", "Not yet"];
    if (!p.on) return null;
    if (p.kind === "corrected") return ["Sealed", p.on + " (corrected since)"];
    return ["Sealed", p.on + (p.when ? " (" + p.when + " check day)" : "")];
  }
  // The verify card's one-line answer to "has it changed since it was sealed?".
  var SEAL_START = "2026-12-09";
  function sealVerdict(d) {
    var p = sealParts(d);
    if (!p) return null;
    if (p.kind === "sealed") return "No. It has not changed since it was sealed.";
    if (p.kind === "corrected" && d.removed === true) return "Yes. It was removed after it was sealed.";
    if (p.kind === "corrected") return "Yes. Eidolum corrected it after it was sealed.";
    return "Not sealed yet. Eidolum seals new calls in groups, so a new call waits for its group.";
  }
  function recCols(block) {
    var g = el("div", "rec");
    var closeLbl = block.close && !HALF_SAID ? "close, counts half" : "close";
    if (block.close) HALF_SAID = true;
    [[block.right, "right"], [block.close, closeLbl], [block.wrong, "wrong"]].forEach(function (p) {
      var c = el("span"); c.appendChild(el("b", "", fmt(p[0]))); c.appendChild(document.createTextNode(" " + p[1])); g.appendChild(c);
    });
    var of = el("span"); of.appendChild(document.createTextNode("of ")); of.appendChild(el("b", "", fmt(block.scored_calls))); g.appendChild(of);
    if (block.close) g.setAttribute("data-close", "1");
    return g;
  }

  function tile(label, value, foot, tone) {
    var t = el("div", "tile");
    t.appendChild(el("div", "label", label));
    t.appendChild(el("div", "value" + (tone ? " " + tone : ""), value));
    if (foot) t.appendChild(el("div", "foot", foot));
    return t;
  }

  // The two simple yardsticks, as plain rows: against the index, and against
  // saying "rise" every time.
  function tiles(ret, retPeriod, up) {
    var box = el("div", "rows");
    var pr = plainRet(ret);
    if (pr) {
      box.appendChild(plainRow("Stocks they said would rise, 3 months later", signed(pr.stock), "on average",
        spSame(pr) + ". " + calls(ret.up_calls_measured, "calls to rise") + (retPeriod ? ", " + period(retPeriod) : "")));
    } else if (ret && isNum(ret.avg_13_week_return_above_sp500_pct)) {
      var a = ret.avg_13_week_return_above_sp500_pct;
      box.appendChild(plainRow("Their calls to rise vs the S&P 500", signed(a), null,
        "average 13 weeks after each call, " + calls(ret.up_calls_measured, "calls to rise") + (retPeriod ? ", " + period(retPeriod) : "")));
    }
    if (up && isNum(up.direction_right_pct) && isNum(up.always_up_pct)) {
      box.appendChild(plainRow("Direction only (rise or fall)", pct(up.direction_right_pct), null,
        "Saying \u201Crise\u201D every time would be right " + pct(up.always_up_pct) + "; they were " + Math.abs(up.direction_right_pct - up.always_up_pct).toFixed(1) + " points " + (up.direction_right_pct >= up.always_up_pct ? "higher" : "lower") + ", " + calls(up.calls, "rise-or-fall calls") + (up.period === "last_2_years" ? ", last 2 years" : up.period === "career" ? ", whole career" : "")));
    }
    return box.children.length ? box : null;
  }

  // Rows past the first few wait behind "Show N more": the card stays short.
  function more(rows, items, n, draw, noun) {
    items.slice(0, n).forEach(function (x, i) { rows.appendChild(draw(x, i)); });
    if (items.length > n) {
      var inner = el("div", "more-rows"), lbl = "Show " + (items.length - n) + " more " + (items.length - n === 1 ? String(noun || "").replace(/s$/, "") : noun || "");
      inner.hidden = true;
      items.slice(n).forEach(function (x, i) { inner.appendChild(draw(x, i + n)); });
      var b = el("button", "more", lbl);
      b.type = "button";
      b.setAttribute("aria-expanded", "false");
      b.addEventListener("click", function () {
        inner.hidden = !inner.hidden;
        b.textContent = inner.hidden ? lbl : "Show fewer";
        b.setAttribute("aria-expanded", String(!inner.hidden));
        reportSize();
      });
      rows.appendChild(inner);
      rows.appendChild(b);
    }
  }


  // The [E] Eidolum lockup (paths from brand/logo/export/logo.svg), drawn in currentColor.
  var LOGO_E = "M0 0H56V40.95H43.2V229.05H56V270H0ZM328.15 0H272.15V40.95H284.95V229.05H272.15V270H328.15ZM91.2 240V30H238.8V70.95H134.4V111.15H193.95V152.1H134.4V198.75H244.95V240Z";
  var LOGO_WORD = "M364.56875 308.5V203.5H438.36875000000003V223.97500000000002H386.16875000000005V244.075H415.94375V264.55H386.16875000000005V287.875H441.44375V308.5ZM457.36875000000003 308.5V231.85000000000002H477.99375000000003V308.5ZM467.64375 223.675Q462.76875 223.675 459.24375000000003 220.15Q455.71875000000006 216.625 455.71875000000006 211.75Q455.71875000000006 206.875 459.20625000000007 203.425Q462.69375 199.97500000000002 467.64375 199.97500000000002Q472.81875 199.97500000000002 476.23125000000005 203.35000000000002Q479.64375 206.72500000000002 479.64375 211.75Q479.64375 216.7 476.15625 220.1875Q472.66875000000005 223.675 467.64375 223.675ZM526.7687500000001 310.3Q511.84375000000006 310.3 503.51875000000007 299.6875Q495.19375 289.075 495.19375 270.1Q495.19375 258.25 499.20625000000007 249.2125Q503.21875000000006 240.175 510.38125 235.1125Q517.54375 230.05 526.9937500000001 230.05Q536.8937500000001 230.05 542.81875 237.625V209.5L563.44375 200.2V308.5H542.81875V302.125Q538.0187500000001 310.3 526.7687500000001 310.3ZM530.21875 290.5Q534.8687500000001 290.5 537.8312500000001 289.15Q540.79375 287.8 542.81875 284.95V255.625Q540.79375 252.925 537.38125 251.3875Q533.96875 249.85 530.21875 249.85Q523.3937500000001 249.85 519.60625 255.0625Q515.81875 260.275 515.81875 270.1Q515.81875 276.775 517.46875 281.275Q519.1187500000001 285.775 522.34375 288.1375Q525.56875 290.5 530.21875 290.5ZM615.7437500000001 310.3Q599.3937500000001 310.3 589.9437500000001 299.6125Q580.4937500000001 288.925 580.4937500000001 270.25Q580.4937500000001 257.95 584.8062500000001 248.9125Q589.1187500000001 239.875 597.03125 234.9625Q604.94375 230.05 615.7437500000001 230.05Q626.46875 230.05 634.3062500000001 234.9625Q642.1437500000001 239.875 646.41875 248.875Q650.69375 257.875 650.69375 270.25Q650.69375 282.625 646.4937500000001 291.625Q642.29375 300.625 634.41875 305.4625Q626.54375 310.3 615.7437500000001 310.3ZM615.7437500000001 290.5Q622.6437500000001 290.5 626.4312500000001 285.175Q630.21875 279.85 630.21875 270.25Q630.21875 260.575 626.35625 255.21249999999998Q622.4937500000001 249.85 615.7437500000001 249.85Q608.91875 249.85 605.0187500000001 255.28750000000002Q601.1187500000001 260.725 601.1187500000001 270.25Q601.1187500000001 279.7 605.0187500000001 285.1Q608.91875 290.5 615.7437500000001 290.5ZM668.49375 308.5V209.5L689.11875 200.2V308.5ZM736.69375 310.3Q724.31875 310.3 717.19375 302.4625Q710.06875 294.625 710.06875 280.9V231.85000000000002H730.69375V272.425Q730.69375 282.1 733.69375 286.3Q736.69375 290.5 743.44375 290.5Q750.71875 290.5 754.09375 286.1875Q757.46875 281.875 757.46875 272.725V231.85000000000002H778.09375V308.5H757.46875V301.375Q754.01875 305.725 748.6937499999999 308.01250000000005Q743.36875 310.3 736.69375 310.3ZM799.0437499999999 308.5V231.85000000000002H819.6687499999999V238.9Q823.4937499999999 234.25 827.9187499999998 232.15Q832.3437499999999 230.05 837.9687499999999 230.05Q844.7937499999999 230.05 849.51875 232.75Q854.2437499999999 235.45 856.8687499999999 240.85000000000002Q860.6937499999999 235.60000000000002 866.8062499999999 232.82500000000002Q872.9187499999999 230.05 880.5687499999999 230.05Q895.26875 230.05 902.46875 237.625Q909.6687499999999 245.2 909.6687499999999 260.8V308.5H889.0437499999999V268.15Q889.0437499999999 258.55 886.1937499999999 254.2Q883.3437499999999 249.85 877.0437499999999 249.85Q872.6937499999999 249.85 869.95625 251.6875Q867.2187499999999 253.525 865.9437499999999 257.425Q864.6687499999999 261.325 864.6687499999999 267.625V308.5H844.0437499999999V268.15Q844.0437499999999 258.475 841.2312499999999 254.16250000000002Q838.4187499999999 249.85 832.1187499999999 249.85Q825.51875 249.85 822.59375 253.97500000000002Q819.6687499999999 258.1 819.6687499999999 267.475V308.5Z";
  function logo() {
    var NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "117 188.5 790 135");
    svg.setAttribute("class", "logo");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Eidolum");
    var g = document.createElementNS(NS, "g"); g.setAttribute("transform", "translate(-2.64 0)");
    var gi = document.createElementNS(NS, "g"); gi.setAttribute("transform", "translate(119.61 188.5) scale(0.5)");
    var a = document.createElementNS(NS, "path"); a.setAttribute("d", LOGO_E); a.setAttribute("fill", "currentColor"); gi.appendChild(a);
    var w = document.createElementNS(NS, "path"); w.setAttribute("d", LOGO_WORD); w.setAttribute("fill", "currentColor");
    g.appendChild(gi); g.appendChild(w); svg.appendChild(g);
    return svg;
  }

  function header(title, sub) {
    var h = el("div");
    card.setAttribute("aria-label", "Eidolum: " + title);
    h.appendChild(logo());
    h.appendChild(el("h1", "", title));
    if (sub) h.appendChild(el("div", "sub", sub));
    return h;
  }

  function who(f) {
    var bits = [];
    if (f.source) bits.push(f.source);
    if (f.firm) bits.push(f.firm);
    if (f.still_active === false) bits.push("no new calls lately");
    return bits.join(", ");
  }

  var CLOSE_NOTE = "Close: near the mark but not Right. Accuracy counts a close call as half. ";
  var FINE = "Close: near the mark but not Right. Accuracy counts a close call as half. Not investment advice.";
  var PROVEN_FINE = "Proven record: over their whole history, 30+ checked calls, right at least half the time, and the stocks they said would rise beat the S&P 500. ";
  var FINE_NOW_SHORT = PROVEN_FINE + "Right counts a close call as half. Their record, not a recommendation. A good record does not make the next call right. Not investment advice.";
  var FINE_NOW = "Close: near the mark but not Right. Accuracy counts a close call as half. A good record does not make the next call right. Not investment advice.";
  // "Wall St calls after Dec 14, 2026 are not in yet." Nothing when current.
  function asOf(d, srcs) {
    // Only a source that is behind gets a line (Nimrod, 2026-12-16: asked if the
    // date line is needed). Up-to-date data says nothing.
    var fr = (d && Array.isArray(d.data_freshness) ? d.data_freshness : []).filter(function (f) { return f && f.source && f.updated_through && f.is_current === false && (!srcs || !srcs.length || srcs.indexOf(f.source) >= 0); });
    if (!fr.length) return "";
    var by = [], seen = {};
    fr.forEach(function (f) { if (!seen[f.updated_through]) { seen[f.updated_through] = []; by.push(f.updated_through); } seen[f.updated_through].push(f.source); });
    return by.map(function (u) { return seen[u].join(" and ") + " calls after " + u + " are not in yet."; }).join(" ") + " ";
  }
  function footer(url, label, d, fine, srcs) {
    // Ask chips sit in one place on every card: last, just above the footer.
    // Ask chips are off (SHOW_ASKS): Nimrod, 2026-12-16, asked whether the
    // "Ask: ..." line is needed; the reply already offers the next question.
    [].slice.call(card.querySelectorAll(".asks")).forEach(function (a) { if (SHOW_ASKS) card.appendChild(a); else a.parentNode.removeChild(a); });
    var f = el("div", "footer");
    // Every card ends the same way: a button, then the small print.
    var b = label === null ? null : openBtn(url, label) || openBtn("https://www.eidolum.com", "Open Eidolum");
    if (b) f.appendChild(b);
    var sm = el("small"), a = asOf(d, srcs);
    if (a) sm.appendChild(el("span", "asof", a));
    var txt = fine || FINE;
    // The Close definition only where a Close result is on the card.
    var hasClose = /(^|[^A-Za-z])Close(?![a-z])/.test(card.textContent) || !!card.querySelector("[data-close]");
    if (!hasClose) txt = txt.replace(CLOSE_NOTE, "");
    // A row already said "close, counts half": say it once, not twice.
    else if (HALF_SAID) txt = txt.replace("Accuracy counts a close call as half. ", "");
    addText(sm, txt);
    f.appendChild(sm);
    return f;
  }

  function caution(texts) {
    var t = texts.filter(Boolean);
    return t.length ? el("div", "caution", "⚠ " + t[0]) : null;
  }

  function renderProfile(d) {
    var f = d.forecaster || {}, acc = d.accuracy || {}, career = acc.career || {};
    card.appendChild(header(f.name || "Forecaster", who(f)));
    var r = d.return_vs_sp500 || {};
    var key = r.last_2_years && isNum(r.last_2_years.avg_13_week_return_above_sp500_pct) ? "last_2_years" : "career";
    var rk = r[key] || {};
    card.appendChild(verdictNode(verdictOf(d, function () { return recordVerdict(career.scored_calls, career.accuracy_pct, rk.up_calls_measured, rk.avg_13_week_return_above_sp500_pct); }), true));
    // The verdict above is on the whole record: no second "not proven yet"
    // under a shorter period's row.
    NO_FLAG = true;
    // The big number needs a real record behind it: under 10 calls the row
    // below shows the split instead.
    if (career.scored_calls >= 10) {
      var hero = el("div", "hero");
      hero.appendChild(el("b", "", pct(career.accuracy_pct)));
      hero.appendChild(el("span", "", "accuracy over their whole career"));
      card.appendChild(hero);
    }
    var rows = el("div", "rows");
    rows.appendChild(row("Whole career", career, null, true));
    var per = [["Last 2 years", acc.last_2_years], ["Last 12 months", acc.last_12_months]].filter(function (x) { return x[1]; });
    more(rows, per, 0, function (x) { return row(x[0], x[1]); }, "periods (last 2 years, last 12 months)");
    if ((acc.last_2_years || {}).coverage_note || (acc.last_12_months || {}).coverage_note)
      rows.appendChild(el("div", "partial", "+ Only their latest checked calls were counted, so each period has more."));
    card.appendChild(rows);
    // "What are they best at?": up to three sectors with a real sample, best first.
    var secs = (Array.isArray(d.sectors) ? d.sectors : []).filter(function (x) {
      return x && x.sector && isNum(x.accuracy_pct) && x.scored_calls >= 10;
    }).sort(function (a, b) { return b.accuracy_pct - a.accuracy_pct; }).slice(0, 3);
    var secLine = secs.length ? "Best sectors: " + secs.map(function (x) {
      return x.sector + " " + pct(x.accuracy_pct) + " (" + calls(x.scored_calls, "calls") + ")";
    }).join("; ") + "." : null;
    if (secLine) card.appendChild(el("div", "split", secLine));
    var t = tiles(r[key], key, d.vs_always_saying_up);
    if (t) { card.appendChild(el("h2", "", "Against two simple yardsticks")); card.appendChild(t); }
    if (f.name) { var fb0 = el("div", "asks"); fb0.appendChild(askChip("What is " + f.name + " calling now?")); card.appendChild(fb0); }
    card.appendChild(footer(f.eidolum_url, "Open " + (f.name || "the record") + " on Eidolum", d, null, f.source ? [f.source] : null));
  }

  function renderCheck(d) {
    var f = d.forecaster || {}, s = d.stock || {}, here = d.on_this_stock, o = d.overall || {};
    var T = s.ticker || "this stock";
    card.appendChild(header((f.name || "Forecaster") + " on " + T,
      [s.company, who(f)].filter(Boolean).join(", ")));
    if (o.accuracy) {
      var orr = o.return_vs_sp500 || {};
      card.appendChild(verdictNode(verdictOf(d, function () { return recordVerdict(o.accuracy.scored_calls, o.accuracy.accuracy_pct, orr.up_calls_measured, orr.avg_13_week_return_above_sp500_pct); }), true));
      NO_FLAG = true;
    }
    // What was asked comes first: their record on this stock and when those
    // calls were made. Their whole record gives it context below.
    if (here && here.last_call_date && !(here.open_calls > 0) && Date.now() - Date.parse(here.last_call_date) > 365 * 864e5)
      card.appendChild(el("div", "lede", "No call from them on " + T + " since " + here.last_call_date + "."));
    var rows = el("div", "rows");
    var openN = here && isNum(here.open_calls) && here.open_calls > 0 ? fmt(here.open_calls) + " still open" : "";
    var same = here && here.scored_calls ? here.same_direction_calls : null;
    if (same && typeof same.direction === "string" && same.direction && same.scored_calls >= 10) {
      var hero = el("div", "hero"), sn = same.scored_calls;
      hero.appendChild(el("b", "", sn >= 10 && isNum(same.accuracy_pct) ? pct(same.accuracy_pct) : fmt(same.right) + " of " + fmt(sn)));
      hero.appendChild(el("span", "", (sn >= 10 ? "right on " + calls(sn, "calls") : "Right" + (same.close ? ", plus " + fmt(same.close) + " Close," : "")) + " that " + T + " would " + (DIR[same.direction] || same.direction)));
      card.appendChild(hero);
      // The hero says the number; under it only the Right / Close / Wrong split.
      var sr = row("", same, null, true);
      sr.removeChild(sr.firstChild);
      card.appendChild(sr);
    } else if (same && typeof same.direction === "string" && same.direction && same.scored_calls) {
      // Under 10 calls: a count with its label, no headline number.
      rows.appendChild(row("Their calls that " + T + " would " + (DIR[same.direction] || same.direction), same));
    }
    var onIt = row("All their calls on " + T, here || null, here ? "no checked calls" + (openN ? ", " + openN : "") : "not available");
    if (here && here.first_call_date && here.last_call_date)
      onIt.appendChild(el("div", "split", "First call " + here.first_call_date + ", " + (openN || "none open")));
    rows.appendChild(onIt);
    var sec = d.in_this_sector, ret = o.return_vs_sp500;
    if (o.accuracy) {
      var ev = row("All their calls, every stock", o.accuracy);
      if (sec && typeof sec.sector === "string" && sec.sector && isNum(sec.accuracy_pct))
        ev.appendChild(el("div", "split", sectorLabel(sec.sector) + ": " + pct(sec.accuracy_pct) + " on " + calls(sec.scored_calls, "checked calls")));
      var prc = plainRet(ret);
      if (prc)
        ev.appendChild(el("div", "split", "Stocks they said would rise: " + signed(prc.stock) + " on average 3 months later (" + spSame(prc) + "), on " + calls(ret.up_calls_measured, "calls to rise")));
      else if (ret && isNum(ret.avg_13_week_return_above_sp500_pct))
        ev.appendChild(el("div", "split", "Calls to rise: " + signed(ret.avg_13_week_return_above_sp500_pct) + " vs the S&P 500 after 13 weeks, on " + calls(ret.up_calls_measured, "calls to rise")));
      rows.appendChild(ev);
    }
    card.appendChild(rows);
    if (f.name && s.ticker) { var kb = el("div", "asks"); kb.appendChild(askChip("Who else is calling " + s.ticker + " now?")); card.appendChild(kb); }
    card.appendChild(footer(f.eidolum_url, "Open " + (f.name || "the record") + " on Eidolum", d, null, f.source ? [f.source] : null));
  }

  function openBtn(url, label) {
    if (!linkOk(url) || !label) return null;
    var b = el("button", "link", label);
    b.type = "button";
    b.setAttribute("aria-label", label);
    b.addEventListener("click", function () { open(url); });
    return b;
  }

  // Two forecasters in one table that fits a phone: a row per measure, a
  // column per forecaster, then one plain sentence on who leads.
  function renderCompare(d) {
    var A = d.compared[0] || {}, B = d.compared[1] || {}, fa = A.forecaster || {}, fb = B.forecaster || {};
    var leads = d.leads || {};
    card.appendChild(header((fa.name || "First") + " vs " + (fb.name || "Second"),
      (d.sector ? sectorLabel(d.sector) : "All stocks")));
    var none = !((A.accuracy || {}).scored_calls || (B.accuracy || {}).scored_calls);
    var t = el("table", "vs"), head = el("thead"), hr = el("tr");
    hr.appendChild(el("td", "", ""));
    [fa, fb].forEach(function (f) { var th = el("th"); th.setAttribute("scope", "col"); th.appendChild(nameNode(f.name || "", f.eidolum_url)); hr.appendChild(th); });
    head.appendChild(hr); t.appendChild(head);
    var body = el("tbody");
    function verdictCell(S) {
      var acc = S.accuracy || {}, ret = S.return_vs_sp500 || {};
      var v = verdictOf(S, function () { return recordVerdict(acc.scored_calls, acc.accuracy_pct, ret.up_calls_measured, ret.avg_13_week_return_above_sp500_pct); });
      return el("span", "badge" + (v.cls ? " " + v.cls : ""), v.text);
    }
    function line(label, cells) {
      var tr = el("tr"), th = el("th", "", label); th.setAttribute("scope", "row"); tr.appendChild(th);
      cells.forEach(function (c) { var td = el("td"); if (c[0]) td.appendChild(el("b", "", c[0])); [].concat(c[1] || []).forEach(function (x) { td.appendChild(el("small", "", x)); }); tr.appendChild(td); });
      body.appendChild(tr);
    }
    // The Record row gives each side its verdict: no second flag on "Right".
    NO_FLAG = true;
    var vr = el("tr"), vh = el("th", "", "Record"); vh.setAttribute("scope", "row"); vr.appendChild(vh);
    [A, B].forEach(function (S) { var td = el("td"); td.appendChild(verdictCell(S)); vr.appendChild(td); });
    body.appendChild(vr);
    line("Right", [A, B].map(function (S) {
      var acc = S.accuracy || {};
      return acc.scored_calls ? [pct(acc.accuracy_pct), "on " + calls(acc.scored_calls, "checked calls") + ((sampleFlag(acc.scored_calls) ? ", " + sampleFlag(acc.scored_calls) : "")).replace(/\u00A0/g, " ")] : ["n/a", "no checked calls"];
    }));
    line("Results", [A, B].map(function (S) {
      var acc = S.accuracy || {};
      return isNum(acc.right) && isNum(acc.close) && isNum(acc.wrong) ? ["", [fmt(acc.right) + " Right", fmt(acc.close) + " Close", fmt(acc.wrong) + " Wrong"]] : ["", "n/a"];
    }));
    var plainBoth = plainRet(A.return_vs_sp500) || plainRet(B.return_vs_sp500);
    line(plainBoth ? "Stocks they said would rise, 3 months later" : "Calls to rise vs the S&P 500", [A, B].map(function (S) {
      var ret = S.return_vs_sp500 || {}, a = ret.avg_13_week_return_above_sp500_pct, p = plainRet(ret);
      var n = isNum(ret.up_calls_measured) && ret.up_calls_measured ? calls(ret.up_calls_measured, "calls") + ", last 2 years" : "none measured";
      if (p) return [signed(p.stock), spSame(p) + ", " + n];
      return [isNum(a) ? signed(a) : "n/a", isNum(ret.up_calls_measured) && ret.up_calls_measured ? "average after 13 weeks, " + n : "none measured"];
    }));
    var h = d.head_to_head;
    if (h && h.stocks_both_called) {
      line("On the " + fmt(h.stocks_both_called) + (h.stocks_both_called === 1 ? " stock" : " stocks") + " both called", [h.first, h.second].map(function (x) {
        x = x || {};
        return x.scored_calls ? [pct(x.accuracy_pct), "on " + calls(x.scored_calls, "calls")] : ["n/a", "no checked calls"];
      }));
    }
    t.appendChild(body);
    card.appendChild(t);
    if (!none) {
      // One sentence per measure, in words: who is ahead, or "about even".
      function said(what, v, nums) {
        if (!v) return null;
        if (/too few|not available/i.test(v)) return what + ": " + v + ".";
        return /even/i.test(v) ? what + ": about even." : what + ": " + v + " ahead" + (nums ? " (" + nums + ")" : "") + ".";
      }
      var ra = (A.return_vs_sp500 || {}).avg_13_week_return_above_sp500_pct, rb = (B.return_vs_sp500 || {}).avg_13_week_return_above_sp500_pct;
      // The S&P 500 sentence names who did better, without the gap figures:
      // the plain moves are in the table below.
      var lede = [said("Accuracy", leads.accuracy),
        isNum(ra) && isNum(rb) && ra < 0 && rb < 0 && leads.return_vs_sp500 && !/even/i.test(leads.return_vs_sp500)
          ? "Calls to rise: both trailed the S&P 500, " + leads.return_vs_sp500 + " by less."
          : said("Beating the S&P 500 on calls to rise", leads.return_vs_sp500, null),
        said("On stocks both called", leads.head_to_head_accuracy)].filter(Boolean);
      if (lede.length) card.appendChild(el("div", "lede", lede.join(" ")));
    }
    // Nothing on either side is not "few calls": say there is nothing to compare.
    // The Record row already gives each side its verdict, so no "few calls" note.
    if (none) card.appendChild(caution(["Neither has checked calls" + (d.sector ? " on " + sectorLabel(d.sector) : "") + ", so there is nothing to compare here."]));
    else if (d.sector_note) card.appendChild(el("div", "partial", d.sector_note));
    if (SHOW_ASKS && fa.name && fb.name && !none) { var cb = el("div", "asks"); cb.appendChild(askChip("What are " + fa.name + " and " + fb.name + " calling now?")); card.appendChild(cb); }
    // The two names at the top are the links to each record: no second pair of buttons.
    var f = el("div", "footer");
    var sm = el("small"), a = asOf(d);
    if (a) sm.appendChild(el("span", "asof", a));
    addText(sm, FINE);
    f.appendChild(sm);
    card.appendChild(f);
  }

  // One stock: who was right most on it. Lists Wall St analysts only (a row
  // whose source is unknown is left out), best record first as the server
  // ordered them, with the same right / close / wrong columns as a profile.
  var TICKER_ROWS = 5, TICKER_SHOWN = 3;
  function renderTicker(d) {
    var t = String(d.ticker), cc = d.call_counts || {};
    var min = isNum(d.most_accurate_min_calls) ? d.most_accurate_min_calls : 10;
    card.appendChild(header(t, [d.company, d.sector].filter(Boolean).join(", ")));
    // One line on all calls on the stock: how many, which way, how many still open.
    if (isNum(cc.total)) {
      var mix = isNum(cc.up_pct) && !cc.up && !cc.down && cc.neutral ? "all hold"
        : isNum(cc.up_pct) ? Math.round(cc.up_pct) + "% rise" + (isNum(cc.down_pct) ? ", " + Math.round(cc.down_pct) + "% fall, " + Math.max(0, 100 - Math.round(cc.up_pct) - Math.round(cc.down_pct)) + "% hold" : "") : null;
      card.appendChild(el("div", "lede", calls(cc.total, "calls") + " on " + t + (mix ? ": " + mix : "") + (isNum(cc.open) ? ", " + fmt(cc.open) + " still open" : "") + "."));
    }
    var now0 = d.top_ranked_forecasters_now;

    card.appendChild(el("h2", "", "Wall St analysts most often right on " + t));
    var all = Array.isArray(d.most_accurate_on_this_ticker) ? d.most_accurate_on_this_ticker : [];
    var listed = Array.isArray(d.wall_st_most_accurate_on_this_ticker) ? d.wall_st_most_accurate_on_this_ticker : all;
    // A Wall St row the answer already lists in full points to it by place.
    listed = listed.map(function (b) { return b && isNum(b.same_as_row) && all[b.same_as_row - 1] ? all[b.same_as_row - 1] : b; });
    var best = listed.filter(function (b) { return b && b.source === "Wall St" && b.name; }).slice(0, TICKER_ROWS);
    var top1 = best.length && isNum(best[0].accuracy_on_this_ticker_pct) ? best[0].accuracy_on_this_ticker_pct : null;
    var higher = top1 === null ? 0 : all.filter(function (b) { return b && b.source && b.source !== "Wall St" && b.accuracy_on_this_ticker_pct > top1; }).length;
    var short = best.length && best.every(function (b) { return !(b.scored_calls_on_this_ticker >= 30); });
    // Under 30 calls on one stock is normal (the bar here is 10, and the
    // line under the list says so): no "not proven yet" line or flags.
    var cav = [
      higher ? (higher === 1 ? "1 YouTube or X account was" : higher + " YouTube or X accounts were") + " right more often on " + t + " than anyone here; the reply names " + (higher === 1 ? "it." : "them.") : null].filter(Boolean).join(" ");
    if (cav) card.appendChild(el("div", "partial", cav));
    if (short) NO_FLAG = true;
    var rows = el("div", "rows");
    more(rows, best, TICKER_SHOWN, function (b, i) {
      var r = row(b.name + (b.firm ? ", " + b.firm : ""), {
        scored_calls: b.scored_calls_on_this_ticker, accuracy_pct: b.accuracy_on_this_ticker_pct,
        right: b.right, close: b.close, wrong: b.wrong
      }, null, false, b.eidolum_url);
      // What they said last on this stock: a 2019 record says little about now.
      var nc = newestCall(b.latest_call_on_this_ticker);
      if (nc) r.appendChild(el("div", "split", nc));
      return r;
    }, "forecasters");
    NO_FLAG = false;
    if (!best.length)
      rows.appendChild(el("div", "partial", "No Wall St analyst has " + min + " or more checked calls on " + t + " yet, so nobody is ranked on it."));
    card.appendChild(rows);
    // What the top-ranked forecasters say on it now sits with the method notes:
    // it is a count of opinions, not a signal.
    var now = d.top_ranked_forecasters_now, nowLine = null;
    if (now && isNum(now.up) && isNum(now.down))
      nowLine = now.up + now.down
        ? "Of the forecasters whose calls to rise beat the S&P 500 most, " + now.up + (now.up === 1 ? " has" : " have") + " an open call that " + t + " will rise and " + now.down + " that it will fall. One forecaster is one opinion."
        : "None of the forecasters who beat the S&P 500 most has an open call on " + t + " right now.";
    if (nowLine) card.appendChild(el("div", "partial", nowLine));
    if (best.length) card.appendChild(el("div", "partial", "Listed: analysts with " + min + "+ checked calls on " + t + (d.most_accurate_order ? ", those who called it in the past year first" : "") + "." + (d.most_accurate_list_note ? " " + d.most_accurate_list_note : "")));
    var tb0 = el("div", "asks"); tb0.appendChild(askChip("Who is calling " + t + " now?")); card.appendChild(tb0);
    card.appendChild(footer(d.eidolum_url, "Open " + t + " on Eidolum", d, null, ["Wall St"]));
  }

  // The leaderboard: the first five proven records, from every source, in
  // the order the server ranked them (card_top). On a return board the bold figure is the plain average move
  // of the stocks they called, 3 months after each call, and the line below
  // gives the S&P 500 over the same days. The order follows the gap between
  // the two, with longer records counting for more (said under "How to read").
  var BOARD_ROWS = 5;
  // One row: name and one number on top, one short grey line below
  // (Nimrod, 2026-12-17: "still too much"). Whole percentages.
  function boardRow(i, b, onReturn, down, label) {
    var r = el("div", "row"), top = el("div", "top");
    var nm = el("span", "name");
    nm.appendChild(document.createTextNode((i + 1) + ". "));
    nm.appendChild(nameNode(b.name, b.eidolum_url));
    top.appendChild(nm);
    var ret = b.return_vs_sp500 || {};
    var a = down ? ret.avg_13_week_lag_of_stock_vs_sp500_pct : ret.avg_13_week_return_above_sp500_pct;
    var n = down ? ret.down_calls_measured : ret.up_calls_measured;
    var val = el("span", "val");
    var pr = onReturn ? plainRet(ret) : null;
    var acc = isNum(b.accuracy_pct) && b.scored_calls;
    if (pr) {
      val.appendChild(el("b", "", signed0(pr.stock)));
    } else if (onReturn && isNum(a)) {
      // Down calls: the figure is how far the stock fell behind the index, so positive is good.
      val.appendChild(el("b", "", down ? Math.abs(a).toFixed(0) + "%" : signed0(a)));
      val.appendChild(el("small", "", down ? (a < 0 ? " ahead of S&P 500" : " behind S&P 500") : " vs S&P 500"));
    } else if (acc) {
      val.appendChild(el("b", "", Math.round(b.accuracy_pct) + "%"));
    } else {
      val.appendChild(el("small", "", "no checked calls"));
    }
    top.appendChild(val);
    r.appendChild(top);
    var bits = [];
    if (label && b.source) bits.push(b.source);  // "Wall St", "YouTube", "X"
    if (pr) bits.push("S&P 500 " + signed0(pr.sp));
    if (onReturn && isNum(n)) {
      bits.push(calls(n, "calls"));
    } else if (!onReturn && acc) {
      bits.push("right on " + calls(b.scored_calls, "calls"));
      // Accuracy lists count every year, so say when an old name last called.
      if (b.last_call_date && Date.now() - Date.parse(b.last_call_date) > 365 * 864e5)
        bits.push("last call " + b.last_call_date.slice(0, 4));
    }
    // "Right overall" is the whole history (the record the verdict is on),
    // not a year's or a sector's own share (live 2026-12-16: Asiya Merchant
    // read "47.2% right overall" on the 2025 board, 70.9% over her career).
    // The server leaves accuracy_whole_history_pct out when it equals the
    // row's own share, so a row it judged falls back to that share.
    var whole = isNum(b.accuracy_whole_history_pct) ? b.accuracy_whole_history_pct
      : (typeof b.record === "string" || (!BOARD_SECTOR && !BOARD_PERIOD)) ? b.accuracy_pct : null;
    if (onReturn && isNum(whole)) bits.push(Math.round(whole) + "% right overall");
    // No verdict per row: the board lists only proven records (listenTo),
    // and the small print says so once.
    r.appendChild(el("div", "split", bits.join(", ")));
    return { node: r };
  }
  // Same rule as the server's listen_to: a proven record, or, with no calls
  // to rise to judge (a down-call board), 30+ checked calls right at least
  // half the time.
  function listenTo(b) {
    // A row the server judged was already kept or dropped by its listen_to.
    if (typeof b.record === "string") return true;
    var ret = b.return_vs_sp500 || {};
    if (!isNum(b.scored_calls) || b.scored_calls < STRONG_MIN || !isNum(b.accuracy_pct) || b.accuracy_pct < 50) return false;
    if (!isNum(ret.up_calls_measured)) return true;
    return recordVerdict(b.scored_calls, b.accuracy_pct, ret.up_calls_measured, ret.avg_13_week_return_above_sp500_pct).cls === "";
  }

  var BOARD_SECTOR = "", BOARD_PERIOD = "";
  function renderBoard(d) {
    var f = d.filters || {}, per = d.period;
    BOARD_SECTOR = f.sector ? sectorLabel(f.sector).toLowerCase() : "";
    BOARD_PERIOD = d.period ? (d.period.label || "this period") : "";
    var down = d.ranked_on === "return_on_down_calls", onReturn = down || d.ranked_on === "return_on_up_calls";
    var hasPer = per && (per.label || (per.from && per.to));
    var downBoard = down || f.direction === "down";
    // A short title that mirrors the question and adds only what was asked
    // for: source, sector, call length, a year or dates. No subtitle
    // (Nimrod, 2026-12-17: "still too much"; "the title should reflect the
    // question, briefly"; a year only when they ask for one).
    var srcWord = { youtube: "YouTube", x: "X", wallst: "Wall St" }[f.source] || "";
    var who = f.source === "wallst" ? "Wall St analysts" : srcWord === "X" ? "forecasters on X" : srcWord ? srcWord + " forecasters" : "forecasters";
    var title = onReturn ? (down ? cap(who) + " best at calling a fall" : "Top " + who) : "Most accurate " + who;
    if (!onReturn && f.direction === "down") title += " on calls to fall";
    if (f.sector) title += " in " + f.sector;
    if (f.timeframe && f.timeframe !== "any") title += ", " + f.timeframe + "-term calls";
    if (hasPer) title += per.label ? (f.sector || f.timeframe !== "any" && f.timeframe ? ", " : " in ") + per.label : " from " + fromTo(per.from, per.to);
    card.appendChild(header(title));
    var listed = Array.isArray(d.card_top) ? d.card_top : [];
    // A Wall St row the answer already lists in full points to it by rank.
    var full = Array.isArray(d.rows) ? d.rows : [];
    listed = listed.map(function (b) {
      if (!b || !isNum(b.same_as_row)) return b;
      var r = full.filter(function (x) { return x && x.id === b.id; })[0];
      // The source card_top gives wins: on a YouTube board a bank's channel is YouTube.
      return r ? Object.assign({}, r, { source: b.source || r.source }) : b;
    });
    // Only records worth listening to, so the list never mixes verdicts.
    var best = listed.filter(function (b) { return b && b.name && listenTo(b); }).slice(0, BOARD_ROWS);
    var rows = el("div", "rows");
    // A label per row only when the board mixes sources.
    var mixed = !srcWord && best.some(function (b) { return b.source && b.source !== best[0].source; });
    more(rows, best, 3, function (b, i) { return boardRow(i, b, onReturn, down, mixed).node; }, "forecasters");
    if (!best.length)
      rows.appendChild(el("div", "partial", "No " + (srcWord ? srcWord + " forecaster" : "forecaster") + " has a proven record for this view yet."));
    card.appendChild(rows);
    if (best.length) {
      // A narrower word than the sector ("chips" on the Technology board) comes first.
      // A list that went below 30 checked calls says so (the API's own sentence).
      // What the reader needs is on the card itself, no fold: why a bigger
      // number can sit lower, a ranking that fell back, the list's own notes,
      // and what the verdict words mean.
      var vals = best.map(function (b) { var p = plainRet(b.return_vs_sp500); return p ? p.stock : (b.return_vs_sp500 || {}).avg_13_week_return_above_sp500_pct; });
      var jumps = onReturn && !down && vals.some(function (v, i) { return i && isNum(v) && isNum(vals[i - 1]) && v > vals[i - 1]; });
      var notes = [/being rebuilt/.test(d.ranked_by || "") ? "The ranking by gain over the S&P 500 is being rebuilt; ask again in a few minutes."
          : /too few calls/.test(d.ranked_by || "") ? "Too few calls here have a 13-week result to rank by gain." : null,
        d.sector_note, d.list_note].filter(Boolean);
      notes.forEach(function (n) { card.appendChild(el("div", "partial", n)); });
    }
    // The chip pairs the top two who are right at least half the time: it should not spotlight a weak record.
    var pair = best.filter(function (b) { return b && b.name && !(isNum(b.accuracy_pct) && b.accuracy_pct < 50); }).slice(0, 2);
    if (pair.length === 2) { var bb = el("div", "asks"); bb.appendChild(askChip("Compare " + pair[0].name + " and " + pair[1].name)); card.appendChild(bb); }
    // What the number means and what "proven" means: one short small print.
    var bar = (onReturn ? (down ? "Average move of the stocks they said would fall, 3 months after each call. "
        : "Average rise of the stocks they said would go up, 3 months after each call. ")
      : "Share of their calls that were right. ") +
      (downBoard ? "Proven records only: 30+ checked calls, right at least half the time. "
        : "Proven records only: 30+ checked calls, right at least half the time, beat the S&P 500. ") +
      (jumps ? "Longer records rank higher. " : "");
    var srcs = best.map(function (b) { return b.source; }).filter(function (x, i, a) { return x && a.indexOf(x) === i; });
    card.appendChild(footer(d.eidolum_url, "Open the ranking on Eidolum", d, bar + FINE, srcs.length ? srcs : null));
  }

  // A plain row: name left, a short value right, one grey line below.
  function plainRow(name, value, small, line, url) {
    var r = el("div", "row"), top = el("div", "top");
    top.appendChild(nameNode(name, url));
    var val = el("span", "val");
    if (value) val.appendChild(document.createTextNode(value + (small ? " " : "")));
    if (small) val.appendChild(el("small", "", small));
    top.appendChild(val);
    r.appendChild(top);
    if (line) r.appendChild(el("div", "split", line));
    return r;
  }

  // What was checked lately. The card picks names itself, so it stays with
  // Wall St: the Wall St total, who had the most right calls, the latest results.
  var RECENT_NAMES = 3, RECENT_CALLS = 4, RECENT_MIN = 30;
  // The period ends where the Wall St data ends, but never before the newest
  // result listed (live 2026-12-16: "Checked Dec 16" under "Dec 9 to Dec 15").
  function recentEnd(per, d) {
    var end = endAt(per.to, d);
    (Array.isArray(d.latest_checked_calls) ? d.latest_checked_calls : []).forEach(function (c) {
      var x = c && c.check_date ? String(c.check_date) : "";
      if (x && x > String(end) && (!per.to || x <= String(per.to))) end = x;
    });
    return end;
  }
  function renderRecent(d) {
    var per = d.period || {}, wall = function (x) { return x && x.source === "Wall St"; };
    card.appendChild(header("Checked in the last " + (isNum(per.days) ? (per.days === 1 ? "day" : per.days + " days") : "days"),
      "Wall St calls whose result came in" + (per.from ? ", " + fromTo(per.from, recentEnd(per, d)) : "")));
    var ws = Array.isArray(d.by_source) ? d.by_source.filter(wall)[0] : (d.source === "Wall St" ? d.checked : null);
    if (!ws || !ws.calls_checked) {
      var other = d.source && d.source !== "Wall St" && d.source !== "All sources";
      card.appendChild(el("div", "partial", other
        ? "This card lists Wall St calls only. The full list is in the answer."
        : "No Wall St call got a result in this period."));
      card.appendChild(footer(d.eidolum_url, "Open recent results on Eidolum"));
      return;
    }
    var rows = el("div", "rows");
    rows.appendChild(row("All Wall St calls checked", tally(ws)));
    card.appendChild(rows);
    // Highest accuracy among those with 30+ calls checked in the period (the
    // 30-call bar of every accuracy list), not the most Right calls: a count
    // rewards volume.
    var names = (Array.isArray(d.most_right_in_period) ? d.most_right_in_period : []).filter(function (b) {
      var tb = tally(b); return wall(b) && b.name && isNum(tb.accuracy_pct) && tb.scored_calls >= RECENT_MIN;
    }).sort(function (a, b) { return tally(b).accuracy_pct - tally(a).accuracy_pct; }).slice(0, RECENT_NAMES);
    if (names.length) {
      var topAcc = tally(names[0]).accuracy_pct;
      card.appendChild(el("h2", "", (topAcc < 50 ? "Best record this period, still under half right" : "Most right this period") + " (" + RECENT_MIN + "+ checked calls each)"));
      var list = el("div", "rows");
      names.forEach(function (b) {
        list.appendChild(row(b.name + (b.firm ? ", " + b.firm : ""), tally(b), null, false, b.eidolum_url));
      });
      card.appendChild(list);
    }
    var latest = (Array.isArray(d.latest_checked_calls) ? d.latest_checked_calls : []).filter(function (c) {
      return wall(c) && c.ticker && c.result;
    }).slice(0, RECENT_CALLS);
    if (latest.length) {
      card.appendChild(el("h2", "", "Latest results"));
      var box = el("div");
      latest.forEach(function (c) {
        var f = c.forecaster || {};
        box.appendChild(entry(f.name || "Someone", f.eidolum_url, c.ticker, c.result,
          [["Said", cap(DIR[c.direction] || c.direction || "")], ["Made", c.call_date], ["Checked", c.check_date], sealField(c)]));
      });
      card.appendChild(box);
    }
    var strong = names.filter(function (b) { return tally(b).accuracy_pct >= 50; })[0];
    var rb = el("div", "asks"); rb.appendChild(askChip(strong ? "What is " + strong.name + " calling now?" : "Which Wall St forecasters have the best record over 2 years?")); card.appendChild(rb);
    card.appendChild(footer(d.eidolum_url, "Open recent results on Eidolum", d, null, ["Wall St"]));
  }

  // The forecasters the user follows: what got a result and what is new.
  var WATCH_ROWS = 6;
  function renderWatch(d) {
    // Each row is what came in during the period, not the person's record:
    // no "not proven yet" under one month's results (live 2026-12-16:
    // Goldman Sachs, 11,981 checked calls, read "Not proven yet").
    NO_FLAG = true;
    var per = d.period || {}, all = d.forecasters.filter(Boolean), shown = all.slice(0, WATCH_ROWS);
    card.appendChild(header("Your watchlist", (per.from ? fromTo(per.from, endAt(per.to, d)) + ", " : "") +
      all.length + (all.length === 1 ? " forecaster" : " forecasters")));
    // The answer first: what got a result in the period, and how many new calls came in.
    var R = 0, C = 0, W = 0, N = 0;
    all.forEach(function (f) { var ch = f.checked || {}; R += ch.right || 0; C += ch.close || 0; W += ch.wrong || 0; N += (f.new_calls || {}).count || 0; });
    card.appendChild(el("div", "lede", (R + C + W ? calls(R + C + W, "results") + ": " + R + " Right, " + C + " Close, " + W + " Wrong" : "No results in this period") +
      "; " + (N ? calls(N, "new calls") : "no new calls") + "."));
    var watchAsk = null;
    function drawWatch(f) {
      var fo = f.forecaster || {}, ch = f.checked || {}, nw = f.new_calls;
      var n = isNum(ch.scored_calls) ? ch.scored_calls : 0, fresh = nw && isNum(nw.count) ? nw.count : 0;
      if (!fo.name) return plainRow(String(f.asked_for || "Unknown"), null, null, f.note || "Not found on Eidolum. Try the full name or the firm.");
      var r = row(fo.name, n ? tally(ch) : null, "no results this period", false, fo.eidolum_url);
      if (n) {
        var raw = (Array.isArray(ch.calls) ? ch.calls : []).filter(function (c) { return c && c.ticker && c.result; }).slice(0, 3);
        var grp = [], at = {};
        raw.forEach(function (c) { var k = c.ticker + "|" + c.direction + "|" + c.result; if (at[k]) at[k].n++; else { at[k] = { c: c, n: 1 }; grp.push(at[k]); } });
        var cl = grp.map(function (g) { return g.c.ticker + " " + (DIR[g.c.direction] || "") + ": " + (g.n > 1 ? g.n + " " : "") + cap(g.c.result); });
        if (cl.length) r.appendChild(el("div", "split", "Results: " + cl.join(", ") + (n > raw.length ? " and " + (n - raw.length) + " more" : "")));
      }
      if (fresh) {
        var hold = isNum(nw.neutral) ? nw.neutral : isNum(nw.up) && isNum(nw.down) ? fresh - nw.up - nw.down : null;
        r.appendChild(el("div", "split", "New: " + calls(fresh, "calls") + (isNum(nw.up) && isNum(nw.down)
          ? " (" + nw.up + " rise, " + nw.down + " fall" + (hold > 0 ? ", " + hold + " hold" : "") + ")" : "")));
      } else if (f.last_call_date) {
        r.appendChild(el("div", "split", "No new calls; last call " + f.last_call_date + gapAfter(f.last_call_date, d, fo.source)));
      }
      var om = (Array.isArray(f.other_matches) ? f.other_matches : []).filter(function (o) { return o && o.name; });
      if (om.length && f.asked_for) r.appendChild(el("div", "split", "Matched “" + String(f.asked_for) + "”. Also matches: " +
        om.slice(0, 2).map(function (o) { return o.name; }).join(", ") + (om.length > 2 ? " and " + (om.length - 2) + " more" : "") + "."));
      return r;
    }
    var rows = el("div", "rows");
    more(rows, shown, 4, drawWatch, "forecasters");
    if (all.length > shown.length) rows.appendChild(el("div", "partial", (all.length - shown.length) + " more in the answer."));
    var missing = (Array.isArray(d.not_found) ? d.not_found : []).filter(function (x) { return typeof x === "string"; });
    if (missing.length) rows.appendChild(el("div", "partial", "Not found on Eidolum: " + missing.join(", ") + ". Try the full name or the firm."));
    var later = (Array.isArray(d.not_checked) ? d.not_checked : []).filter(function (x) { return typeof x === "string"; });
    if (later.length) rows.appendChild(el("div", "partial", "Not checked this time (10 at once): " + later.join(", ") + "."));
    card.appendChild(rows);
    all.forEach(function (f) { var k = (Array.isArray(f.other_matches) ? f.other_matches : []).length; if (k && f.asked_for && (!watchAsk || k > watchAsk.k)) watchAsk = { k: k, q: String(f.asked_for) }; });
    if (watchAsk) { var wb = el("div", "asks"); wb.appendChild(askChip("Which forecasters are called \u2018" + watchAsk.q + "\u2019?")); card.appendChild(wb); }
    var srcs = [];
    all.forEach(function (f) { var s = (f.forecaster || {}).source; if (s && srcs.indexOf(s) < 0) srcs.push(s); });
    card.appendChild(footer(null, null, d, null, srcs));
  }

  // Search matches, shown only when the search is the answer ("which one did
  // you mean?"). An exact name match is a step on the way to a profile, and a
  // card for it would only sit above the profile card.
  var SEARCH_ROWS = 5;
  function renderSearch(d) {
    var m = d.matches.filter(function (x) { return x && x.name; });
    // Same idea of "the same name" as the plug-in: no dots or commas, any case.
    function plain(t) { return String(t || "").replace(/[.,]/g, "").replace(/&/g, " ").toLowerCase().split(/\s+/).filter(Boolean).join(" "); }
    var asked = [plain(d.query), plain(d.searched_as)].filter(Boolean);
    function askToAdd() {
      // GR7: a name Eidolum does not track gets its note and the request button.
      if (typeof d.not_tracked_yet === "string" && d.not_tracked_yet)
        card.appendChild(el("div", "partial", d.not_tracked_yet));
      if (requestOk(d.request_url)) {
        var rq = el("button", "link", "Ask Eidolum to add it");
        rq.type = "button";
        rq.addEventListener("click", function () { open(d.request_url); });
        var rw = el("div", "req"); rw.appendChild(rq); card.appendChild(rw);
      }
    }
    if (!m.length && (d.not_tracked_yet || requestOk(d.request_url))) {
      card.appendChild(header("No one by that name in Eidolum", "\u201C" + String(d.query).trim() + "\u201D"));
      askToAdd();
      card.appendChild(footer(null, null, d));
      return;
    }
    if ((m.length < 2 && d.no_exact_match !== true) || m.some(function (x) { return asked.indexOf(plain(x.name)) >= 0; })) return;
    if (d.no_exact_match === true) {
      // G3: near names only, never a record that could pass for the person asked about.
      card.appendChild(header("No exact match for “" + String(d.query).trim() + "”",
        "Near names, not the same person"));
      var nr = el("div", "rows");
      m.slice(0, SEARCH_ROWS).forEach(function (x) {
        nr.appendChild(el("div", "split", x.name + ([x.source, x.firm].filter(Boolean).length ? " (" + [x.source, x.firm].filter(Boolean).join(", ") + ")" : "")));
      });
      card.appendChild(nr);
      card.appendChild(el("div", "fine", "Ask about one of them by name only if that is who you meant."));
      askToAdd();
      card.appendChild(footer(null, null, d));
      return;
    }
    card.appendChild(header("Forecasters matching “" + String(d.query).trim() + "”",
      m.length + " found" + (d.searched_as ? ", searched as “" + String(d.searched_as) + "”" : "")));
    var rows = el("div", "rows");
    m.slice(0, SEARCH_ROWS).forEach(function (x) {
      var n = isNum(x.scored_calls) ? x.scored_calls : 0;
      rows.appendChild(plainRow(x.name, n && isNum(x.accuracy_pct) ? pct(x.accuracy_pct) : null,
        n ? (isNum(x.accuracy_pct) ? "on " : "") + calls(n, "calls") : "no checked calls",
        [x.source, x.firm, x.last_call_date ? "last call " + x.last_call_date : null,
         sampleFlag(n) || null].filter(Boolean).join(", "), x.eidolum_url));
    });
    if (m.length > SEARCH_ROWS) rows.appendChild(el("div", "partial", (m.length - SEARCH_ROWS) + " more in the answer."));
    card.appendChild(rows);
    card.appendChild(el("div", "fine", "Accuracy on checked calls. Ask about one of them by name for the full record."));
    card.appendChild(footer(null, null, d));
  }

  // What Eidolum tracks and the date each source is updated through.
  function renderOverview(d) {
    card.appendChild(header("What Eidolum tracks", "Public stock calls, each checked against what the stock did"));
    var box = el("div", "rows");
    if (isNum(d.forecasters_tracked)) box.appendChild(plainRow("Forecasters tracked", fmt(d.forecasters_tracked)));
    if (isNum(d.calls_scored)) box.appendChild(plainRow("Calls checked", fmt(d.calls_scored), null,
      isNum(d.calls_tracked) ? "of " + fmt(d.calls_tracked) + " calls tracked; the rest are still open" : null));
    if (box.firstChild) card.appendChild(box);
    var fresh = (Array.isArray(d.data_freshness) ? d.data_freshness : []).filter(function (f) { return f && f.source; });
    if (fresh.length) {
      card.appendChild(el("h2", "", "Data updated through"));
      var rows = el("div", "rows");
      var gaps = false;
      fresh.forEach(function (f) {
        var r = plainRow(f.source, f.updated_through ? day(f.updated_through) : "unknown", f.is_current === false ? "⚠ behind" : null,
          isNum(f.new_calls_last_7_days) ? fmt(f.new_calls_last_7_days) + " new " + (f.new_calls_last_7_days === 1 ? "call" : "calls") + " in the last 7 days" : null);
        var thin = (Array.isArray(f.thin_coverage_months) ? f.thin_coverage_months : []).filter(function (x) { return typeof x === "string"; });
        if (thin.length) { gaps = true; r.appendChild(el("div", "split", "Gap: " + thin.join(", "))); }
        rows.appendChild(r);
      });
      card.appendChild(rows);
      if (gaps) card.appendChild(el("div", "partial", "Gap: months when Eidolum collected few calls. Missing calls there were not collected; it does not mean nobody made them."));
    }
    var sr = d.sealed_record;
    if (sr && isNum(sr.calls_sealed) && sr.first_sealed_on) {
      card.appendChild(el("h2", "", "Sealed record"));
      var sb = el("div", "rows");
      sb.appendChild(plainRow("Calls sealed", fmt(sr.calls_sealed), null,
        "since " + sr.first_sealed_on + (sr.last_sealed_on ? ", newest group " + sr.last_sealed_on : "")));
      if (isNum(sr.sealed_calls_corrected_since)) sb.appendChild(plainRow("Corrected after sealing", fmt(sr.sealed_calls_corrected_since)));
      card.appendChild(sb);
      card.appendChild(el("div", "partial", "A seal shows a call has not changed since it was sealed. Sealing began on " + sr.first_sealed_on + ", so calls made before then were sealed after they were made."));
    }
    card.appendChild(footer(d.eidolum_url, "How scoring works"));
  }

  // One call's seal: the call as a register entry, the one plain sentence
  // about its seal, and where to check it yourself.
  function renderVerify(d) {
    var w = d.who || {};
    card.appendChild(header("Has this call changed since it was sealed?", sealVerdict(d)));
    var box = el("div");
    box.appendChild(entry(w.name || null, w.eidolum_url, d.stock, d.result,
      [["Said", cap(DIR[d.direction] || d.direction || "")], ["Made", d.call_date],
       [d.result === "open" ? "Checked on" : "Checked", d.check_date], sealField(d)]));
    card.appendChild(box);
    var sp = sealParts(d);
    if (sp && sp.kind === "sealed" && typeof d.call_date === "string" && d.call_date < SEAL_START)
      card.appendChild(el("div", "fine", "Sealing began on Dec 9, 2026, so this call was sealed after it was made."));
    else if (sp && sp.kind === "corrected" && typeof d.summary === "string")
      card.appendChild(el("div", "fine", d.summary));
    card.appendChild(footer(d.seal_check_url || d.eidolum_url, "Check it yourself on Eidolum", d,
      "A seal shows the stored call has not changed since the seal. It does not show that the call was right, or that its date is right. Not investment advice."));
  }

  // A portfolio: one row per holding with the Wall St analyst who has the
  // best checked record on it and that analyst's newest call on it. The card
  // picks the names itself, so it lists Wall St analysts only; holdings with
  // no ranked analyst or no Eidolum data say so in a few words.
  var PORTFOLIO_ROWS = 15;
  var DIR = { up: "rise", down: "fall", neutral: "hold" };
  // "No new calls since June" means little when June to November was barely
  // collected: name the gap that follows the date.
  var MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function gapAfter(date, d, src) {
    var ym = String(date || "").slice(0, 7);
    if (!/^\d{4}-\d{2}$/.test(ym)) return "";
    var fr = (d && Array.isArray(d.data_freshness) ? d.data_freshness : []).filter(function (f) { return f && f.source === src; })[0];
    var g = (fr && Array.isArray(fr.thin_coverage_months) ? fr.thin_coverage_months : []).map(function (x) {
      var m = /^(\d{4})-(\d{2})(?: to (\d{4})-(\d{2}))?$/.exec(String(x)); return m ? [m[1] + "-" + m[2], m[3] ? m[3] + "-" + m[4] : m[1] + "-" + m[2]] : null;
    }).filter(function (x) { return x && x[1] >= ym; })[0];
    if (!g) return "";
    var a = g[0].split("-"), b = g[1].split("-");
    return " (few " + src + " calls were collected " + MON[+a[1] - 1] + (a[0] !== b[0] ? " " + a[0] : "") + "\u2013" + MON[+b[1] - 1] + " " + b[0] + ")";
  }
  function newestCall(lc) {
    if (!lc || !lc.call_date) return null;
    var d = String(lc.call_date);
    if (lc.over_a_year_ago)
      return "\u26A0 No call on it since " + d.slice(0, 4) + " (then " + (DIR[lc.direction] || "a call") +
        (lc.result && !lc.is_open ? ", " + cap(lc.result) : "") + ")";
    var what = "Newest call: said " + (DIR[lc.direction] || "something") + "\u00A0" + d;
    if (lc.is_open) return what + ", still open";
    return what + (lc.result ? ", " + cap(lc.result) : "");
  }
  // The weekly check (G1): what happened on each holding in the window.
  // Each entry is [line, class]. Names on the card stay Wall St (D2: no
  // YouTube / X records before the YouTube date fix); up to two new calls
  // are named, one line each (GR3), with the same fields the best-record row
  // already shows.
  function windowWords(w, days, wall) {
    var bits = [], dec = w.decided, due = w.due || {}, kind = wall ? "Wall St calls" : "calls";
    if (dec && dec.calls > 0)
      bits.push([calls(dec.calls, kind) + " decided: " + fmt(dec.right) + " right" + (dec.close ? ", " + fmt(dec.close) + " close" : "") + ", " + fmt(dec.wrong) + " wrong", "split"]);
    var nw = Array.isArray(w.new_calls_by_ranked) ? w.new_calls_by_ranked : [];
    if (nw.length) {
      bits.push([calls(nw.length, "new " + kind) + " by ranked " + (wall ? "analysts" : "forecasters"), "split"]);
      var named = nw.filter(function (c) { return c && c.source === "Wall St" && c.name; });
      named.slice(0, 2).forEach(function (c) {
        bits.push([c.name + (c.firm ? ", " + c.firm : "") + ": said " + (DIR[c.direction] || "something") + "\u00A0" + c.call_date, "new-call"]);
      });
      if (nw.length > Math.min(2, named.length) && named.length) bits.push(["More in the answer", "new-call"]);
    }
    if (due.calls > 0) bits.push([calls(due.calls, "open " + kind) + " due" + (due.first_check_date ? ", the first on\u00A0" + due.first_check_date : " by\u00A0" + due.to), "split"]);
    if (bits.length) return bits;
    var q = "nothing new" + (wall ? " from Wall St" : "");
    if (w.next_check_date) q += ". Next call due:\u00A0" + w.next_check_date;
    else if (w.nothing_due_in_next_60_days) q += ". Nothing due in the next 60 days";
    return [[q, "split"]];
  }
  function renderPortfolio(d) {
    var all = d.holdings.filter(function (h) { return h && h.ticker; });
    var p = d.portfolio || {}, win = d.window && isNum(d.window.days) ? d.window : null;
    card.appendChild(header("Your holdings on Eidolum", win
      ? "Last " + win.days + " days on " + calls(all.length, "holdings") + ", then who called them best"
      : all.length + (all.length === 1 ? " holding" : " holdings") + ": who called them and how it went"));
    if (win) {
      var wl = el("div", "lines");
      var tot = [];
      var wallOnly = win.sources === "Wall St", kind = wallOnly ? "Wall St calls" : "calls";
      if (isNum(win.calls_decided)) tot.push(calls(win.calls_decided, kind) + " decided" + (win.calls_decided ? " (" + fmt(win.right) + " right, " + fmt(win.close) + " close, " + fmt(win.wrong) + " wrong)" : ""));
      tot.push(calls(win.new_calls_by_ranked, "new " + kind) + " by ranked " + (wallOnly ? "analysts" : "forecasters"));
      tot.push(calls(win.open_calls_due, "open " + kind) + " due in the next " + win.days + " days");
      wl.appendChild(el("div", "who-line", "Last " + win.days + " days, " + win.from + " to " + win.to));
      tot.forEach(function (t) { wl.appendChild(el("div", "split", t)); });
      card.appendChild(wl);
    }
    card.appendChild(el("div", "lede", "Under each stock: the best Wall St record among analysts who called it in the past year."));
    var rows = el("div", "rows"), missing = [], few = false, pchips = [];
    var drawn = all.slice(0, PORTFOLIO_ROWS).filter(function (h) {
      if (h.coverage === "not_in_eidolum" || h.coverage === "not_a_symbol") { missing.push(String(h.ticker)); return false; }
      return true;
    });
    var allSmall = drawn.length > 1 && drawn.every(function (h) {
      var w = (Array.isArray(h.most_accurate_wall_st) ? h.most_accurate_wall_st : []).filter(function (b) { return b && b.source === "Wall St" && b.name; })[0];
      return !w || !(w.scored_calls_on_this_ticker >= 30);
    });
    if (allSmall) NO_FLAG = true;
    more(rows, drawn, 5, function (h) {
      var cov = h.coverage, t = String(h.ticker);
      var cc = h.call_counts || {};
      var said = isNum(cc.up_pct) && isNum(cc.total) && cc.total > 0
        ? calls(cc.total, "calls") + " on it, " + Math.round(cc.up_pct) + "% said rise" : null;
      var wall = (Array.isArray(h.most_accurate_wall_st) ? h.most_accurate_wall_st : [])
        .filter(function (b) { return b && b.source === "Wall St" && b.name; });
      var r = el("div", "row"), top = el("div", "top");
      top.appendChild(tickerNode(t));
      pchips.push(askChip("Who is calling " + t + " now?"));
      r.appendChild(top);
      var tw = win && h.this_window;
      if (tw) windowWords(tw, win.days, win.sources === "Wall St").forEach(function (b, i) {
        r.appendChild(el("div", i ? b[1] : "who-line", (i ? "" : "Last " + win.days + " days: ") + b[0]));
      });
      if (said) r.appendChild(el("div", "split", said));
      if (cov === "could_not_load") {
        r.appendChild(el("div", "split", "Could not be loaded this time. Ask again in a minute."));
      } else if (!wall.length) {
        r.appendChild(el("div", "split", cov === "no_wall_st"
          ? "No Wall St analyst has enough checked calls on it to rank."
          : "Too few checked calls on it to rank anyone."));
      } else {
        var b = wall[0], n = b.scored_calls_on_this_ticker;
        var who = row(b.name + (b.firm ? ", " + b.firm : ""), {
          scored_calls: n, accuracy_pct: b.accuracy_on_this_ticker_pct,
          right: b.right, close: b.close, wrong: b.wrong
        }, null, false, b.eidolum_url);
        r.appendChild(who);
        var nc = newestCall(b.latest_call_on_this_ticker);
        if (nc) r.appendChild(el("div", "split", nc));
        if (cov === "thin" || (isNum(n) && n < 10)) r.appendChild(el("div", "split", "Few checked calls on it" + (isNum(n) ? " (" + fmt(n) + ")" : "") + ", so this record says little yet."));
        if (isNum(n) && n < 10) few = true;
      }
      return r;
    }, "holdings");
    if (pchips.length) { var pb = el("div", "asks"); pchips.slice(0, 1).forEach(function (c) { pb.appendChild(c); }); rows.appendChild(pb); }
    if (all.length > PORTFOLIO_ROWS) rows.appendChild(el("div", "partial", (all.length - PORTFOLIO_ROWS) + " more in the answer."));
    if (missing.length) rows.appendChild(el("div", "partial", "No Eidolum data: " + missing.join(", ") + " (index funds and shares listed outside the US are often missing)."));
    var later = (Array.isArray(d.not_checked) ? d.not_checked : []).filter(function (x) { return typeof x === "string"; });
    if (later.length) rows.appendChild(el("div", "partial", "Not checked this time (15 at once): " + later.join(", ") + "."));
    card.appendChild(rows);
    var ws = (Array.isArray(d.data_freshness) ? d.data_freshness : []).filter(function (f) { return f && f.source === "Wall St"; })[0];
    var c0 = caution([ws && ws.is_current === false && ws.updated_through ? "Wall St calls are updated through " + ws.updated_through + ": anything said after that is not in yet." : null]);
    if (c0) card.appendChild(c0);
    var tl = all.length === 1 ? openBtn(all[0].eidolum_url, "Open " + all[0].ticker + " on Eidolum") : null;
    card.appendChild(footer(tl ? all[0].eidolum_url : null, tl ? "Open " + all[0].ticker + " on Eidolum" : null, d, FINE_NOW));
  }

  // Wall St vs YouTube vs X. No person is named, so all three sources show.
  function renderShowdown(d) {
    var per = d.period || {};
    card.appendChild(header("Wall St vs YouTube vs X", [period(per.name), d.sector ? sectorLabel(d.sector) : ""].filter(Boolean).join(", ")));
    var L = d.leaders || {}, lead = el("div", "lines");
    [["Most accurate", L.accuracy], ["Best calls to rise vs S&P 500 (middle call)", L.up_calls_vs_sp500_median],
     ["Best vs always saying up", L.vs_always_saying_up]].forEach(function (p) {
      if (typeof p[1] === "string") lead.appendChild(el("div", "split", p[0] + ": " + p[1]));
    });
    if (lead.children.length) card.appendChild(lead);
    var rows = el("div", "rows");
    d.sources.filter(function (s) { return s && s.source; }).forEach(function (s) {
      var r = row(s.source, s.accuracy || {});
      var u = s.up_calls_vs_sp500 || {}, dv = s.direction_vs_always_up || {}, f = s.forecasters_beating_sp500 || {};
      if (isNum(u.median_13_week_return_above_sp500_pct))
        r.appendChild(el("div", "split", "Calls to rise vs S&P 500: " + signed(u.avg_13_week_return_above_sp500_pct) + " average, " +
          signed(u.median_13_week_return_above_sp500_pct) + " middle call (" + calls(u.calls_measured, "calls") + ")"));
      if (isNum(dv.direction_right_pct) && isNum(dv.always_up_pct))
        r.appendChild(el("div", "split", "Direction right " + pct(dv.direction_right_pct) + " vs " + pct(dv.always_up_pct) + " saying rise every time"));
      if (isNum(f.measured) && f.measured > 0)
        r.appendChild(el("div", "split", fmt(f.beat_sp500) + " of " + fmt(f.measured) + " forecasters beat the S&P 500 on average"));
      rows.appendChild(r);
    });
    card.appendChild(rows);
    var c = caution([d.sector_note]);
    if (c) card.appendChild(c);
    card.appendChild(el("div", "fine", "Same yardsticks for every source. Sources call different stocks, so compare the measures, not the counts."));
    card.appendChild(footer(d.eidolum_url, "Open the ranking on Eidolum", d));
  }

  // Open calls checked soon. The card picks names itself, so it stays with
  // Wall St: who is about to be proven right or wrong, with their record.
  var SOON_ROWS = 5;
  function renderSoon(d) {
    var per = d.period || {}, wall = function (c) { return c && c.forecaster && c.forecaster.source === "Wall St" && c.forecaster.name && c.ticker; };
    var days = isNum(per.days) ? (per.days === 1 ? "day" : per.days + " days") : "days";
    card.appendChild(header("Decided in the next " + days + (d.ticker ? " on " + d.ticker : ""),
      "Open Wall St calls that reach their check date" + (per.from ? ", " + fromTo(per.from, per.to) : "")));
    var list = (Array.isArray(d.calls) ? d.calls : []).filter(wall).slice(0, SOON_ROWS);
    if (!list.length) {
      var other = d.source && d.source !== "Wall St" && d.source !== "All sources";
      card.appendChild(el("div", "partial", other
        ? "This card lists Wall St calls only. The full list is in the answer."
        : "No open Wall St call reaches its check date in this period."));
      card.appendChild(footer(d.eidolum_url, "Open Eidolum"));
      return;
    }
    var ws = Array.isArray(d.by_source) ? d.by_source.filter(function (b) { return b && b.source === "Wall St"; })[0] : null;
    if (ws && isNum(ws.open_calls)) card.appendChild(el("div", "partial", calls(ws.open_calls, "open Wall St calls") + " are checked in this period."));
    var rows = el("div");
    list.forEach(function (c) {
      var f = c.forecaster, rec = c.forecaster_record || {};
      var left = isNum(c.days_left) ? (c.days_left === 0 ? "today" : c.days_left === 1 ? "in 1 day" : "in " + c.days_left + " days") : "";
      var e = entry(f.name + (f.firm ? ", " + f.firm : ""), f.eidolum_url, c.ticker, "open",
        [["Said", cap(DIR[c.direction] || c.direction || "")], ["Made", c.call_date], ["Checked on", (c.check_date || "soon") + (left ? " (" + left + ")" : "")], sealField(c)]);
      if (rec.scored_calls) {
        var rl = el("div", "split", "Their record: ");
        rl.appendChild(document.createTextNode(isNum(rec.accuracy_pct) && rec.scored_calls >= 10 ? pct(rec.accuracy_pct) + " accuracy on " + calls(rec.scored_calls, "checked calls") : fmt(rec.right) + " of " + fmt(rec.scored_calls) + " right"));
        if (sampleFlag(rec.scored_calls)) rl.appendChild(document.createTextNode(", " + sampleFlag(rec.scored_calls)));
        e.appendChild(rl);
      } else e.appendChild(el("div", "split", "No checked calls yet."));
      rows.appendChild(e);
    });
    card.appendChild(rows);
    card.appendChild(el("div", "fine", "These calls are still open."));
    card.appendChild(footer(d.eidolum_url, "Open on Eidolum", d, FINE_NOW));
  }

  // One YouTube video the user pasted: the calls in it and how each turned
  // out, then the person's whole record. The user named the video, so the
  // card shows it whatever the source.
  var VIDEO_CALLS = 8;
  function renderVideo(d) {
    var v = d.video || {}, f = d.forecaster || {};
    if (!d.found) {
      card.appendChild(header("Not checked yet", v.youtube_video_id ? "Video " + v.youtube_video_id : ""));
      card.appendChild(el("div", "partial", d.requested
        ? "Added to Eidolum's list of requested videos. It is not checked right away: ask again in a few days."
        : "Eidolum only knows videos it has already checked."));
      if (requestOk(d.request_url)) {
        var rq = el("button", "link", "Ask Eidolum to add it");
        rq.type = "button";
        rq.addEventListener("click", function () { open(d.request_url); });
        var rw = el("div", "req"); rw.appendChild(rq); card.appendChild(rw);
      }
      card.appendChild(footer(d.eidolum_url, "Open Eidolum"));
      return;
    }
    card.appendChild(header("Calls in this video", [f.name, v.published_date ? "published " + v.published_date : ""].filter(Boolean).join(", ")));
    var iv = d.in_this_video || {}, list = (Array.isArray(d.calls) ? d.calls : []).filter(function (c) { return c && c.ticker; });
    if (!list.length) {
      card.appendChild(el("div", "partial", "No call in this video was clear enough to check."));
    } else {
      var rows = el("div", "rows");
      rows.appendChild(iv.scored_calls ? row("Checked so far", iv) : plainRow("Checked so far", "", "none yet"));
      card.appendChild(rows);
      var box = el("div");
      list.slice(0, VIDEO_CALLS).forEach(function (c) {
        box.appendChild(entry(null, null, c.ticker, c.result, [["Said", cap(DIR[c.direction] || c.direction || "")], ["Made", c.call_date], [c.result === "open" ? "Checked on" : "Checked", c.check_date], sealField(c)]));
      });
      if (list.length > VIDEO_CALLS) box.appendChild(el("div", "split", (list.length - VIDEO_CALLS) + " more in the answer"));
      card.appendChild(box);
    }
    var o = d.overall || {};
    if (o.accuracy && o.accuracy.scored_calls) {
      card.appendChild(el("h2", "", "Their whole record"));
      var all = el("div", "rows");
      all.appendChild(row("All checked calls", o.accuracy));
      card.appendChild(all);
      var t = tiles(o.return_vs_sp500, (o.return_vs_sp500 || {}).period, o.vs_always_saying_up);
      if (t) card.appendChild(t);
    }
    card.appendChild(el("div", "fine", "One video is a handful of calls: it shows what was said there, not skill."));
    card.appendChild(footer(f.eidolum_url || d.eidolum_url, "Open " + (f.name || "the record") + " on Eidolum"));
  }

  // What the top forecasters are calling now ("what is the best stock to buy").
  // It picks names itself, so the names under each stock are Wall St analysts only;
  // the stocks and the counts are the whole answer's. The card gives one verdict
  // and no hedging: a name is on it only when its record passes the bar (STRONG),
  // and the bar is said once under the title, so no fold of method notes is needed.
  // The verdict is about the record, never about the stock: no pick, no "will rise".
  var NOW_ROWS = 3;
  var NOW_TITLE = { up: "Stocks top forecasters say will rise", down: "Stocks top forecasters say will fall", split: "Stocks top forecasters disagree on" };
  var SOURCE_WORD = { "Wall St": "Wall St analyst", "YouTube": "YouTube", "X": "X account" };
  // The bar a name must pass to be shown: the same verdict as every other card.
  function strong(p) {
    if (p && typeof p.record === "string") return p.record === "proven";
    var ret = (p && p.return_vs_sp500) || {};
    return !!p && recordVerdict(p.scored_calls, p.accuracy_pct, ret.up_calls_measured, ret.avg_13_week_return_above_sp500_pct).cls === "";
  }
  // "2 expect a rise", not "2 say rise" (Nimrod, 2026-12-16: unclear).
  function expect(n, word) { return n + (n === 1 ? " expects a " : " expect a ") + word; }
  function sayCount(x, dir) {
    var up = x.top_forecasters_up || 0, dn = x.top_forecasters_down || 0;
    if (dir === "split") return up + " expect a rise, " + dn + " a fall";
    var k = dir === "down" ? dn : up, other = dir === "down" ? up : dn;
    return expect(k, DIR[dir]) + (other ? ", " + other + " a " + (dir === "down" ? "rise" : "fall") : "");
  }
  // One forecaster on a "calls now" stock: name, source, record, their call.
  function person(into, p) {
    var whoLine = el("div", "top who-line");
    whoLine.appendChild(nameNode(p.name + (p.firm ? " (" + p.firm + ")" : ""), p.eidolum_url));
    if (p.source) whoLine.appendChild(el("small", "", SOURCE_WORD[p.source] || p.source));
    into.appendChild(whoLine);
    var ret = p.return_vs_sp500 || {}, pg = plainRet(ret), g = ret.avg_13_week_return_above_sp500_pct;
    var fs = el("div", "fields");
    [["Right", Math.round(p.accuracy_pct) + "% of " + calls(p.scored_calls, "calls")],
     [pg ? "Their rise calls, 3 months later" : "Their rise calls vs S&P 500",
      pg ? signed0(pg.stock) + " (S&P 500 " + signed0(pg.sp) + ")" : signed0(g)],
     [p.their_call && p.their_call.call_date ? "Said " + (DIR[p.their_call.direction] || "") : null, p.their_call ? p.their_call.call_date : null]
    ].filter(function (q) { return q[0] && q[1]; }).forEach(function (q) {
      var c = el("div"); c.appendChild(el("span", "", q[0])); c.appendChild(addText(el("b"), String(q[1]))); fs.appendChild(c);
    });
    into.appendChild(fs);
  }

  function renderNow(d) {
    var dir = NOW_TITLE[d.direction] ? d.direction : "up", f = d.filters || {};
    var scope = [];
    if (f.sector) scope.push(sectorLabel(f.sector));
    if (f.source) scope.push({ wallst: "Wall St only", youtube: "YouTube only", x: "X only" }[f.source] || f.source);
    var all = d.stocks.filter(function (x) { return x && x.ticker; });
    if (!all.length) {
      card.appendChild(header(NOW_TITLE[dir], scope.length ? scope.join(", ") : null));
      card.appendChild(el("div", "lede", d.empty_note || "Nothing to show for this question right now."));
      card.appendChild(footer(null, null, d, FINE_NOW_SHORT));
      return;
    }
    // Everyone shown passed the bar; it is said once, in the small print
    // (Nimrod, 2026-12-17: cut the "Only forecasters..." line, as on the board).
    card.appendChild(header(NOW_TITLE[dir], scope.length ? scope.join(", ") : null));
    // Up to three stocks with a name that passes the bar, from any source,
    // each name with where it comes from (Nimrod, 2026-12-16: Wall St only
    // left 19 of 32 live cards empty while the Wall St feed was paused).
    function shown(x) { return (Array.isArray(x.forecasters) ? x.forecasters : []).filter(function (p) { return p && p.name && strong(p); }); }
    var drawn = all.filter(function (x) { return shown(x).length; }).slice(0, NOW_ROWS);
    var rows = el("div", "rows"), chips = [], led = {};
    drawn.forEach(function (x) {
      var r = el("div", "row"), top = el("div", "top");
      // "IREN Ltd", not "IREN IREN Ltd".
      var co = x.company_name ? company(x.company_name) : "";
      // (Same letters, same case only: "Meta Platforms" stays whole.)
      if (co && co.indexOf(String(x.ticker) + " ") === 0) co = co.slice(String(x.ticker).length + 1);
      top.appendChild(tickerNode(x.ticker, co ? " " + co : ""));
      var val = el("span", "val");
      val.appendChild(el("small", "", sayCount(x, dir)));
      top.appendChild(val);
      r.appendChild(top);
      // One person leading every stock reads as a list about them: a name
      // not yet shown leads when the stock has one (the order stays the
      // server's otherwise).
      var ps = shown(x), fresh = ps.filter(function (q) { return !led[q.name]; });
      if (fresh.length) ps = [fresh[0]].concat(ps.filter(function (q) { return q !== fresh[0]; }));
      var p = ps[0]; led[p.name] = true;
      ps.slice(0, 1).forEach(function (q) { person(r, q); });
      // Everyone else who made the call opens under the first, each at the
      // same size (Nimrod, 2026-12-17: the small Also-expects-a-rise
      // line left it unclear why one name led and the others were small).
      if (ps.length > 1) {
        var k = ps.length - 1, inner = el("div", "more-rows"), word = DIR[dir === "split" ? "up" : dir];
        var lbl = dir === "split" ? "Show " + k + " more" : "Show " + k + " more who " + (k === 1 ? "expects a " : "expect a ") + word;
        inner.hidden = true;
        ps.slice(1).forEach(function (q) { var box = el("div", "person"); person(box, q); inner.appendChild(box); });
        var b = el("button", "more", lbl);
        b.type = "button";
        b.setAttribute("aria-expanded", "false");
        b.addEventListener("click", function () {
          inner.hidden = !inner.hidden;
          b.textContent = inner.hidden ? lbl : "Show fewer";
          b.setAttribute("aria-expanded", String(!inner.hidden));
          reportSize();
        });
        r.appendChild(inner);
        r.appendChild(b);
      }
      rows.appendChild(r);
      chips.push(askChip("Who has been right about " + x.ticker + "?"));
    });
    if (!drawn.length) rows.appendChild(el("div", "partial", "No forecaster with a proven record has an open call here."));
    // No "Also:" list of other stocks: a dense list without who or why
    // (Nimrod, 2026-12-16). The reply can name more stocks when asked.
    if (chips.length) { var ab = el("div", "asks"); ab.appendChild(chips[0]); rows.appendChild(ab); }
    card.appendChild(rows);
    // A Wall St feed that is behind is said once, in the small print (asOf).
    card.appendChild(footer(d.eidolum_url, "Open top calls on Eidolum", d, FINE_NOW_SHORT));
  }

  function render(d) {
    while (card.firstChild) card.removeChild(card.firstChild);
    HALF_SAID = false; NO_FLAG = false;
    if (!d || typeof d !== "object") return;
    try {
      if (isNum(d.call_id) && typeof d.seal === "string" && d.what_a_seal_shows) renderVerify(d);
      else if (d.video && typeof d.found === "boolean") renderVideo(d);
      else if (isNum(d.open_calls_decided) && Array.isArray(d.calls)) renderSoon(d);
      else if (Array.isArray(d.sources) && d.leaders) renderShowdown(d);
      else if (Array.isArray(d.compared) && d.compared.length === 2) renderCompare(d);
      else if (d.stock && d.forecaster) renderCheck(d);
      else if (d.accuracy && d.forecaster) renderProfile(d);
      else if (Array.isArray(d.holdings) && d.portfolio) renderPortfolio(d);
      else if (Array.isArray(d.stocks) && d.how_chosen && d.direction) renderNow(d);
      else if (d.ticker && d.call_counts) renderTicker(d);
      else if (Array.isArray(d.rows) && d.filters && d.ranked_on) renderBoard(d);
      else if (d.period && d.checked && Array.isArray(d.latest_checked_calls)) renderRecent(d);
      else if (d.period && Array.isArray(d.forecasters)) renderWatch(d);
      else if (Array.isArray(d.matches) && typeof d.query === "string") renderSearch(d);
      else if (isNum(d.forecasters_tracked) && isNum(d.calls_tracked)) renderOverview(d);
      // G4: the answer's own one-line result, first under the title. The
      // portfolio card has its own top lines and search its own title.
      var h0 = card.firstChild;
      if (typeof d.answer === "string" && d.answer && h0 && h0.querySelector && h0.querySelector("h1") && !card.querySelector(".lede")
          && !(Array.isArray(d.holdings) && d.portfolio) && !Array.isArray(d.matches))
        card.insertBefore(el("div", "lede", d.answer), h0.nextSibling);
    } catch (e) {
      // A card that cannot be drawn says so in one line; the answer in the chat is unaffected.
      while (card.firstChild) card.removeChild(card.firstChild);
      card.appendChild(el("div", "partial", "This card could not be drawn. The answer has the record."));
      if (window.console && console.error) console.error("Eidolum card: " + e);
    }
    reportSize();
  }

  // The one next step that fits the error; none when the error already says
  // what to do (a wrong tip is worse than none: live 2026-12-16 a bad sector
  // got "Try a full name or a ticker such as NVDA").
  function errorTip(why) {
    if (/took too long|in time|rebuilt|being built|unavailable|busy|rate limit|HTTP \d|try again (later|in a minute|shortly)|could not (reach|check)/i.test(why))
      return /ask again|try again|wait a minute/i.test(why) ? null : "Ask again in a minute.";
    if (/use one of|try |pass |check the|paste /i.test(why)) return null;
    if (/same forecaster/i.test(why)) return "Ask about two different forecasters.";
    if (/sector/i.test(why)) return "Try a sector such as Technology, Healthcare or Energy.";
    if (/date|period|year/i.test(why)) return "Try a year such as 2025, or a start and an end date.";
    if (/video|link|url/i.test(why)) return "Paste the link of one YouTube video.";
    if (/ticker|symbol|no calls on/i.test(why)) return "Try a US ticker such as NVDA.";
    if (/no forecaster|not found|did you mean|match a forecaster|unknown name/i.test(why)) return "Try the full name, or the firm\u2019s name.";
    return null;
  }

  // A tool error: a title and the error's own sentences, one row each, never
  // cut mid-sentence (GR7). The reply says what went wrong.
  var ERROR_ROWS = 6;
  function showError(p) {
    while (card.firstChild) card.removeChild(card.firstChild);
    card.setAttribute("aria-label", "Eidolum");
    card.appendChild(logo());
    var why = p && p.content && p.content[0] && typeof p.content[0].text === "string" ? p.content[0].text.replace(/^Error executing tool \w+:\s*/, "") : "";
    // The request page link goes on a button, not in the text.
    var link = (why.match(/https:\/\/mcp\.eidolum\.com\/request#\S+/) || [])[0];
    if (link) link = link.replace(/[.,;)]+$/, "");
    why = why.replace(/[^.!?]*The user can ask Eidolum to add it here[^:]*:\s*\S+/g, "");
    // The error text is written for the model: keep tool and field names
    // (eidolum_search_forecasters, date_from) off the card.
    why = why.replace(/\bdate_from\b/g, "the start date").replace(/\bdate_to\b/g, "the end date")
      .replace(/\s*\([^)]*\b[a-z]+_[a-z_]+\b[^)]*\)/g, "");
    // Near names may come with an id and a note for the assistant: neither is for the card.
    why = why.replace(/, id \d+/g, "");
    var parts = (why.match(/[^.!?]+(?:[.!?]+|$)/g) || []).map(function (x) { return x.trim(); }).filter(function (x) {
      return x && !/\b[a-z]+_[a-z_]+\b/.test(x) && !/Ask the user/.test(x) && !/^https?:/.test(x)
        && !/^The user can ask/.test(x);
    });
    // A miss gets a plain title (red team carry-over: the unknown-symbol card had none).
    // A near-name miss names what was typed in its title; the sentences that
    // only say "not found" again are dropped.
    var nm = why.match(/No exact match for '([^']+)'\./);
    var notFound = /^(No forecaster '|Eidolum has no forecaster matching|None of these names match)/;
    var head = nm ? "No exact match for \u201C" + nm[1] + "\u201D"
      : /No one by that name in Eidolum/.test(why) ? "No one by that name in Eidolum"
      : /has no calls on|not a ticker symbol|Pass a plain symbol/.test(why) ? "Not a stock Eidolum has"
      : /no forecaster|No forecaster|None of these names/.test(why) ? "Not found in Eidolum" : null;
    if (nm || /No one by that name/.test(why))
      parts = parts.filter(function (x) { return !notFound.test(x) && !/^No exact match for/.test(x) && !/^No one by that name/.test(x); });
    if (head) { card.appendChild(el("h1", "", head)); card.setAttribute("aria-label", "Eidolum: " + head); }
    var box = el("div", "lines");
    var shown = 0;
    parts.forEach(function (x) {
      if (shown >= ERROR_ROWS) return;
      var near = /^Near names, not the same person:\s*(.*?)\.?$/.exec(x);
      if (near) {
        box.appendChild(el("div", "who-line", "Near names, not the same person"));
        near[1].split(/;\s*/).forEach(function (n) { if (n) box.appendChild(el("div", "new-call", n)); });
      } else {
        box.appendChild(el("div", shown ? "split" : "partial", x));
      }
      shown++;
    });
    if (!shown) box.appendChild(el("div", "partial", "Eidolum could not answer this one. The reply says why."));
    card.appendChild(box);
    var tip = errorTip(parts.join(" "));
    if (tip) card.appendChild(el("div", "split", tip));
    if (link && requestOk(link)) {
      var rq = el("button", "link", "Ask Eidolum to add it");
      rq.type = "button";
      rq.addEventListener("click", function () { open(link); });
      var rw = el("div", "req"); rw.appendChild(rq); card.appendChild(rw);
    }
    reportSize();
  }
  // While the tool runs: one quiet line, replaced by the card.
  function showPending() {
    if (card.firstChild) return;
    card.appendChild(logo());
    card.appendChild(el("div", "pending", "Checking the record\u2026"));
    reportSize();
  }

  function fromResult(p) {
    if (!p || p.isError) return null;
    if (p.structuredContent && typeof p.structuredContent === "object") return p.structuredContent;
    var text = p.content && p.content[0] && p.content[0].text;
    try { return typeof text === "string" ? JSON.parse(text) : null; } catch (e) { return null; }
  }

  var lastH = -1;
  function reportSize() {
    if (!ready) return;
    var h = Math.ceil(document.documentElement.getBoundingClientRect().height);
    if (h === lastH) return;
    lastH = h;
    post({ method: "ui/notifications/size-changed", params: { width: Math.ceil(document.documentElement.scrollWidth), height: h } });
  }
  if (window.ResizeObserver) new ResizeObserver(reportSize).observe(document.documentElement);

  window.addEventListener("message", function (event) {
    var m = event.data;
    if (event.source !== host || !m || m.jsonrpc !== "2.0") return;
    if (m.id !== undefined && !m.method && asking[m.id]) {
      var cb = asking[m.id]; delete asking[m.id];
      cb(!m.error && !(m.result && m.result.isError));
      return;
    }
    if (m.id === 1 && m.result) {
      if (m.result.hostCapabilities && m.result.hostCapabilities.openLinks === false) linksOn = false;
      applyContext(m.result.hostContext);
      ready = true;
      post({ method: "ui/notifications/initialized" });
      reportSize();
      return;
    }
    if (m.method === "ui/notifications/tool-result") {
      if (m.params && m.params.isError) showError(m.params);
      else render(fromResult(m.params));
    }
    else if (m.method === "ui/notifications/tool-input") showPending();
    else if (m.method === "ui/notifications/host-context-changed") applyContext(m.params);
    else if (m.method && m.id !== undefined) post({ id: m.id, result: {} });  // e.g. teardown, ping
  });

  if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches)
    document.documentElement.dataset.theme = "dark";
  post({ id: 1, method: "ui/initialize", params: {
    appInfo: { name: "eidolum-scorecard", version: "1.0.0" },
    appCapabilities: {},
    protocolVersion: "2026-01-26"
  } });
})();
</script>
</body>
</html>
"""

# The brand font goes in as data: the page still makes no network requests.
CARD_HTML = CARD_HTML.replace("/*FONTS*/", FONT_CSS, 1)
