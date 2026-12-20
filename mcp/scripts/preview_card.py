"""Preview the visual scorecard without an AI app.

Writes one HTML page that plays the host side of MCP Apps: it loads the card
in a sandboxed frame, answers its handshake and hands it real tool output
(built from the test fixtures, so no network is needed).

    python scripts/preview_card.py out.html [light|dark]
    python scripts/preview_card.py out.html light --answers sweep.out

With --answers the cards are drawn from real answers instead: the "ANSWER "
lines that scripts/live_sweep.py --answers prints. Each frame's title says
which question it answers.

Open the file in a browser, or screenshot it with headless Chrome (a frame far
below the window is not painted until it is scrolled into view).
"""

from __future__ import annotations

import asyncio
import html
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from mcp import Client  # noqa: E402

from eidolum_mcp.card import CARD_HTML  # noqa: E402
from eidolum_mcp.server import build_server  # noqa: E402
from tests.test_tools import TODAY, FakeAPI, _board_api, _nvda_body, fx  # noqa: E402
from tests.test_portfolio import _fund_body, _thin_body, _with_latest  # noqa: E402
from tests.test_watchlist_compare import act_call, profile  # noqa: E402
from tests.test_video import _profile as _video_profile, _video_body  # noqa: E402
from tests.test_decided_soon import _body as _soon_body  # noqa: E402
from tests.test_source_showdown import _body as _showdown_body  # noqa: E402
from tests.test_weekly_check import _api as _weekly_api  # noqa: E402

HOST = """<!doctype html><meta charset="utf-8"><title>Eidolum scorecard preview</title>
<style>body{margin:0;padding:16px;background:__BG__;font-family:system-ui,sans-serif}
iframe{display:block;width:100%;max-width:400px;border:0;margin:0 0 16px}</style>
<div id="frames"></div>
<script>
const CARD = __CARD__, RESULTS = __RESULTS__, THEME = "__THEME__";
window.opened = [];
RESULTS.forEach((result) => {
  const f = document.createElement("iframe");
  f.setAttribute("sandbox", "allow-scripts");
  if (result.label) f.title = result.label;
  f.srcdoc = CARD;
  document.getElementById("frames").appendChild(f);
  window.addEventListener("message", (e) => {
    if (e.source !== f.contentWindow) return;
    const m = e.data, send = (x) => f.contentWindow.postMessage({jsonrpc: "2.0", ...x}, "*");
    if (m.method === "ui/initialize")
      send({id: m.id, result: {protocolVersion: "2026-01-26", hostInfo: {name: "preview", version: "1"},
            hostCapabilities: {}, hostContext: {theme: THEME}}});
    else if (m.method === "ui/notifications/initialized") {
      send({method: "ui/notifications/tool-input", params: {arguments: {}}});
      send({method: "ui/notifications/tool-result", params: result});
    } else if (m.method === "ui/notifications/size-changed") {
      f.style.height = m.params.height + "px";
      f.dataset.height = m.params.height;  // lets a check see that the card drew itself
    }
    else if (m.method === "ui/open-link") { window.opened.push(m.params.url); send({id: m.id, result: {}}); }
  });
});
</script>"""


# Made-up names: sample cards must never put invented numbers next to real people.
NAMES = {"Nathan Race": ("Dana Whitfield", "Northbank"), "Big Bank": ("Omar Reyes", "Harbor Securities"),
         "The Swedish Investor": ("Chip Channel", None), "x_trader": ("Semis Trader", None)}


def _recent_body() -> dict:
    body = fx("scored_summary")
    for f in body["scored"]["forecasters"]:
        f["name"], f["firm"] = NAMES.get(f["name"], (f["name"], f.get("firm")))
    for c in body["scored"]["calls"]:
        c["forecaster_name"] = NAMES.get(c["forecaster_name"], (c["forecaster_name"],))[0]
    return body


