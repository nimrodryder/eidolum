"""The visual scorecard some AI apps show next to the answer (MCP Apps).

Apps that support MCP Apps (Claude, ChatGPT, VS Code and others) load this
page in a sandboxed frame and hand it the same result the assistant gets from
eidolum_get_forecaster, eidolum_check_call, eidolum_compare,
eidolum_ticker_calls or eidolum_leaderboard. Apps that do not support it
ignore it; the tools answer exactly the same either way.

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
  --bg: var(--color-background-primary, #ffffff);
  --ink: var(--color-text-primary, #16181d);
  --ink2: var(--color-text-secondary, #5b6068);
  --line: var(--color-border-secondary, rgba(11, 11, 11, .12));
  --track: rgba(11, 11, 11, .08);
  --gold: #9a7417;
  --good: #0aac23; --warn: #fbb315; --bad: #dc3c3d;
  --up: #006c10; --down: #b3262a;
  color-scheme: light;
}
:root[data-theme="dark"] {
  --bg: var(--color-background-primary, #0d0f13);
  --ink: var(--color-text-primary, #e8e6e1);
  --ink2: var(--color-text-secondary, #9aa0a8);
  --line: var(--color-border-secondary, rgba(255, 255, 255, .12));
  --track: rgba(255, 255, 255, .10);
  --gold: #d4a843;
  --up: #53c556; --down: #f0706f;
  color-scheme: dark;
}
* { box-sizing: border-box; }
html, body { margin: 0; background: transparent; }
body { font: 14px/1.45 var(--font-sans, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif); color: var(--ink); }
#card { background: var(--bg); border: 1px solid var(--line); border-radius: 12px; padding: 16px; max-width: 560px; }
#card:empty { display: none; }
.brand { font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: var(--gold); font-weight: 600; }
h1 { font-size: 18px; line-height: 1.25; margin: 2px 0 0; font-weight: 600; overflow-wrap: anywhere; }
.sub { color: var(--ink2); font-size: 13px; margin-top: 2px; }
.hero { display: flex; align-items: baseline; gap: 10px; margin: 14px 0 2px; flex-wrap: wrap; }
.hero b { font-size: 48px; line-height: 1; font-weight: 600; }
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
.bar .r { background: var(--good); } .bar .c { background: var(--warn); } .bar .w { background: var(--bad); }
.bar.meter { background: var(--track); border-radius: 4px; gap: 0; }
.bar.meter i { background: var(--gold); }
.bar.none { background: var(--track); border-radius: 4px; }
.split { color: var(--ink2); font-size: 12px; }
.split .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin: 0 4px 0 0; }
.split span + span { margin-left: 10px; }
.partial { color: var(--ink2); font-size: 12px; margin-top: 2px; }
.fine { color: var(--ink2); font-size: 12px; margin-top: 12px; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-top: 14px; }
.tile { border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; }
.tile .label { color: var(--ink2); font-size: 12px; }
.tile .value { font-size: 22px; font-weight: 600; line-height: 1.2; margin-top: 2px; }
.tile .value.up { color: var(--up); } .tile .value.down { color: var(--down); }
.tile .foot { color: var(--ink2); font-size: 12px; margin-top: 2px; }
.caution { margin-top: 12px; font-size: 12px; color: var(--ink2); border-left: 3px solid var(--warn); padding: 2px 0 2px 8px; }
.footer { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-top: 14px; flex-wrap: wrap; }
.footer small { color: var(--ink2); font-size: 11px; }
button.link { font: inherit; font-size: 13px; font-weight: 600; color: var(--gold); background: none; border: 1px solid var(--line); border-radius: 8px; padding: 6px 10px; cursor: pointer; }
button.link:hover, button.link:focus-visible { border-color: var(--gold); outline: none; }
.cols { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 14px; }
.col { border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; min-width: 0; }
.col .who { font-weight: 600; overflow-wrap: anywhere; }
.col .meta { color: var(--ink2); font-size: 12px; }
.col .big { font-size: 30px; font-weight: 600; line-height: 1.1; margin-top: 6px; }
.col .big.up { color: var(--up); } .col .big.down { color: var(--down); }
.col .lbl { color: var(--ink2); font-size: 12px; margin-top: 8px; }
.col.lead { border-color: var(--gold); }
h2 { font-size: 13px; font-weight: 600; margin: 16px 0 0; color: var(--ink2); }
.btns { display: flex; gap: 8px; flex-wrap: wrap; }
@media (max-width: 420px) { .cols { grid-template-columns: 1fr; } }
</style>
</head>
<body>
<div id="card" role="group" aria-label="Eidolum scorecard"></div>
<script>
(function () {
  "use strict";
  var host = window.parent, card = document.getElementById("card");
  var ready = false, nextId = 2;
  var SITE = "https://www.eidolum.com";

  function post(msg) { msg.jsonrpc = "2.0"; host.postMessage(msg, "*"); }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }
  function isNum(x) { return typeof x === "number" && isFinite(x); }
  function pct(x) { return isNum(x) ? x.toFixed(1) + "%" : "n/a"; }
  function signed(x) { return (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x).toFixed(1) + "%"; }
  function calls(n, what) { return n + " " + (n === 1 ? what.replace("calls", "call") : what); }
  function period(p) { return String(p || "").replace(/_/g, " "); }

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
  function row(name, block, note, bare) {
    var r = el("div", "row"), top = el("div", "top");
    top.appendChild(el("span", "name", name));
    var n = block && isNum(block.scored_calls) ? block.scored_calls : null;
    var val = el("span", "val");
    if (n && bare) {
      val.appendChild(el("small", "", calls(n, "calls")));
    } else if (n) {
      val.appendChild(document.createTextNode(pct(block.accuracy_pct) + " "));
      // A capped count is a floor, not the period's total: show it as "500+".
      val.appendChild(el("small", "", "on " + (block.coverage_note ? n + "+ calls" : calls(n, "calls"))));
    } else {
      val.appendChild(el("small", "", note || "no checked calls"));
    }
    top.appendChild(val);
    r.appendChild(top);
    var bar = el("div", "bar");
    var hasSplit = n && isNum(block.right) && isNum(block.close) && isNum(block.wrong);
    if (hasSplit) {
      [["r", block.right, "right"], ["c", block.close, "close"], ["w", block.wrong, "wrong"]].forEach(function (p) {
        if (p[1] > 0) { var s = el("i", p[0]); s.style.flex = p[1] + " 1 0"; s.title = p[1] + " " + p[2]; bar.appendChild(s); }
      });
      bar.setAttribute("role", "img");
      bar.setAttribute("aria-label", block.right + " right, " + block.close + " close, " + block.wrong + " wrong");
    } else if (n && isNum(block.accuracy_pct)) {
      bar.className = "bar meter";
      var f = el("i"); f.style.width = Math.max(0, Math.min(100, block.accuracy_pct)) + "%"; bar.appendChild(f);
    } else {
      bar.className = "bar none";
    }
    r.appendChild(bar);
    if (hasSplit) {
      var split = el("div", "split");
      [["good", block.right, "right"], ["warn", block.close, "close"], ["bad", block.wrong, "wrong"]].forEach(function (p) {
        var s = el("span"), d = el("i", "dot"); d.style.background = "var(--" + p[0] + ")";
        s.appendChild(d); s.appendChild(document.createTextNode(p[1] + " " + p[2])); split.appendChild(s);
      });
      if (n < 10) split.appendChild(el("span", "", "\u26A0 too few to judge"));
      r.appendChild(split);
    } else if (n && n < 10) {
      r.appendChild(el("div", "split", "\u26A0 too few to judge"));
    }
    return r;
  }

  function tile(label, value, foot, tone) {
    var t = el("div", "tile");
    t.appendChild(el("div", "label", label));
    t.appendChild(el("div", "value" + (tone ? " " + tone : ""), value));
    if (foot) t.appendChild(el("div", "foot", foot));
    return t;
  }

  function tiles(ret, retPeriod, up) {
    var box = el("div", "tiles");
    if (ret && isNum(ret.avg_13_week_return_above_sp500_pct)) {
      var a = ret.avg_13_week_return_above_sp500_pct;
      box.appendChild(tile("Up calls vs S&P 500, 13 weeks", (a > 0 ? "▲ " : a < 0 ? "▼ " : "") + signed(a),
        "average of " + calls(ret.up_calls_measured, "up calls") + (retPeriod ? ", " + period(retPeriod) : ""),
        a > 0 ? "up" : a < 0 ? "down" : ""));
    }
    if (up && isNum(up.direction_right_pct) && isNum(up.always_up_pct)) {
      box.appendChild(tile("Direction right", pct(up.direction_right_pct),
        "vs " + pct(up.always_up_pct) + " for always saying up (" + calls(up.calls, "calls") + ")"));
    }
    return box.children.length ? box : null;
  }

  function header(title, sub) {
    var h = el("div");
    h.appendChild(el("div", "brand", "Eidolum · checked track record"));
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

  function footer(url, label) {
    var f = el("div", "footer");
    if (typeof url === "string" && (url === SITE || url.indexOf(SITE + "/") === 0)) {
      var b = el("button", "link", label + " ↗");
      b.type = "button";
      b.addEventListener("click", function () { post({ id: nextId++, method: "ui/open-link", params: { url: url } }); });
      f.appendChild(b);
    }
    f.appendChild(el("small", "", "Past accuracy does not predict future results. Not investment advice."));
    return f;
  }

  function caution(texts) {
    var t = texts.filter(Boolean);
    return t.length ? el("div", "caution", "⚠ " + t[0]) : null;
  }

  function renderProfile(d) {
    var f = d.forecaster || {}, acc = d.accuracy || {}, career = acc.career || {};
    card.appendChild(header(f.name || "Forecaster", who(f)));
    if (career.scored_calls) {
      var hero = el("div", "hero");
      hero.appendChild(el("b", "", pct(career.accuracy_pct)));
      hero.appendChild(el("span", "", "accuracy on " + calls(career.scored_calls, "scored calls")));
      card.appendChild(hero);
    }
    var rows = el("div", "rows");
    rows.appendChild(row("Whole career", career, null, true));
    if (acc.last_2_years) rows.appendChild(row("Last 2 years", acc.last_2_years));
    if (acc.last_12_months) rows.appendChild(row("Last 12 months", acc.last_12_months));
    if ((acc.last_2_years || {}).coverage_note || (acc.last_12_months || {}).coverage_note)
      rows.appendChild(el("div", "partial", "+ Only their latest scored calls were counted, so each period has more."));
    card.appendChild(rows);
    var r = d.return_vs_sp500 || {};
    var key = r.last_2_years && isNum(r.last_2_years.avg_13_week_return_above_sp500_pct) ? "last_2_years" : "career";
    var t = tiles(r[key], key, d.vs_always_saying_up);
    if (t) card.appendChild(t);
    var c = caution([career.sample_warning, (r[key] || {}).sample_warning, (d.vs_always_saying_up || {}).sample_warning]);
    if (c) card.appendChild(c);
    card.appendChild(footer(f.eidolum_url, "Open on Eidolum"));
  }

  function renderCheck(d) {
    var f = d.forecaster || {}, s = d.stock || {}, here = d.on_this_stock, o = d.overall || {};
    card.appendChild(header((f.name || "Forecaster") + " on " + (s.ticker || "this stock"),
      [s.company, who(f)].filter(Boolean).join(" · ")));
    var rows = el("div", "rows");
    rows.appendChild(row("On " + (s.ticker || "this stock"), here || null, here ? "no checked calls" : "not available"));
    if (here && here.same_direction_calls && here.scored_calls)
      rows.appendChild(row("Their " + here.same_direction_calls.direction + " calls on it", here.same_direction_calls));
    if (d.in_this_sector) rows.appendChild(row(d.in_this_sector.sector + " stocks", d.in_this_sector));
    if (o.accuracy) rows.appendChild(row("All stocks", o.accuracy));
    card.appendChild(rows);
    var ret = o.return_vs_sp500;
    var t = tiles(ret, ret && ret.period, o.vs_always_saying_up);
    if (t) card.appendChild(t);
    var thin = here && here.scored_calls > 0 && here.evidence !== "solid"
      ? "Only " + calls(here.scored_calls, "checked calls") + " on " + s.ticker + ": too few to show skill on this stock."
      : null;
    var c = caution([thin, (o.accuracy || {}).sample_warning]);
    if (c) card.appendChild(c);
    card.appendChild(footer(f.eidolum_url, "Open on Eidolum"));
  }

  function openBtn(url, label) {
    if (typeof url !== "string" || !(url === SITE || url.indexOf(SITE + "/") === 0)) return null;
    var b = el("button", "link", label + " ↗");
    b.type = "button";
    b.addEventListener("click", function () { post({ id: nextId++, method: "ui/open-link", params: { url: url } }); });
    return b;
  }

  // Two forecasters side by side; the side that leads on accuracy gets a gold border.
  function renderCompare(d) {
    var A = d.compared[0] || {}, B = d.compared[1] || {}, fa = A.forecaster || {}, fb = B.forecaster || {};
    var leads = d.leads || {};
    card.appendChild(header((fa.name || "First") + " vs " + (fb.name || "Second"),
      (d.sector ? d.sector + " stocks" : "All stocks")));
    var cols = el("div", "cols");
    [A, B].forEach(function (S) {
      var f = S.forecaster || {}, acc = S.accuracy || {}, ret = S.return_vs_sp500 || {};
      var c = el("div", "col" + (leads.accuracy && leads.accuracy === f.name ? " lead" : ""));
      c.appendChild(el("div", "who", f.name || ""));
      var m = who(f); if (m) c.appendChild(el("div", "meta", m));
      c.appendChild(el("div", "big", acc.scored_calls ? pct(acc.accuracy_pct) : "n/a"));
      c.appendChild(el("div", "meta", acc.scored_calls ? "accuracy on " + calls(acc.scored_calls, "calls") : "no checked calls"));
      c.appendChild(row("", acc, null).querySelector(".bar"));
      var a = ret.avg_13_week_return_above_sp500_pct;
      c.appendChild(el("div", "lbl", "Up calls vs S&P 500, 13 weeks"));
      c.appendChild(el("div", "big" + (isNum(a) ? (a > 0 ? " up" : a < 0 ? " down" : "") : ""), isNum(a) ? signed(a) : "n/a"));
      if (isNum(ret.up_calls_measured)) c.appendChild(el("div", "meta", calls(ret.up_calls_measured, "up calls") + ", last 2 years"));
      cols.appendChild(c);
    });
    card.appendChild(cols);
    var h = d.head_to_head;
    if (h && h.stocks_both_called) {
      card.appendChild(el("h2", "", "On the " + h.stocks_both_called + (h.stocks_both_called === 1 ? " stock" : " stocks") + " both called"));
      var rows = el("div", "rows");
      rows.appendChild(row(fa.name || "First", h.first));
      rows.appendChild(row(fb.name || "Second", h.second));
      card.appendChild(rows);
    }
    var lead = el("div", "split");
    lead.style.marginTop = "12px";
    lead.textContent = "Leads: accuracy " + (leads.accuracy || "n/a") + " · return " + (leads.return_vs_sp500 || "n/a") +
      (leads.head_to_head_accuracy ? " · head-to-head " + leads.head_to_head_accuracy : "");
    card.appendChild(lead);
    var thin = [A, B].filter(function (S) { return ((S.accuracy || {}).scored_calls || 0) < 30; }).length
      ? "At least one side rests on few calls: luck can explain a gap like this." : null;
    var c = caution([thin, d.sector_note]);
    if (c) card.appendChild(c);
    var f = el("div", "footer"), btns = el("div", "btns");
    [openBtn(fa.eidolum_url, fa.name || "First"), openBtn(fb.eidolum_url, fb.name || "Second")].forEach(function (b) { if (b) btns.appendChild(b); });
    f.appendChild(btns);
    f.appendChild(el("small", "", "Past accuracy does not predict future results. Not investment advice."));
    card.appendChild(f);
  }

  // One stock: who was right most on it. Lists Wall St analysts only (a row
  // whose source is unknown is left out), best record first as the server
  // ordered them, with the same right / close / wrong bar as a profile.
  var TICKER_ROWS = 5;
  function renderTicker(d) {
    var t = String(d.ticker), cc = d.call_counts || {};
    var min = isNum(d.most_accurate_min_calls) ? d.most_accurate_min_calls : 10;
    card.appendChild(header(t, [d.company, d.sector].filter(Boolean).join(" \u00B7 ")));
    card.appendChild(el("h2", "", "Who was right most on " + t));
    var listed = Array.isArray(d.wall_st_most_accurate_on_this_ticker) ? d.wall_st_most_accurate_on_this_ticker
      : Array.isArray(d.most_accurate_on_this_ticker) ? d.most_accurate_on_this_ticker : [];
    var best = listed.filter(function (b) { return b && b.source === "Wall St" && b.name; }).slice(0, TICKER_ROWS);
    var rows = el("div", "rows");
    best.forEach(function (b, i) {
      rows.appendChild(row((i + 1) + ". " + b.name + (b.firm ? " \u00B7 " + b.firm : ""), {
        scored_calls: b.scored_calls_on_this_ticker, accuracy_pct: b.accuracy_on_this_ticker_pct,
        right: b.right, close: b.close, wrong: b.wrong
      }));
    });
    if (!best.length)
      rows.appendChild(el("div", "partial", "No Wall St analyst has " + min + " or more checked calls on " + t + " yet, so nobody is ranked on it."));
    card.appendChild(rows);
    var box = el("div", "tiles");
    if (isNum(cc.total))
      box.appendChild(tile("Calls on " + t, String(cc.total), isNum(cc.open) ? cc.open + " still open" : null));
    if (isNum(cc.up_pct))
      box.appendChild(tile("Said up", pct(cc.up_pct), isNum(cc.down_pct) ? pct(cc.down_pct) + " said down" : null));
    if (box.firstChild) card.appendChild(box);
    if (best.length)
      card.appendChild(el("div", "fine", "Wall St analysts with " + min + " or more checked calls on " + t + ". A long record outranks a short lucky streak."));
    card.appendChild(footer(d.eidolum_url, "Open " + t + " on Eidolum"));
  }

  // The leaderboard: the first five Wall St analysts in the order the server
  // ranked them. The number on the right is the one the order rests on
  // (13-week return against the S&P 500, or accuracy); the bar is accuracy.
  var BOARD_ROWS = 5;
  function boardRow(i, b, onReturn, down) {
    var r = el("div", "row"), top = el("div", "top");
    top.appendChild(el("span", "name", (i + 1) + ". " + b.name));
    var ret = b.return_vs_sp500 || {};
    var a = down ? ret.avg_13_week_lag_of_stock_vs_sp500_pct : ret.avg_13_week_return_above_sp500_pct;
    var n = down ? ret.down_calls_measured : ret.up_calls_measured;
    var val = el("span", "val");
    if (onReturn && isNum(a)) {
      // Down calls: the figure is how far the stock fell behind the index, so positive is good.
      val.appendChild(el("b", a > 0 ? "up" : a < 0 ? "down" : "", down ? Math.abs(a).toFixed(1) + "%" : signed(a)));
      val.appendChild(el("small", "", down ? (a < 0 ? " ahead of S&P 500" : " behind S&P 500") : " vs S&P 500"));
    } else if (isNum(b.accuracy_pct) && b.scored_calls) {
      val.appendChild(document.createTextNode(pct(b.accuracy_pct) + " "));
      val.appendChild(el("small", "", "right"));
    } else {
      val.appendChild(el("small", "", "no checked calls"));
    }
    top.appendChild(val);
    r.appendChild(top);
    r.appendChild(row("", b, null).querySelector(".bar"));
    var bits = [];
    if (b.scored_calls) bits.push((onReturn ? pct(b.accuracy_pct) + " right on " : "") + calls(b.scored_calls, "checked calls"));
    if (onReturn && isNum(a) && isNum(n)) bits.push("return from " + calls(n, down ? "down calls" : "up calls"));
    else if (!onReturn && isNum(a)) bits.push(signed(a) + " vs S&P 500 on " + calls(n, down ? "down calls" : "up calls"));
    var few = (onReturn && isNum(n) && n < 30) || (!onReturn && b.scored_calls < 30);
    if (few) bits.push("\u26A0 few calls");
    r.appendChild(el("div", "split", bits.join(" \u00B7 ")));
    return { node: r, few: few };
  }

  function renderBoard(d) {
    var f = d.filters || {}, per = d.period;
    var down = d.ranked_on === "return_on_down_calls", onReturn = down || d.ranked_on === "return_on_up_calls";
    var where = [f.sector ? f.sector + " stocks" : "All sectors"];
    if (per) where.push(per.label || (per.from + " to " + per.to));
    if (f.timeframe && f.timeframe !== "any") where.push(f.timeframe + "-term calls");
    if (down) where.push("down calls");
    card.appendChild(header("Top Wall St analysts", where.join(" \u00B7 ")));
    var listed = Array.isArray(d.wall_st_top) ? d.wall_st_top : [];
    var best = listed.filter(function (b) { return b && b.name; }).slice(0, BOARD_ROWS);
    if (best.length) card.appendChild(el("h2", "", onReturn
      ? (down ? "Ranked by how far their down calls fell behind the S&P 500" : "Ranked by how far their up calls beat the S&P 500")
      : "Ranked by share of calls right"));
    var rows = el("div", "rows"), few = false;
    best.forEach(function (b, i) { var x = boardRow(i, b, onReturn, down); few = few || x.few; rows.appendChild(x.node); });
    if (!best.length)
      rows.appendChild(el("div", "partial", f.source === "youtube" || f.source === "x"
        ? "This card lists Wall St analysts only. The full list is in the answer."
        : "No Wall St analyst has enough checked calls for this view."));
    card.appendChild(rows);
    if (best.length) {
      // Without a period the return covers the last 2 years and accuracy every checked call.
      card.appendChild(el("div", "fine", "Wall St analysts only. " + (onReturn
        ? "Each " + (down ? "down" : "up") + " call is measured over the same 13 weeks against the S&P 500. " +
          (per ? "Counts results that came in during the period." : "Return: calls from the last 2 years. Accuracy: all their checked calls here.")
        : "Accuracy is the share of checked calls that were right" + (per ? ", among calls checked in the period." : "."))));
      var c = caution([few ? "Some of these rest on few calls: luck can explain a result like this." : null]);
      if (c) card.appendChild(c);
    }
    card.appendChild(footer(d.eidolum_url, "Open the leaderboard on Eidolum"));
  }

  function render(d) {
    while (card.firstChild) card.removeChild(card.firstChild);
    if (!d || typeof d !== "object") return;
    try {
      if (Array.isArray(d.compared) && d.compared.length === 2) renderCompare(d);
      else if (d.stock && d.forecaster) renderCheck(d);
      else if (d.accuracy && d.forecaster) renderProfile(d);
      else if (d.ticker && d.call_counts) renderTicker(d);
      else if (Array.isArray(d.rows) && d.filters && d.ranked_on) renderBoard(d);
    } catch (e) {
      while (card.firstChild) card.removeChild(card.firstChild);
    }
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
    if (m.id === 1 && m.result) {
      applyContext(m.result.hostContext);
      ready = true;
      post({ method: "ui/notifications/initialized" });
      reportSize();
      return;
    }
    if (m.method === "ui/notifications/tool-result") render(fromResult(m.params));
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
