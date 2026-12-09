# Eidolum MCP server

Ask your AI assistant whether a stock forecaster is usually right.

[Eidolum](https://www.eidolum.com) collects public stock calls from Wall Street analysts,
YouTube and X, then checks each one against what the stock actually did. This
[MCP](https://modelcontextprotocol.io) server lets Claude Desktop, Claude Code, Cursor or any other MCP client
query those track records directly and link back to the evidence on eidolum.com.

> "Is Mark Miller usually right?"
> "Who has the best record on Tesla?"
> "Show me the top YouTube forecasters for tech stocks."
> "Which calls on AAPL are still open, and how have those people done before?"

## Tools

| Tool | What it answers |
| --- | --- |
| `eidolum_search_forecasters` | Find a forecaster by name or handle. Returns id, source, scored calls, share of calls right. |
| `eidolum_get_forecaster` | One forecaster's record: right / close / wrong, accuracy, 13-week return vs the S&P 500, best sectors, latest calls. |
| `eidolum_leaderboard` | The leaderboard, filterable by source (Wall St, YouTube, X), sector and call length. |
| `eidolum_ticker_calls` | Calls on one ticker: up vs down split, recent checked calls and who made them, most accurate forecasters on that stock, open calls. |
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
  **Accuracy** counts right as 1, close as ½ and wrong as 0.
- **Return above the S&P 500** measures each up call over the same 13 weeks against the
  index, averaged over calls from the last two years. It is shown only once a forecaster
  has enough calls.
- **Direction right %** vs **always-up baseline %**: how often their up/down calls went the
  stated way, compared with someone who said "up" on the same stocks every time.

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