def _search_rows() -> list[dict]:
    def row(i, name, platform, scored, right, last, firm=None):
        return {"id": i, "name": name, "handle": name.replace(" ", ""), "platform": platform, "firm": firm,
                "total_predictions": scored + 6, "scored_predictions": scored, "correct_predictions": right,
                "accuracy": round(right / scored * 100, 1) if scored else 0, "accuracy_basis": "three_tier",
                "most_recent": last + "T00:00:00"}
    return [row(2103, "Lena Fischer", "institutional", 212, 121, "2026-12-04", "Alder & Co"),
            row(2110, "Fischer Capital Research", "institutional", 48, 22, "2026-11-20"),
            row(2111, "Max Fischer Investing", "youtube", 17, 9, "2026-12-01"),
            row(2112, "Fischer Macro Notes", "x", 0, 0, "2026-10-12")]


def _watch_routes() -> dict:
    win = {"from": "2026-12-02", "to": "2026-12-09", "days": 7}

    def act(fid, calls, new):
        right = sum(c["outcome"] == "hit" for c in calls)
        close = sum(c["outcome"] == "near" for c in calls)
        n = len(calls)
        return {"forecaster_id": fid, "window": win, "last_call_date": "2026-12-07",
                "scored": {"scored": n, "right": right, "close": close, "wrong": n - right - close,
                           "accuracy": round((right + close / 2) / n * 100, 1) if n else None, "calls": calls},
                "new_calls": {"count": len(new), "up": sum(c["direction"] == "bullish" for c in new),
                              "down": sum(c["direction"] == "bearish" for c in new), "calls": new}}

    chip = profile(2105, "Chip Channel", 60, 8, 40)
    chip["platform"] = "youtube"
    return {
        "/api/forecaster/2101": (200, profile(2101, "Dana Whitfield", 120, 20, 60)),
        "/api/forecaster/2103": (200, profile(2103, "Lena Fischer", 100, 25, 80)),
        "/api/forecaster/2105": (200, chip),
        "/api/forecaster/2101/activity": (200, act(2101, [
            act_call(1, "NVDA", "bullish", "hit", "2026-09-01", "2026-12-08"),
            act_call(2, "AMD", "bullish", "miss", "2026-09-02", "2026-12-05"),
            act_call(3, "AVGO", "bullish", "hit", "2026-09-03", "2026-12-04"),
            act_call(4, "MU", "bearish", "near", "2026-09-03", "2026-12-03"),
        ], [act_call(5, "TSLA", "bearish", "pending", "2026-12-07", "2027-03-07")])),
        "/api/forecaster/2103/activity": (200, act(2103, [], [])),
        "/api/forecaster/2105/activity": (200, act(2105, [
            act_call(6, "PLTR", "bullish", "miss", "2026-09-05", "2026-12-06"),
        ], [act_call(7, "NVDA", "bullish", "pending", "2026-12-06", "2027-03-06"),
            act_call(8, "AMD", "bullish", "pending", "2026-12-08", "2027-03-08")])),
    }


