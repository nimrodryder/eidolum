# Eidolum MCP server

Ask your AI assistant whether a stock forecaster is usually right.

[Eidolum](https://www.eidolum.com) collects public stock calls from Wall Street analysts,
YouTube and X, then checks each one against what the stock actually did. This
[MCP](https://modelcontextprotocol.io) server lets Claude Desktop, Claude Code, Cursor or any other MCP client
query those track records directly and link back to the evidence on eidolum.com.

![Eidolum MCP server demo: Claude Desktop answers "Using Eidolum, is UBS usually right?" with UBS's scored track record](docs/eidolum-mcp-demo.gif)

[Watch in full quality (MP4, 25 s)](docs/eidolum-mcp-demo.mp4). A real screen recording of Claude Desktop with this
server installed (10 Dec 2026). The waiting while the tools run is sped up, and Claude Desktop's timer and the
computer's name are blurred; nothing Claude wrote is cut or changed. Titles, zooms and highlights were added with
[Remotion](demo-video/).

> "Is Mark Miller usually right?"
> "Who has the best record on Tesla?"
> "Show me the top YouTube forecasters for tech stocks."
> "Which calls on AAPL are still open, and how have those people done before?"

## Tools

| Tool | What it answers |
| --- | --- |
| `eidolum_search_forecasters` | Find a forecaster by name or handle. Returns id, source, firm (when Eidolum has it), accuracy and number of scored calls. |
| `eidolum_get_forecaster` | Is this person usually right? Accuracy and 13-week return vs the S&P 500 side by side, for the last 12 months, last 2 years and whole career; a comparison with always saying "up"; sample sizes; best sectors; latest calls. |
| `eidolum_leaderboard` | The leaderboard, filterable by source (Wall St, YouTube, X), sector and call length, with accuracy, return vs the S&P 500 and the always-up comparison on each row. |
| `eidolum_ticker_calls` | Calls on one ticker: up vs down split, recent checked calls and who made them, most accurate forecasters on that stock (only records with 10+ scored calls on it), open calls. |
| `eidolum_overview` | What Eidolum tracks and how calls are scored, so the assistant can explain the numbers. |

Every result includes `eidolum_url` links so a reader can check the source page.

## Install

You need [uv](https://docs.astral.sh/uv/) (it fetches Python and the dependencies for you).

**Claude Desktop** — add this to `claude_desktop_config.json` and restart the app:

```json
{
  "mcpServers": {
    "eidolum": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/nimrodryder/eidolum#subdirectory=mcp",
        "eidolum-mcp"
      ]
    }
  }
}
```

**Claude Code:**

```bash
claude mcp add eidolum -- uvx --from "git+https://github.com/nimrodryder/eidolum#subdirectory=mcp" eidolum-mcp
```

**Any other MCP client:** run the `eidolum-mcp` command over stdio.

`uvx` caches the server. To pick up a newer version, run the same command once with
`--refresh` added before `--from` (or run `uv cache clean`), then restart the app.

No API key or account is needed. The server runs on your machine and calls Eidolum's public
API (`https://api.eidolum.com`). Set `EIDOLUM_API_BASE` to point it elsewhere, for example at a
local copy of the backend.

## What it will and won't do

- **Read-only.** It only sends `GET` requests to the public API. Every tool is marked
  `readOnlyHint` / non-destructive.
- **Eidolum's own numbers only.** Accuracy, right / close / wrong counts, return above the
  S&P 500, rankings, and each call's direction and dates. It never returns market prices,
  price targets, quotes, headlines, third-party article links, or which data provider a call
  came from.
- **No personal data.** Nothing about site users or accounts; only public forecasters.
- **Reports, doesn't recommend.** Results describe what forecasters said and how it turned
  out. They are not investment advice, and past accuracy does not predict future results.

Every tool output is built from an allowlist of fields and then checked by a guard
(`shape.assert_safe`) that rejects any forbidden field or any link that is not on
eidolum.com.

## How the numbers work

- A call is **right**, **close** or **wrong** once its time window ends.
  **Accuracy** counts right as 1, close as ½ and wrong as 0. Periods (last 12 months,
  last 2 years) group calls by the date their window ended.
- **Return above the S&P 500** measures each up call over the same 13 weeks against the
  index. Accuracy alone can't tell you whether following someone would have beaten simply
  holding the index, so the two are always shown together.
- **Always-up comparison**: stocks rise more often than they fall, so being right on
  direction is easy in a rising market. This compares how often their up/down calls went
  the stated way with someone who said "up" on the same stocks and dates every time.
- **Sample warnings**: any number based on fewer than 30 calls carries a
  `sample_warning`, and the server asks the assistant to repeat it. 94% on 17 calls is not
  the same evidence as 94% on 500.

- **Most accurate on a ticker** lists only forecasters with at least 10 scored calls on
  that stock. A 3-for-3 record is luck, not a ranking.
- **still_active**: `false` means no new call in 30+ days while Eidolum's feed for that
  forecaster kept running. `"unknown"` means the feed itself paused, so silence says
  nothing about the forecaster.

The server's instructions also tell the assistant to reach for these tools, before a web
search, whenever a question is about whether an analyst, bank or influencer is any good.

## Develop

```bash
cd mcp
python -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
pytest
```

The tests start a real MCP client against the server in-process and fake the Eidolum API
with fixtures in `tests/fixtures/`. Those fixtures follow the real response shapes, with
every third-party field replaced by a placeholder so the tests can prove it gets stripped.
Regenerate them with `python tests/make_fixtures.py`.

To poke at it by hand: `npx @modelcontextprotocol/inspector eidolum-mcp`.

## Licence

See [LICENSE](../LICENSE) at the repository root.
