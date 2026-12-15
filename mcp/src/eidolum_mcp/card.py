"""The visual scorecard some AI apps show next to the answer (MCP Apps).

Apps that support MCP Apps (Claude, ChatGPT, VS Code and others) load this
page in a sandboxed frame and hand it the same result the assistant gets from
a tool, and the page draws the card that fits that result: a forecaster's
record, a call check, a comparison, a stock, a portfolio, a YouTube video,
calls decided soon, Wall St vs YouTube vs X, the leaderboard, what
top-ranked forecasters are calling now, what was checked lately, a watchlist,
search matches or the overview. Apps that do not support it ignore it; the
tools answer exactly the same either way.

Two kinds of card. A card for something the user named (a forecaster, a
comparison, a watchlist, a search, a video) shows what was asked, whatever
its source. A card that picks names itself (leaderboard, stock, portfolio,
calls now, checked lately, decided soon) lists Wall St analysts only.

The page is one self-contained file: no network requests, no external
scripts, fonts or images. It only draws numbers that already passed the
allowlist in shape.py, and every value is written as text (never as HTML).
Links open through the host app and only if they point to eidolum.com.
"""

from __future__ import annotations

CARD_URI = "ui://eidolum/scorecard.html"

CARD_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Eidolum scorecard</title>
<style>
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
  --good: #107932; --close: #8f8f8f; --bad: #c72b2a;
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
  --good: #5b9d66; --close: #737373; --bad: #dd6d63;
  --up: var(--ink); --down: var(--ink);
  color-scheme: dark;
}
* { box-sizing: border-box; }
html, body { margin: 0; background: transparent; }
body { font: 14px/1.45 var(--font-sans, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif); color: var(--ink); font-variant-numeric: tabular-nums; }
#card { background: var(--bg); border: 1px solid var(--line); border-radius: 12px; padding: 16px; max-width: 560px; overflow-wrap: anywhere; }
#card:empty { display: none; }
.brand { font-size: 12px; letter-spacing: .08em; text-transform: uppercase; color: var(--ink); font-weight: 600; }
h1 { font-size: 18px; line-height: 1.25; margin: 2px 0 0; font-weight: 600; overflow-wrap: anywhere; }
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
.bar { display: flex; gap: 2px; height: 8px; margin: 6px 0 4px; }
.bar i { display: block; border-radius: 4px; min-width: 3px; }
.bar .r { background: var(--good); } .bar .c { background: var(--close); } .bar .w { background: var(--bad); }
.bar.meter { background: var(--track); border-radius: 4px; gap: 0; }
.bar.meter i { background: var(--accent); }
.bar.none { background: var(--track); border-radius: 4px; }
.split { color: var(--ink2); font-size: 13px; }
.who-line { color: var(--ink); font-size: 13px; font-weight: 600; margin-top: 6px; }
.split .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin: 0 4px 0 0; }
.split span:not(.nb) + span:not(.nb) { margin-left: 10px; }
.split > span { white-space: nowrap; }
.row > .split:has(> .dot), .row > .split > span { white-space: nowrap; }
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
details.more, details.how { margin-top: 0; }
details.more > summary, details.how > summary { cursor: pointer; color: var(--ink); font-size: 13px; font-weight: 600; min-height: 44px; display: flex; align-items: center; list-style: none; }
details.more > summary::-webkit-details-marker, details.how > summary::-webkit-details-marker { display: none; }
details.more > summary::before, details.how > summary::before { content: "+"; display: inline-block; width: 16px; }
details[open].more > summary::before, details[open].how > summary::before { content: "\2212"; }
details.more > summary:focus-visible, details.how > summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
details.how > div { color: var(--ink); font-size: 13px; display: grid; gap: 6px; padding-bottom: 4px; }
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
button.ask { font: inherit; font-size: 13px; font-weight: 600; color: var(--ink); background: var(--track); border: 1px solid transparent; border-radius: 22px; padding: 8px 12px; min-height: 44px; cursor: pointer; justify-self: start; }
.asks { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
button.ask:hover { border-color: var(--ink2); }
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
h2 { font-size: 13px; font-weight: 600; margin: 16px 0 0; color: var(--ink2); }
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
  function linkOk(url) { return typeof url === "string" && (url === SITE || url.indexOf(SITE + "/") === 0); }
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
    var b = el("button", "name", text + " \u2197");
    b.type = "button";
    b.setAttribute("aria-label", text + ", open on Eidolum");
    b.addEventListener("click", function () { open(url); });
    return b;
  }
  function isNum(x) { return typeof x === "number" && isFinite(x); }
  function pct(x) { return isNum(x) ? x.toFixed(1) + "%" : "n/a"; }
  function signed(x) { return (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x).toFixed(1) + "%"; }
  function fmt(n) { return isNum(n) ? n.toLocaleString("en-US") : "n/a"; }
  function calls(n, what) { return fmt(n) + " " + (n === 1 ? what.replace("calls", "call") : what); }
  function period(p) { return String(p || "").replace(/_/g, " "); }
  // "Technology stocks", but plain "Crypto".
  function sectorLabel(s) { return /^crypto/i.test(s) ? "Crypto" : s + " stocks"; }
  // A right / close / wrong block whose count is called calls_checked.
  function tally(b) {
    if (!b) return null;
    return { scored_calls: isNum(b.scored_calls) ? b.scored_calls : b.calls_checked,
             accuracy_pct: b.accuracy_pct, right: b.right, close: b.close, wrong: b.wrong };
  }
  function span(text) { return text ? " to " + text : ""; }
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

  // One record: name on the left, accuracy on the right, a right/close/wrong bar below.
  // Under 10 calls the bar is shown but flagged: it is anecdote, not a record.
  function row(name, block, note, bare, url) {
    var r = el("div", "row"), top = el("div", "top");
    top.appendChild(nameNode(name, url));
    var n = block && isNum(block.scored_calls) ? block.scored_calls : null;
    var val = el("span", "val");
    if (n && bare) {
      val.appendChild(el("small", "", calls(n, "calls")));
    } else if (n && (n < 10 || !isNum(block.accuracy_pct)) && isNum(block.right)) {
      // Under 10 calls a percentage says too much: "2 of 8 right".
      val.appendChild(document.createTextNode(fmt(block.right) + " of " + fmt(n) + " "));
      val.appendChild(el("small", "", "Right" + (block.close ? ", " + fmt(block.close) + " Close" : "")));
    } else if (n) {
      val.appendChild(document.createTextNode(pct(block.accuracy_pct) + " "));
      // A capped count is a floor, not the period's total: show it as "500+".
      val.appendChild(el("small", "", "on " + (block.coverage_note ? fmt(n) + "+ calls" : calls(n, "calls"))));
    } else {
      val.appendChild(el("small", "", note || "no checked calls"));
    }
    top.appendChild(val);
    r.appendChild(top);
    // The bar only where the right / close / wrong counts are known: a bare
    // accuracy needs no gauge, the number says it.
    var hasSplit = n && isNum(block.right) && isNum(block.close) && isNum(block.wrong);
    // Under 10 calls no bar: a bar on a handful of calls looks like a record.
    if (hasSplit && n >= 10) r.appendChild(splitBar(block));
    if (hasSplit) {
      var split = el("div", "split");
      var closeLbl = HALF_SAID ? "Close" : "Close (counts half)";
      if (block.close) HALF_SAID = true;
      [["good", block.right, "Right"], ["close", block.close, closeLbl], ["bad", block.wrong, "Wrong"]].filter(function (p) { return p[1] > 0 || p[0] === "good"; }).forEach(function (p) {
        var s = el("span"), d = el("i", "dot"); d.style.background = "var(--" + p[0] + ")";
        s.appendChild(d); s.appendChild(document.createTextNode(fmt(p[1]) + " " + p[2])); split.appendChild(s);
      });
      if (sampleFlag(n)) split.appendChild(el("span", "", sampleFlag(n)));
      r.appendChild(split);
    } else if (sampleFlag(n)) {
      r.appendChild(el("div", "split", sampleFlag(n)));
    }
    return r;
  }

  var NO_FLAG = false, HALF_SAID = false;
  function underHalf(acc) { return isNum(acc) && acc < 50 ? "\u26A0\u00A0under\u00A0half\u00A0right" : ""; }
  function sampleFlag(n) {
    return NO_FLAG ? "" : !isNum(n) || n <= 0 ? "" : n < 10 ? "\u26A0\u00A0too\u00A0few\u00A0to\u00A0judge" : n < 30 ? "\u26A0\u00A0small\u00A0sample" : "";
  }
  // Company names come in the filer's casing ("SERVICENOW, INC.", "Amazon.Com Inc").
  function company(nm) {
    nm = String(nm || "");
    if (nm && nm === nm.toUpperCase() && /[A-Z]{3}/.test(nm))
      nm = nm.toLowerCase().replace(/\b([a-z])/g, function (m) { return m.toUpperCase(); });
    return nm.replace(/\.Com\b/g, ".com");
  }

  function splitBar(block) {
    var bar = el("div", "bar");
    [["r", block.right, "Right"], ["c", block.close, "Close"], ["w", block.wrong, "Wrong"]].forEach(function (p) {
      if (p[1] > 0) { var s = el("i", p[0]); s.style.flex = p[1] + " 1 0"; s.title = fmt(p[1]) + " " + p[2]; bar.appendChild(s); }
    });
    bar.setAttribute("role", "img");
    bar.setAttribute("aria-label", block.right + " Right, " + block.close + " Close, " + block.wrong + " Wrong");
    return bar;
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
    if (ret && isNum(ret.avg_13_week_return_above_sp500_pct)) {
      var a = ret.avg_13_week_return_above_sp500_pct;
      box.appendChild(plainRow("Their calls to rise vs the S&P 500", signed(a), null,
        "average 13 weeks after each call · " + calls(ret.up_calls_measured, "calls to rise") + (retPeriod ? " · " + period(retPeriod) : "")));
    }
    if (up && isNum(up.direction_right_pct) && isNum(up.always_up_pct)) {
      box.appendChild(plainRow("Direction only (rise or fall)", pct(up.direction_right_pct), null,
        "Saying \u201Crise\u201D every time would be right " + pct(up.always_up_pct) + "; they were " + Math.abs(up.direction_right_pct - up.always_up_pct).toFixed(1) + " points " + (up.direction_right_pct >= up.always_up_pct ? "higher" : "lower") + " \u00B7 " + calls(up.calls, "rise-or-fall calls") + (up.period === "last_2_years" ? " \u00B7 last 2 years" : up.period === "career" ? " \u00B7 whole career" : "")));
    }
    return box.children.length ? box : null;
  }

  // Rows past the first few wait behind "Show N more": the card stays short.
  function more(rows, items, n, draw, noun) {
    items.slice(0, n).forEach(function (x, i) { rows.appendChild(draw(x, i)); });
    if (items.length > n) {
      var inner = el("div", "more-rows"), lbl = "Show " + (items.length - n) + " more " + (noun || "");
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
  // Method notes and small-print cautions fold under "How to read this".
  function how(texts, label) {
    var t = texts.filter(Boolean);
    if (!t.length) return null;
    var dt = el("details", "how"), inner = el("div");
    dt.appendChild(el("summary", "", label || "How to read this"));
    t.forEach(function (x) { inner.appendChild(el("div", "", x)); });
    dt.appendChild(inner);
    return dt;
  }

  function header(title, sub) {
    var h = el("div");
    card.setAttribute("aria-label", "Eidolum: " + title);
    h.appendChild(el("div", "brand", "Eidolum \u00B7 on the record"));
    h.appendChild(el("h1", "", title));
    if (sub) h.appendChild(el("div", "sub", sub));
    return h;
  }

  function who(f) {
    var bits = [];
    if (f.source) bits.push(f.source);
    if (f.firm) bits.push(f.firm);
    if (f.still_active === false) bits.push("no new calls lately");
    return bits.join(" · ");
  }

  var CLOSE_NOTE = "Close: near the mark but not Right. Accuracy counts a close call as half. ";
  var FINE = "Close: near the mark but not Right. Accuracy counts a close call as half. Not investment advice.";
  var FINE_NOW = "Close: near the mark but not Right. Accuracy counts a close call as half. A good record does not make the next call right. Not investment advice.";
  // "Data through Dec 14, 2026 (Wall St), Dec 15, 2026 (YouTube, X)."
  function asOf(d, srcs) {
    var fr = (d && Array.isArray(d.data_freshness) ? d.data_freshness : []).filter(function (f) { return f && f.source && f.updated_through && (!srcs || !srcs.length || srcs.indexOf(f.source) >= 0); });
    if (!fr.length) return "";
    var by = [], seen = {};
    fr.forEach(function (f) { if (!seen[f.updated_through]) { seen[f.updated_through] = []; by.push(f.updated_through); } seen[f.updated_through].push(f.source); });
    return "Data through " + by.map(function (u) { return u + "\u00A0(" + seen[u].join(",\u00A0") + ")"; }).join(", ") + ". ";
  }
  function footer(url, label, d, fine, srcs) {
    // Ask chips sit in one place on every card: last, just above the footer.
    [].slice.call(card.querySelectorAll(".asks")).forEach(function (a) { card.appendChild(a); });
    var f = el("div", "footer");
    // Every card ends the same way: a button, then the small print.
    var b = openBtn(url, label) || openBtn("https://www.eidolum.com", "Open Eidolum");
    if (b) f.appendChild(b);
    var sm = el("small"), a = asOf(d, srcs);
    if (a) sm.appendChild(el("span", "asof", a));
    var txt = fine || FINE;
    // The Close definition only where a Close result is on the card.
    var hasClose = /(^|[^A-Za-z])Close(?![a-z])/.test(card.textContent), fold = card.querySelector("details.how > div");
    if (!hasClose || fold) txt = txt.replace(CLOSE_NOTE, "");
    if (hasClose && fold && !/Close/.test(fold.textContent)) fold.insertBefore(el("div", "", CLOSE_NOTE.trim()), fold.firstChild);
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
    // The big number needs a real record behind it: under 10 calls the row
    // below shows the split with its "too few to judge" mark instead.
    if (career.scored_calls >= 10) {
      var hero = el("div", "hero");
      hero.appendChild(el("b", "", pct(career.accuracy_pct)));
      hero.appendChild(el("span", "", "right over their whole career" + (underHalf(career.accuracy_pct) ? " \u00B7 " + underHalf(career.accuracy_pct) : "")));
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
    }).join(" \u00B7 ") + "." : null;
    var r = d.return_vs_sp500 || {};
    var key = r.last_2_years && isNum(r.last_2_years.avg_13_week_return_above_sp500_pct) ? "last_2_years" : "career";
    if (secLine) card.appendChild(el("div", "split", secLine));
    var t = tiles(r[key], key, d.vs_always_saying_up);
    if (t) { card.appendChild(el("h2", "", "Against two simple yardsticks")); card.appendChild(t); }
    var c = how(["Accuracy counts every checked call. The S&P 500 line counts only calls to rise, 13 weeks after each. \u201CDirection only\u201D counts calls that said rise or fall and checks only the direction; saying \u201Crise\u201D every time is the simple yardstick to beat.", career.sample_warning, (r[key] || {}).sample_warning, (d.vs_always_saying_up || {}).sample_warning]);
    if (c) card.appendChild(c);
    if (f.name) { var fb0 = el("div", "asks"); fb0.appendChild(askChip("What is " + f.name + " calling now?")); card.appendChild(fb0); }
    card.appendChild(footer(f.eidolum_url, "Open " + (f.name || "the record") + " on Eidolum", d, null, f.source ? [f.source] : null));
  }

  function renderCheck(d) {
    var f = d.forecaster || {}, s = d.stock || {}, here = d.on_this_stock, o = d.overall || {};
    var T = s.ticker || "this stock";
    card.appendChild(header((f.name || "Forecaster") + " on " + T,
      [s.company, who(f)].filter(Boolean).join(" · ")));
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
      onIt.appendChild(el("div", "split", "First call " + here.first_call_date + " · " + (openN || "none open")));
    rows.appendChild(onIt);
    var sec = d.in_this_sector, ret = o.return_vs_sp500;
    if (o.accuracy) {
      var ev = row("All their calls, every stock", o.accuracy);
      if (sec && typeof sec.sector === "string" && sec.sector && isNum(sec.accuracy_pct))
        ev.appendChild(el("div", "split", sectorLabel(sec.sector) + ": " + pct(sec.accuracy_pct) + " on " + calls(sec.scored_calls, "checked calls")));
      if (ret && isNum(ret.avg_13_week_return_above_sp500_pct))
        ev.appendChild(el("div", "split", "Calls to rise: " + signed(ret.avg_13_week_return_above_sp500_pct) + " vs the S&P 500 after 13 weeks, on " + calls(ret.up_calls_measured, "calls to rise")));
      rows.appendChild(ev);
    }
    card.appendChild(rows);
    var c = how(["Right, Close and Wrong count calls whose time window has ended. Under 10 calls the card shows counts, not a percentage.",
      (o.accuracy || {}).sample_warning]);
    if (c) card.appendChild(c);
    if (f.name && s.ticker) { var kb = el("div", "asks"); kb.appendChild(askChip("Who else is calling " + s.ticker + " now?")); card.appendChild(kb); }
    card.appendChild(footer(f.eidolum_url, "Open " + (f.name || "the record") + " on Eidolum", d, null, f.source ? [f.source] : null));
  }

  function openBtn(url, label) {
    if (!linkOk(url) || !label) return null;
    var b = el("button", "link", label + " \u2197");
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
    function line(label, cells) {
      var tr = el("tr"), th = el("th", "", label); th.setAttribute("scope", "row"); tr.appendChild(th);
      cells.forEach(function (c) { var td = el("td"); if (c[0]) td.appendChild(el("b", "", c[0])); [].concat(c[1] || []).forEach(function (x) { td.appendChild(el("small", "", x)); }); tr.appendChild(td); });
      body.appendChild(tr);
    }
    line("Right", [A, B].map(function (S) {
      var acc = S.accuracy || {};
      return acc.scored_calls ? [pct(acc.accuracy_pct), "on " + calls(acc.scored_calls, "checked calls") + ((sampleFlag(acc.scored_calls) ? " " + sampleFlag(acc.scored_calls) : "") + (underHalf(acc.accuracy_pct) ? " " + underHalf(acc.accuracy_pct) : "")).replace(/\u00A0/g, " ")] : ["n/a", "no checked calls"];
    }));
    line("Results", [A, B].map(function (S) {
      var acc = S.accuracy || {};
      return isNum(acc.right) && isNum(acc.close) && isNum(acc.wrong) ? ["", [fmt(acc.right) + " Right", fmt(acc.close) + " Close", fmt(acc.wrong) + " Wrong"]] : ["", "n/a"];
    }));
    line("Calls to rise vs the S&P 500", [A, B].map(function (S) {
      var ret = S.return_vs_sp500 || {}, a = ret.avg_13_week_return_above_sp500_pct;
      return [isNum(a) ? signed(a) : "n/a", isNum(ret.up_calls_measured) && ret.up_calls_measured ? "average after 13 weeks \u00B7 " + calls(ret.up_calls_measured, "calls") + ", last 2 years" : "none measured"];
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
        return /even/i.test(v) ? what + ": about even." : what + ": " + v + " ahead" + (nums ? " (" + nums + ")" : "") + ".";
      }
      var ra = (A.return_vs_sp500 || {}).avg_13_week_return_above_sp500_pct, rb = (B.return_vs_sp500 || {}).avg_13_week_return_above_sp500_pct;
      var lede = [said("Accuracy", leads.accuracy),
        isNum(ra) && isNum(rb) && ra < 0 && rb < 0 && leads.return_vs_sp500 && !/even/i.test(leads.return_vs_sp500)
          ? "Calls to rise: both trailed the S&P 500, " + leads.return_vs_sp500 + " by less (" + (leads.return_vs_sp500 === fb.name ? signed(rb) + " vs " + signed(ra) : signed(ra) + " vs " + signed(rb)) + ")."
          : said("Calls to rise vs the S&P 500", leads.return_vs_sp500, isNum(ra) && isNum(rb) ? (leads.return_vs_sp500 === fb.name ? signed(rb) + " vs " + signed(ra) : signed(ra) + " vs " + signed(rb)) : null),
        said("On stocks both called", leads.head_to_head_accuracy)].filter(Boolean);
      if (lede.length) card.appendChild(el("div", "lede", lede.join(" ")));
    }
    // Nothing on either side is not "few calls": say there is nothing to compare.
    var thin = none
      ? "Neither has checked calls" + (d.sector ? " on " + sectorLabel(d.sector) : "") + ", so there is nothing to compare here."
      : [A, B].filter(function (S) { return ((S.accuracy || {}).scored_calls || 0) < 30; }).length
        ? "Small sample: at least one side has fewer than 30 checked calls, so the gap may not hold." : null;
    var c = none ? caution([thin]) : how(["Accuracy counts every checked call. The S&P 500 row counts only calls to rise, 13 weeks after each, over the last 2 years.", thin, d.sector_note]);
    if (c) card.appendChild(c);
    if (fa.name && fb.name && !none) { var cb = el("div", "asks"); cb.appendChild(askChip("What are " + fa.name + " and " + fb.name + " calling now?")); card.appendChild(cb); }
    var f = el("div", "footer"), btns = el("div", "btns");
    [openBtn(fa.eidolum_url, "Open " + (fa.name || "first") + " on Eidolum"), openBtn(fb.eidolum_url, "Open " + (fb.name || "second") + " on Eidolum")].forEach(function (b) { if (b) btns.appendChild(b); });
    f.appendChild(btns);
    var sm = el("small"), a = asOf(d), fold = card.querySelector("details.how > div");
    if (a) sm.appendChild(el("span", "asof", a));
    if (fold) fold.insertBefore(el("div", "", CLOSE_NOTE.trim()), fold.firstChild);
    addText(sm, fold ? FINE.replace(CLOSE_NOTE, "") : FINE);
    f.appendChild(sm);
    card.appendChild(f);
  }

  // One stock: who was right most on it. Lists Wall St analysts only (a row
  // whose source is unknown is left out), best record first as the server
  // ordered them, with the same right / close / wrong bar as a profile.
  var TICKER_ROWS = 5, TICKER_SHOWN = 3;
  function renderTicker(d) {
    var t = String(d.ticker), cc = d.call_counts || {};
    var min = isNum(d.most_accurate_min_calls) ? d.most_accurate_min_calls : 10;
    card.appendChild(header(t, [d.company, d.sector].filter(Boolean).join(" · ")));
    // One line on all calls on the stock: how many, which way, how many still open.
    if (isNum(cc.total)) {
      var mix = isNum(cc.up_pct) && !cc.up && !cc.down && cc.neutral ? "all hold"
        : isNum(cc.up_pct) ? Math.round(cc.up_pct) + "% rise" + (isNum(cc.down_pct) ? ", " + Math.round(cc.down_pct) + "% fall, " + Math.max(0, 100 - Math.round(cc.up_pct) - Math.round(cc.down_pct)) + "% hold" : "") : null;
      card.appendChild(el("div", "lede", calls(cc.total, "calls") + " on " + t + (mix ? ": " + mix : "") + (isNum(cc.open) ? " · " + fmt(cc.open) + " still open" : "") + "."));
    }
    var now0 = d.top_ranked_forecasters_now;

    card.appendChild(el("h2", "", "Most right Wall St forecasters on " + t + " (" + min + "+ checked calls each" + (d.most_accurate_order ? "; who called it in the last year first" : "") + ")"));
    var all = Array.isArray(d.most_accurate_on_this_ticker) ? d.most_accurate_on_this_ticker : [];
    var listed = Array.isArray(d.wall_st_most_accurate_on_this_ticker) ? d.wall_st_most_accurate_on_this_ticker : all;
    // A Wall St row the answer already lists in full points to it by place.
    listed = listed.map(function (b) { return b && isNum(b.same_as_row) && all[b.same_as_row - 1] ? all[b.same_as_row - 1] : b; });
    var best = listed.filter(function (b) { return b && b.source === "Wall St" && b.name; }).slice(0, TICKER_ROWS);
    var top1 = best.length && isNum(best[0].accuracy_on_this_ticker_pct) ? best[0].accuracy_on_this_ticker_pct : null;
    var higher = top1 === null ? 0 : all.filter(function (b) { return b && b.source && b.source !== "Wall St" && b.accuracy_on_this_ticker_pct > top1; }).length;
    var short = best.length && best.every(function (b) { return !(b.scored_calls_on_this_ticker >= 30); });
    var cav = [short ? "\u26A0 All small samples: under 30 checked calls each." : null,
      higher ? higher + " from YouTube or X rank" + (higher === 1 ? "s" : "") + " above this list (names in the reply)." : null].filter(Boolean).join(" ");
    if (cav) card.appendChild(el("div", "partial", cav));
    if (short) NO_FLAG = true;
    var rows = el("div", "rows");
    more(rows, best, TICKER_SHOWN, function (b, i) {
      var r = row(b.name + (b.firm ? " · " + b.firm : ""), {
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
        ? "Of the forecasters whose calls to rise beat the S&P 500 most, " + now.up + " have an open call that " + t + " will rise and " + now.down + " that it will fall. One forecaster is one opinion."
        : "None of the forecasters who beat the S&P 500 most has an open call on " + t + " right now.";
    if (nowLine) card.appendChild(el("div", "partial", nowLine));
    var c = how([best.length ? "Wall St forecasters with " + min + " or more checked calls on " + t + (d.most_accurate_order ? ", those who called it in the last year first" : "") + ". Longer records count for more than short streaks." : null,
      best.length ? d.most_accurate_list_note : null]);
    if (c) card.appendChild(c);
    var tb0 = el("div", "asks"); tb0.appendChild(askChip("Who is calling " + t + " now?")); card.appendChild(tb0);
    card.appendChild(footer(d.eidolum_url, "Open " + t + " on Eidolum", d, null, ["Wall St"]));
  }

  // The leaderboard: the first five Wall St analysts in the order the server
  // ranked them. On a return board the bold figure is their average against
  // the S&P 500 and the line below gives the figure the order rests on (the
  // average pulled toward zero for few calls), so the order never looks wrong.
  var BOARD_ROWS = 5;
  function boardRow(i, b, onReturn, down) {
    var r = el("div", "row"), top = el("div", "top");
    var nm = el("span", "name");
    nm.appendChild(document.createTextNode((i + 1) + ". "));
    nm.appendChild(nameNode(b.name, b.eidolum_url));
    top.appendChild(nm);
    var ret = b.return_vs_sp500 || {};
    var a = down ? ret.avg_13_week_lag_of_stock_vs_sp500_pct : ret.avg_13_week_return_above_sp500_pct;
    var n = down ? ret.down_calls_measured : ret.up_calls_measured;
    var val = el("span", "val");
    var rk = ret.ranked_as_return_pct;
    if (onReturn && isNum(rk)) {
      // The bold figure is the one the order follows: the average, weighted for how many calls it rests on.
      val.appendChild(el("b", "", down ? Math.abs(rk).toFixed(1) + "%" : signed(rk)));
      val.appendChild(el("small", "", " adjusted"));
    } else if (onReturn && isNum(a)) {
      // Down calls: the figure is how far the stock fell behind the index, so positive is good.
      val.appendChild(el("b", "", down ? Math.abs(a).toFixed(1) + "%" : signed(a)));
      val.appendChild(el("small", "", down ? (a < 0 ? " ahead of S&P 500" : " behind S&P 500") : " vs S&P 500"));
    } else if (isNum(b.accuracy_pct) && b.scored_calls) {
      val.appendChild(el("b", "", pct(b.accuracy_pct)));
      val.appendChild(el("small", "", " accuracy"));
    } else {
      val.appendChild(el("small", "", "no checked calls"));
    }
    top.appendChild(val);
    r.appendChild(top);
    var nn = onReturn ? n : b.scored_calls, few = !!sampleFlag(nn);
    var bits = [];
    if (onReturn && isNum(n)) {
      bits.push("on " + calls(n, down ? "calls to fall" : "calls to rise"));
    } else if (!onReturn && b.scored_calls) {
      bits.push("on " + calls(b.scored_calls, "checked calls"));

    }
    if (onReturn && isNum(b.accuracy_pct)) bits.push(pct(b.accuracy_pct) + (BOARD_SECTOR ? " right on " + BOARD_SECTOR : " right overall") + (underHalf(b.accuracy_pct) ? " " + underHalf(b.accuracy_pct) : ""));
    if (few) bits.push(sampleFlag(nn));
    r.appendChild(el("div", "split", bits.join(" \u00B7 ")));
    return { node: r, few: few };
  }

  var BOARD_SECTOR = "";
  function renderBoard(d) {
    var f = d.filters || {}, per = d.period;
    BOARD_SECTOR = f.sector ? sectorLabel(f.sector).toLowerCase() : "";
    var down = d.ranked_on === "return_on_down_calls", onReturn = down || d.ranked_on === "return_on_up_calls";
    var where = [f.sector ? sectorLabel(f.sector) : "All sectors"];
    if (per && (per.label || (per.from && per.to))) where.push(per.label || (per.from + " to " + per.to));
    if (f.timeframe && f.timeframe !== "any") where.push(f.timeframe + "-term calls");
    // A board asked for down calls counts down calls only, also when it is ranked by accuracy.
    if (down || f.direction === "down") where.push("calls to fall");
    else if (onReturn) where.push("calls to rise");
    if (onReturn && !(per && (per.label || (per.from && per.to)))) where.push("last 2 years");
    card.appendChild(header(onReturn
      ? (down ? "Wall St forecasters best at calling a fall" : "Wall St forecasters who beat the S&P 500 most")
      : "Wall St analysts with the highest accuracy", where.join(" \u00B7 ")));
    // A board asked for YouTube or X counts calls from that source only, so
    // nobody on it is listed as a Wall St analyst, whatever the rows say.
    var other = f.source === "youtube" || f.source === "x";
    var listed = !other && Array.isArray(d.wall_st_top) ? d.wall_st_top : [];
    // A Wall St row the answer already lists in full points to it by rank.
    var full = Array.isArray(d.rows) ? d.rows : [];
    listed = listed.map(function (b) {
      if (!b || !isNum(b.same_as_row)) return b;
      var r = full.filter(function (x) { return x && x.id === b.id; })[0];
      return r || b;
    });
    var best = listed.filter(function (b) { return b && b.name; }).slice(0, BOARD_ROWS);
    var ranked = best.some(function (b) { return b.return_vs_sp500 && isNum(b.return_vs_sp500.ranked_as_return_pct); });
    if (best.length && onReturn) card.appendChild(el("div", "lede", ranked
      ? (down ? "How far the stock fell behind the S&P 500 13 weeks after each call, adjusted so a few lucky calls count less." : "Gain over the S&P 500 13 weeks after each call, adjusted so a few lucky calls count less.")
      : (down ? "How far the stock fell behind the S&P 500 13 weeks after each call, on average." : "Average gain over the S&P 500 13 weeks after each call.")));
    var rows = el("div", "rows"), few = false;
    more(rows, best, 3, function (b, i) { var x = boardRow(i, b, onReturn, down); few = few || x.few; return x.node; }, "forecasters");
    if (!best.length)
      rows.appendChild(el("div", "partial", other
        ? "This card lists Wall St analysts only. The full list is in the answer."
        : "No Wall St analyst has enough checked calls for this view."));
    card.appendChild(rows);
    if (best.length) {
      // A narrower word than the sector ("chips" on the Technology board) comes first.
      // A list that went below 30 checked calls says so (the API's own sentence).
      var c = how([onReturn
        ? (ranked ? "Plain averages: " + best.map(function (b) { var q = b.return_vs_sp500 || {}, v = down ? q.avg_13_week_lag_of_stock_vs_sp500_pct : q.avg_13_week_return_above_sp500_pct; return isNum(v) ? b.name + " " + (down ? Math.abs(v).toFixed(1) + "%" : signed(v)) : null; }).filter(Boolean).join(", ") + ". Adjusted: the average pulled toward zero by an amount that shrinks as calls add up, so 10 lucky calls cannot top 100 steady ones. The list is in this order. " : "") +
          (per ? "Counts results that came in during the period." : (BOARD_SECTOR ? "Gains count calls to rise from the last 2 years. \u201CRight on " + BOARD_SECTOR + "\u201D counts their checked calls in that sector." : "Gains count calls to rise from the last 2 years. \u201CRight overall\u201D counts all their checked calls; the reply gives the count."))
        : "Accuracy: share of checked calls that were right" + (per ? ", among calls checked in the period." : "."),
        d.sector_note, d.list_note, few ? "Small sample: some of these rest on fewer than 30 calls." : null]);
      if (c) card.appendChild(c);
    }
    // The chip pairs the top two who are right at least half the time: it should not spotlight a weak record.
    var pair = best.filter(function (b) { return b && b.name && !underHalf(b.accuracy_pct); }).slice(0, 2);
    if (pair.length === 2) { var bb = el("div", "asks"); bb.appendChild(askChip("Compare " + pair[0].name + " and " + pair[1].name)); card.appendChild(bb); }
    card.appendChild(footer(d.eidolum_url, "Open the ranking on Eidolum", d, null, ["Wall St"]));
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
  function renderRecent(d) {
    var per = d.period || {}, wall = function (x) { return x && x.source === "Wall St"; };
    card.appendChild(header("Checked in the last " + (isNum(per.days) ? (per.days === 1 ? "day" : per.days + " days") : "days"),
      "Wall St calls whose result came in" + (per.from ? ", " + per.from + span(endAt(per.to, d)) : "")));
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
        list.appendChild(row(b.name + (b.firm ? " \u00B7 " + b.firm : ""), tally(b), null, false, b.eidolum_url));
      });
      card.appendChild(list);
    }
    var latest = (Array.isArray(d.latest_checked_calls) ? d.latest_checked_calls : []).filter(function (c) {
      return wall(c) && c.ticker && c.result;
    }).slice(0, RECENT_CALLS);
    if (latest.length) {
      card.appendChild(el("h2", "", "Latest results"));
      var box = el("div", "lines");
      latest.forEach(function (c) {
        var line = el("div", "split"), dot = el("i", "dot");
        dot.style.background = "var(--" + (c.result === "right" ? "good" : c.result === "close" ? "close" : "bad") + ")";
        line.appendChild(dot);
        addText(line, ((c.forecaster || {}).name || "Someone") + " said " + c.ticker + " would " + (DIR[c.direction] || c.direction || "move") + ": ");
        line.appendChild(el("b", "", cap(c.result)));
        if (c.call_date) addText(line, " \u00B7 call\u00A0made\u00A0" + c.call_date);
        box.appendChild(line);
      });
      card.appendChild(box);
    }
    var hr = how(["Results that came in during these days: calls whose time window ended. Right, Close and Wrong are counted as on every card. A few days show what just happened, not who is skilled."]);
    if (hr) card.appendChild(hr);
    var strong = names.filter(function (b) { return tally(b).accuracy_pct >= 50; })[0];
    var rb = el("div", "asks"); rb.appendChild(askChip(strong ? "What is " + strong.name + " calling now?" : "Which Wall St forecasters have the best record over 2 years?")); card.appendChild(rb);
    card.appendChild(footer(d.eidolum_url, "Open recent results on Eidolum", d, null, ["Wall St"]));
  }

  // The forecasters the user follows: what got a result and what is new.
  var WATCH_ROWS = 6;
  function renderWatch(d) {
    var per = d.period || {}, all = d.forecasters.filter(Boolean), shown = all.slice(0, WATCH_ROWS);
    card.appendChild(header("Your watchlist", (per.from ? per.from + span(endAt(per.to, d)) + " · " : "") +
      all.length + (all.length === 1 ? " forecaster" : " forecasters")));
    // The answer first: what got a result in the period, and how many new calls came in.
    var R = 0, C = 0, W = 0, N = 0;
    all.forEach(function (f) { var ch = f.checked || {}; R += ch.right || 0; C += ch.close || 0; W += ch.wrong || 0; N += (f.new_calls || {}).count || 0; });
    card.appendChild(el("div", "lede", (R + C + W ? calls(R + C + W, "results") + ": " + R + " Right, " + C + " Close, " + W + " Wrong" : "No results in this period") +
      " · " + (N ? calls(N, "new calls") : "no new calls") + "."));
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
        r.appendChild(el("div", "split", "No new calls · last call " + f.last_call_date + gapAfter(f.last_call_date, d, fo.source)));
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
    var c = how(["Results: calls whose time window ended in the period, so their outcome became known then. New: calls made in the period; most are still open. A few weeks of results say little about skill."]);
    if (c) card.appendChild(c);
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
    if (m.length < 2 || m.some(function (x) { return asked.indexOf(plain(x.name)) >= 0; })) return;
    card.appendChild(header("Forecasters matching “" + String(d.query).trim() + "”",
      m.length + " found" + (d.searched_as ? " · searched as “" + String(d.searched_as) + "”" : "")));
    var rows = el("div", "rows");
    m.slice(0, SEARCH_ROWS).forEach(function (x) {
      var n = isNum(x.scored_calls) ? x.scored_calls : 0;
      rows.appendChild(plainRow(x.name, n && isNum(x.accuracy_pct) ? pct(x.accuracy_pct) : null,
        n ? (isNum(x.accuracy_pct) ? "on " : "") + calls(n, "calls") : "no checked calls",
        [x.source, x.firm, x.last_call_date ? "last call " + x.last_call_date : null,
         sampleFlag(n) || null].filter(Boolean).join(" \u00B7 "), x.eidolum_url));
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
    var ho = how(["A call is checked once its time window ends: Right, Close (near the mark, counts half) or Wrong. Open calls are not scored yet."]);
    if (ho) card.appendChild(ho);
    card.appendChild(footer(d.eidolum_url, "How scoring works"));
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
    if (lc.is_open) return what + " \u00B7 still open";
    return what + (lc.result ? " \u00B7 " + cap(lc.result) : "");
  }
  function renderPortfolio(d) {
    var all = d.holdings.filter(function (h) { return h && h.ticker; });
    var p = d.portfolio || {};
    card.appendChild(header("Your holdings on Eidolum",
      all.length + (all.length === 1 ? " holding" : " holdings") + " · who called them, and how it went"));
    card.appendChild(el("div", "lede", "Under each stock: the Wall St forecaster most right on it."));
    var rows = el("div", "rows"), missing = [], few = false, pchips = [];
    var drawn = all.slice(0, PORTFOLIO_ROWS).filter(function (h) {
      if (h.coverage === "not_in_eidolum" || h.coverage === "not_a_symbol") { missing.push(String(h.ticker)); return false; }
      return true;
    });
    var allSmall = drawn.length > 1 && drawn.every(function (h) {
      var w = (Array.isArray(h.most_accurate_wall_st) ? h.most_accurate_wall_st : []).filter(function (b) { return b && b.source === "Wall St" && b.name; })[0];
      return !w || !(w.scored_calls_on_this_ticker >= 30);
    });
    if (allSmall) { card.appendChild(el("div", "partial", "\u26A0 All small samples: under 30 checked calls each.")); NO_FLAG = true; }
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
      if (said) r.appendChild(el("div", "split", said));
      if (cov === "could_not_load") {
        r.appendChild(el("div", "split", "Could not be loaded this time. Ask again in a minute."));
      } else if (!wall.length) {
        r.appendChild(el("div", "split", cov === "no_wall_st"
          ? "No Wall St analyst has enough checked calls on it to rank."
          : "Too few checked calls on it to rank anyone."));
      } else {
        var b = wall[0], n = b.scored_calls_on_this_ticker;
        var who = row(b.name + (b.firm ? " \u00B7 " + b.firm : ""), {
          scored_calls: n, accuracy_pct: b.accuracy_on_this_ticker_pct,
          right: b.right, close: b.close, wrong: b.wrong
        }, null, false, b.eidolum_url);
        r.appendChild(who);
        var nc = newestCall(b.latest_call_on_this_ticker);
        if (nc) r.appendChild(el("div", "split", nc));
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
    var c = how(["Most right on it: the Wall St analyst most right on the stock (10+ checked calls on it, those who called it in the last year first) and their newest call on it.",
      few ? "Small sample: some of these records rest on fewer than 10 checked calls on the stock." : null]);
    if (c) card.appendChild(c);
    var tl = all.length === 1 ? openBtn(all[0].eidolum_url, "Open " + all[0].ticker + " on Eidolum") : null;
    card.appendChild(footer(tl ? all[0].eidolum_url : null, tl ? "Open " + all[0].ticker + " on Eidolum" : null, d, FINE_NOW));
  }

  // Wall St vs YouTube vs X. No person is named, so all three sources show.
  function renderShowdown(d) {
    var per = d.period || {};
    card.appendChild(header("Wall St vs YouTube vs X", [period(per.name), d.sector ? sectorLabel(d.sector) : ""].filter(Boolean).join(" · ")));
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
      "Open Wall St calls that reach their check date" + (per.from ? ", " + per.from + span(per.to) : "")));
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
    var rows = el("div", "rows");
    list.forEach(function (c) {
      var f = c.forecaster, rec = c.forecaster_record || {};
      var r = rec.scored_calls ? row(f.name + (f.firm ? " · " + f.firm : ""), rec) : plainRow(f.name + (f.firm ? " · " + f.firm : ""), "", "no checked calls yet");
      var line = el("div", "split");
      line.appendChild(document.createTextNode(c.ticker + (c.direction ? " " + (DIR[c.direction] || c.direction) : "") + " · checked "));
      line.appendChild(el("span", "nb", (c.check_date || "soon") + (isNum(c.days_left) ? " (" + (c.days_left === 0 ? "today" : c.days_left === 1 ? "1 day" : c.days_left + " days") + ")" : "")));
      if (c.call_date) line.appendChild(document.createTextNode(" · said " + c.call_date));
      r.appendChild(line);
      rows.appendChild(r);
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
      card.appendChild(footer(d.eidolum_url, "Open Eidolum"));
      return;
    }
    card.appendChild(header("Calls in this video", [f.name, v.published_date ? "published " + v.published_date : ""].filter(Boolean).join(" · ")));
    var iv = d.in_this_video || {}, list = (Array.isArray(d.calls) ? d.calls : []).filter(function (c) { return c && c.ticker; });
    if (!list.length) {
      card.appendChild(el("div", "partial", "No call in this video was clear enough to check."));
    } else {
      var rows = el("div", "rows");
      rows.appendChild(iv.scored_calls ? row("Checked so far", iv) : plainRow("Checked so far", "", "none yet"));
      card.appendChild(rows);
      var box = el("div", "lines");
      list.slice(0, VIDEO_CALLS).forEach(function (c) {
        var line = el("div", "split"), dot = el("i", "dot");
        dot.style.background = c.result === "right" ? "var(--good)" : c.result === "close" ? "var(--close)" : c.result === "wrong" ? "var(--bad)" : "var(--track)";
        line.appendChild(dot);
        addText(line, [c.ticker + (c.direction ? " " + (DIR[c.direction] || c.direction) : ""), c.result === "open" ? "still open" : cap(c.result), c.call_date].filter(Boolean).join(" \u00B7 "));
        box.appendChild(line);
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

  // What the top-ranked forecasters are calling now ("what is the best stock to buy").
  // It picks names itself, so the names under each stock are Wall St analysts only;
  // the stocks and the counts are the whole answer's. It reads as a record of
  // what was said, never as a list of picks: no numbering, counts in ink, and
  // the people with their record under each stock.
  var NOW_ROWS = 3, NOW_NAMES = 1;
  var NOW_TITLE = { up: "Open calls to rise from top-ranked forecasters", down: "Open calls to fall from top-ranked forecasters", split: "Where top-ranked forecasters disagree" };
  var SRC_NAME = { "Wall St": "Wall St", YouTube: "YouTube", X: "X" };
  function nowRecord(f) {
    var ret = f.return_vs_sp500 || {}, a = ret.avg_13_week_return_above_sp500_pct, bits = [];
    if (isNum(a)) bits.push("average gain " + signed(a) + " vs S&P 500" + (isNum(ret.up_calls_measured) ? " on " + calls(ret.up_calls_measured, "calls to rise") : ""));
    if (isNum(f.accuracy_pct)) bits.push(pct(f.accuracy_pct) + " right overall" + (underHalf(f.accuracy_pct) ? " " + underHalf(f.accuracy_pct) : ""));
    if (isNum(a) && sampleFlag(ret.up_calls_measured)) bits.push(sampleFlag(ret.up_calls_measured));
    return bits.join(" \u00B7 ");
  }
  function shortRecord(f) {
    return isNum(f.accuracy_pct) && f.scored_calls ? pct(f.accuracy_pct) + " on " + calls(f.scored_calls, "checked calls") + (sampleFlag(f.scored_calls) ? " " + sampleFlag(f.scored_calls) : "") : "";
  }
  function renderNow(d) {
    var dir = NOW_TITLE[d.direction] ? d.direction : "up", f = d.filters || {};
    var sub = [];
    if (f.sector) sub.push(sectorLabel(f.sector));
    if (f.source) sub.push({ wallst: "Wall St only", youtube: "YouTube only", x: "X only" }[f.source] || f.source);
    sub.push((sub.length ? "stocks" : "Stocks") + " with a Wall St name, most agreement first");
    card.appendChild(header(NOW_TITLE[dir], sub.join(" · ")));
    card.appendChild(el("div", "lede", "Top-ranked: among the 100 best average gains vs the S&P 500 on calls to rise, and right at least half the time. What they said is not a pick, and not a forecast from Eidolum."));
    var all = d.stocks.filter(function (x) { return x && x.ticker; });
    // Up to three stocks with a nameable forecaster; every other stock goes on one "Also" line.
    function named(x) { return (Array.isArray(x.forecasters) ? x.forecasters : []).some(function (p) { return p && p.name && p.source === "Wall St"; }); }
    var drawn = all.filter(named).slice(0, NOW_ROWS);
    var rest = all.filter(function (x) { return drawn.indexOf(x) < 0; });
    var rows = el("div", "rows"), one = false, chips = [];
    drawn.forEach(function (x) {
      var r = el("div", "row"), top = el("div", "top");
      top.appendChild(tickerNode(x.ticker, x.company_name ? " " + company(x.company_name) : ""));
      var val = el("span", "val");
      var up = x.top_forecasters_up || 0, dn = x.top_forecasters_down || 0;
      val.appendChild(el("small", "", dir === "split" ? up + " rise / " + dn + " fall"
        : (dir === "up" ? up : dn) + " of " + (up + dn) + " say " + DIR[dir]));
      top.appendChild(val);
      r.appendChild(top);
      var fs = (Array.isArray(x.forecasters) ? x.forecasters : []).filter(function (p) { return p && p.name; });
      var p = fs.filter(function (q) { return q.source === "Wall St"; })[0];
      if (!p) {
        r.appendChild(el("div", "split", "All from YouTube or X: the reply names them."));
        if (x.one_opinion_only) { one = true; r.appendChild(el("div", "split", "\u26A0 one forecaster only")); }
        rows.appendChild(r);
        return;
      }
      var whoLine = el("div", "top who-line");
      whoLine.appendChild(nameNode(p.name + (p.firm ? " (" + p.firm + ")" : ""), p.eidolum_url));
      var ret = p.return_vs_sp500 || {}, g = ret.avg_13_week_return_above_sp500_pct;
      r.appendChild(whoLine);
      var sc = isNum(p.scored_calls) ? p.scored_calls : null;
      var rec = sc !== null && sc < 10 && isNum(p.right)
        ? fmt(p.right) + " of " + fmt(sc) + " Right" + (p.close ? ", " + fmt(p.close) + " Close" : "")
        : isNum(p.accuracy_pct) ? pct(p.accuracy_pct) + " right" + (sc !== null ? " on " + calls(sc, "checked calls") : "") : null;
      if (rec && sc !== null && sampleFlag(sc)) rec += " " + sampleFlag(sc);
      if (rec && underHalf(p.accuracy_pct)) rec += " " + underHalf(p.accuracy_pct);
      if (isNum(g)) r.appendChild(el("div", "split", "Their past calls to rise: " + signed(g) + " on average vs the S&P 500" + (isNum(ret.up_calls_measured) ? " (" + calls(ret.up_calls_measured, "calls") + ")" : "")));
      var meta = [rec,
        p.their_call && p.their_call.call_date ? "said " + (DIR[p.their_call.direction] || "") + " " + p.their_call.call_date : null];
      r.appendChild(el("div", "split", meta.filter(Boolean).join(" · ")));
      if (x.one_opinion_only) { one = true; r.appendChild(el("div", "split", "⚠ one forecaster only")); }
      rows.appendChild(r);
      chips.push(askChip("Who has been right about " + x.ticker + "?"));
    });
    if (rest.length) rows.appendChild(el("div", "partial", "Also: " + rest.slice(0, 8).map(function (x) {
      var k = dir === "down" ? x.top_forecasters_down : x.top_forecasters_up;
      return x.ticker + (isNum(k) && dir !== "split" ? " (" + k + " of " + ((x.top_forecasters_up || 0) + (x.top_forecasters_down || 0)) + " say " + DIR[dir] + ")" : "");
    }).join(", ") + (rest.length > 8 ? " and " + (rest.length - 8) + " more" : "") + "."));
    if (all.length) rows.appendChild(el("div", "partial", "One forecaster is one opinion; the reply names everyone."));
    if (chips.length) { var ab = el("div", "asks"); ab.appendChild(chips[0]); rows.appendChild(ab); }
    if (!all.length) rows.appendChild(el("div", "partial", d.empty_note || "Nothing to show for this question right now."));
    card.appendChild(rows);
    var ws = (Array.isArray(d.data_freshness) ? d.data_freshness : []).filter(function (q) { return q && q.source === "Wall St"; })[0];
    var c0 = caution([ws && ws.is_current === false && ws.updated_through ? "Wall St calls are updated through " + ws.updated_through + ": anything said after that is not in yet." : null]);
    if (c0) card.appendChild(c0);
    var c = how(["Top-ranked: the forecasters whose calls to rise beat the S&P 500 most over 13 weeks, with at least 30 such calls and right at least half the time. “4 of 5 say rise”: of the 5 top-ranked forecasters with an open call on it, 4 said it would rise. Names on this card are Wall St forecasters (analysts and firms); the reply names the rest.",
      d.sector_note, one ? "Some of these rest on one forecaster's call: one opinion, not agreement." : null, d.partial_note]);
    if (c) card.appendChild(c);
    card.appendChild(footer(d.eidolum_url, "Open top calls on Eidolum", d, FINE_NOW));
  }

  function render(d) {
    while (card.firstChild) card.removeChild(card.firstChild);
    HALF_SAID = false; NO_FLAG = false;
    if (!d || typeof d !== "object") return;
    try {
      if (d.video && typeof d.found === "boolean") renderVideo(d);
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
    } catch (e) {
      // A card that cannot be drawn says so in one line; the answer in the chat is unaffected.
      while (card.firstChild) card.removeChild(card.firstChild);
      card.appendChild(el("div", "partial", "This card could not be drawn. The answer has the record."));
      if (window.console && console.error) console.error("Eidolum card: " + e);
    }
    reportSize();
  }

  // A tool error: one plain line instead of an empty frame. The reply says what went wrong.
  function showError(p) {
    while (card.firstChild) card.removeChild(card.firstChild);
    card.setAttribute("aria-label", "Eidolum");
    card.appendChild(el("div", "brand", "Eidolum \u00B7 on the record"));
    var why = p && p.content && p.content[0] && typeof p.content[0].text === "string" ? p.content[0].text.replace(/^Error executing tool \w+:\s*/, "") : "";
    if (why.length > 240) why = why.slice(0, 240).replace(/\s+\S*$/, "") + "\u2026";
    card.appendChild(el("div", "partial", why || "Eidolum could not answer this one. The reply says why."));
    card.appendChild(el("div", "split", /not found|no forecaster|did you mean|unknown name/i.test(why) ? "Try the full name, or the firm\u2019s name."
      : /ticker|symbol/i.test(why) ? "Try a US ticker such as NVDA."
      : /time|unavailable|try again|could not|busy/i.test(why) ? "Ask again in a minute."
      : "Try a full name or a ticker such as NVDA, or ask again."));
    reportSize();
  }
  // While the tool runs: one quiet line, replaced by the card.
  function showPending() {
    if (card.firstChild) return;
    card.appendChild(el("div", "brand", "Eidolum \u00B7 on the record"));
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