async def results() -> list[dict]:
    api = _board_api([])  # a leaderboard where other sources hold many first places
    api.routes["/api/asset/NVDA/consensus"] = (200, _nvda_body())
    api.routes["/api/activity/scored-summary"] = (200, _recent_body())
    api.routes["/api/analysts"] = (200, _search_rows())
    api.routes.update(_watch_routes())
    check = fx("record_check")
    check["call"]["forecaster_name"] = "Dana Whitfield"
    api.routes["/api/record/check/781573"] = (200, check)
    # A call made before sealing began, and a corrected one: the other two
    # ways the verify card reads.
    early = json.loads(json.dumps(check))
    early.update(prediction_id=500000, batch_no=40, locked_at="2026-12-09T11:06:12+00:00",
                 check_day="2026-06-01T00:00:00", sealed_before_check_day=False)
    early["call"].update(prediction_date="2025-12-01T14:00:00", window_days=180, outcome="hit")
    api.routes["/api/record/check/500000"] = (200, early)
    fixed = json.loads(json.dumps(check))
    fixed.update(prediction_id=781574, status="changed")
    api.routes["/api/record/check/781574"] = (200, fixed)
    server = build_server(client_factory=api.client, today=lambda: TODAY, report_usage=False)
    out = []
    async with Client(server) as c:
        for tool, args in (
            ("eidolum_get_forecaster", {"forecaster": "1106"}),
            ("eidolum_check_call", {"forecaster": "1106", "ticker": "WAL", "direction": "up"}),
            ("eidolum_compare", {"first": "1106", "second": "8188", "sector": "chips"}),
            ("eidolum_ticker_calls", {"ticker": "NVDA"}),
            ("eidolum_leaderboard", {"sector": "tech", "year": 2025}),
            ("eidolum_recently_scored", {}),
            ("eidolum_watchlist", {"forecasters": ["2101", "2103", "2105"]}),
            ("eidolum_search_forecasters", {"query": "fischer"}),
            ("eidolum_overview", {}),
            ("eidolum_portfolio_check", {"tickers": ["NVDA", "SOFI", "SPY", "LUMI.TA", "VOO"]}),
            ("eidolum_portfolio_check", {"tickers": ["NVDA", "SOFI", "SPY", "VOO"], "days": 7}),
            ("eidolum_video_check", {"url": "https://youtu.be/Ab3_dEf-9hI"}),
            ("eidolum_decided_soon", {}),
            ("eidolum_source_showdown", {}),
            ("eidolum_top_calls_now", {}),
            ("eidolum_top_calls_now", {"direction": "split"}),
            ("eidolum_verify_call", {"call_id": 781573}),
            ("eidolum_verify_call", {"call_id": 500000}),
            ("eidolum_verify_call", {"call_id": 781574}),
        ):
            if tool == "eidolum_source_showdown":
                api.routes["/api/sources/showdown"] = (200, _showdown_body())
            if tool == "eidolum_decided_soon":
                api.routes["/api/activity/decided-soon"] = (200, _soon_body())
            if tool == "eidolum_video_check":
                api.routes["/api/simple/video-check"] = (200, _video_body())
                api.routes["/api/forecaster/1106"] = (200, _video_profile())
            if tool == "eidolum_portfolio_check":
                api.routes["/api/asset/NVDA/consensus"] = (200, _with_latest(_nvda_body()))
                api.routes["/api/asset/SOFI/consensus"] = (200, _thin_body("SOFI"))
                api.routes["/api/asset/SPY/consensus"] = (200, _fund_body())
                if args.get("days"):  # the weekly check (G1)
                    api.routes.update(_weekly_api().routes)
            r = await c.call_tool(tool, args)
            out.append({"content": [{"type": "text", "text": json.dumps(r.structured_content)}],
                        "structuredContent": r.structured_content})
    return out


def from_answers(path: pathlib.Path) -> list[dict]:
    """Tool results rebuilt from the ANSWER lines of scripts/live_sweep.py --answers."""
    out = []
    for line in path.read_text().splitlines():
        if "ANSWER " not in line:
            continue
        row = json.loads(line.split("ANSWER ", 1)[1])
        label = row["tool"] + " " + json.dumps(row.get("asked") or {})
        if row.get("answer") is None:  # the tool answered with an error: the app hands the card that
            out.append({"label": label, "isError": True,
                        "content": [{"type": "text", "text": row.get("error") or "error"}]})
        else:
            out.append({"label": label, "structuredContent": row["answer"],
                        "content": [{"type": "text", "text": json.dumps(row["answer"])}]})
    return out


def main() -> None:
    args = sys.argv[1:]
    answers = None
    if "--answers" in args:
        i = args.index("--answers")
        answers = from_answers(pathlib.Path(args[i + 1]))
        del args[i:i + 2]
    target = pathlib.Path(args[0] if args else "card-preview.html")
    theme = args[1] if len(args) > 1 else "dark"
    page = (
        HOST.replace("__CARD__", json.dumps(CARD_HTML).replace("</", "<\\/"))
        .replace("__RESULTS__", json.dumps(answers if answers is not None else asyncio.run(results())).replace("</", "<\\/"))
        .replace("__THEME__", html.escape(theme))
        .replace("__BG__", "#1b1d22" if theme == "dark" else "#f3f1ec")
    )
    target.write_text(page)
    print(target)


if __name__ == "__main__":
    main()
