"""Preview the visual scorecard without an AI app.

Writes one HTML page that plays the host side of MCP Apps: it loads the card
in a sandboxed frame, answers its handshake and hands it real tool output
(built from the test fixtures, so no network is needed).

    python scripts/preview_card.py out.html [light|dark]

Open the file in a browser, or screenshot it with headless Chrome.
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
from tests.test_tools import TODAY, FakeAPI, _board_api, _nvda_body  # noqa: E402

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


async def results() -> list[dict]:
    api = _board_api([])  # a leaderboard where other sources hold many first places
    api.routes["/api/asset/NVDA/consensus"] = (200, _nvda_body())
    server = build_server(client_factory=api.client, today=lambda: TODAY, report_usage=False)
    out = []
    async with Client(server) as c:
        for tool, args in (
            ("eidolum_get_forecaster", {"forecaster": "1106"}),
            ("eidolum_check_call", {"forecaster": "1106", "ticker": "WAL", "direction": "up"}),
            ("eidolum_compare", {"first": "1106", "second": "8188", "sector": "chips"}),
            ("eidolum_ticker_calls", {"ticker": "NVDA"}),
            ("eidolum_leaderboard", {"sector": "tech", "year": 2025}),
        ):
            r = await c.call_tool(tool, args)
            out.append({"content": [{"type": "text", "text": json.dumps(r.structured_content)}],
                        "structuredContent": r.structured_content})
    return out


def main() -> None:
    target = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "card-preview.html")
    theme = sys.argv[2] if len(sys.argv) > 2 else "dark"
    page = (
        HOST.replace("__CARD__", json.dumps(CARD_HTML).replace("</", "<\\/"))
        .replace("__RESULTS__", json.dumps(asyncio.run(results())).replace("</", "<\\/"))
        .replace("__THEME__", html.escape(theme))
        .replace("__BG__", "#1b1d22" if theme == "dark" else "#f3f1ec")
    )
    target.write_text(page)
    print(target)


if __name__ == "__main__":
    main()
