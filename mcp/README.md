# Eidolum MCP server

[![Tests](https://github.com/nimrodryder/eidolum/actions/workflows/tests.yml/badge.svg)](https://github.com/nimrodryder/eidolum/actions/workflows/tests.yml)
[![Plug-in promises](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fnimrodryder%2Feidolum%2Fmain%2Fmcp%2Fquality%2Fbadge.json)](QUALITY.md)
[![Weekly live check](https://github.com/nimrodryder/eidolum/actions/workflows/mcp-live-check.yml/badge.svg)](https://github.com/nimrodryder/eidolum/actions/workflows/mcp-live-check.yml)

Ask your AI assistant whether a stock forecaster is usually right.

[Eidolum](https://www.eidolum.com) collects public stock calls from Wall Street analysts,
YouTube and X, then checks each one against what the stock actually did. This
[MCP](https://modelcontextprotocol.io) server lets Claude Desktop, Claude Code, Cursor or any other MCP client
query those track records directly and link back to the evidence on eidolum.com.

![Eidolum MCP server demo: Claude Desktop answers "Using Eidolum, is UBS usually right?" with UBS's scored track record](docs/eidolum-mcp-demo.gif)

[Watch in full quality (MP4, 19 s)](docs/eidolum-mcp-demo.mp4). A real screen recording of Claude Desktop with this
server installed (10 Dec 2026). The wait while Claude thinks and runs the tools is removed (a crossfade
goes straight to the answer); nothing Claude wrote is cut or changed. Titles, zooms and highlights were added with
[Remotion](demo-video/).

**Check a call before you act on it.** Someone says buy: has that analyst been right on that stock before? The scorecard
shows up right in the chat:

![Eidolum MCP server demo: Claude Desktop answers "UBS analyst Stephen Ju says buy META. Should I trust him?" with an Eidolum scorecard and a short verdict](docs/eidolum-mcp-demo-meta.gif)

[Watch in full quality (MP4, 60 fps, 23 s)](docs/eidolum-mcp-demo-meta.mp4). Same rules: a real recording (10 Dec 2026),
the wait removed, nothing Claude wrote changed. The hand scroll through the finished answer was replaced by a smooth one
over the same page.

> "Is Goldman Sachs usually right?"
> "Who has the best record on Tesla?"
> "Show me the top YouTube forecasters for tech stocks."
> "Which calls on AAPL are still open, and how have those people done before?"
> "Which stock calls were proven right or wrong this week?"
> "Morgan Stanley just upgraded NVDA. How did their earlier NVDA calls turn out?"
> "Was this video right? https://youtu.be/..."
> "Which Wall Street calls get decided this week?"
> "Are YouTubers better at picking stocks than Wall Street analysts?"

## Tools

| Tool | What it answers |
| --- | --- |
| `eidolum_search_forecasters` | Find a forecaster by name or handle. Returns id, source, firm (when Eidolum has it), accuracy and number of scored calls. |
| `eidolum_get_forecaster` | Is this person usually right? Accuracy and 13-week return vs the S&P 500 side by side, for the last 12 months, last 2 years and whole career; a comparison with always saying "up"; sample sizes; best sectors; latest calls. |
| `eidolum_leaderboard` | The leaderboard, filterable by source (Wall St, YouTube, X), sector, call length, up or down calls (who is best at calling drops) and one calendar year or date range ("who was best in tech in 2025?"), with accuracy, return vs the S&P 500 and the always-up comparison on each row. |
| `eidolum_ticker_calls` | Calls on one ticker: up vs down split, recent checked calls and who made them, most accurate forecasters on that stock (only records with 10+ scored calls on it), open calls. |
| `eidolum_portfolio_check` | A whole portfolio at once (paste a screenshot of your holdings and ask "what did the experts say about my stocks?"): for up to 15 holdings, the Wall St analysts with the best checked record on each stock, how their calls on it ended, the newest call each of them made on it with its date, the up / down split, and a plain note for holdings Eidolum has no data on. Who said what, not a rating of the portfolio. |
| `eidolum_video_check` | Paste a YouTube video link: which stock calls were made in it (stock, up or down, date) and how each turned out (right / close / wrong or still open), plus the person's whole record with return vs the S&P 500. A video Eidolum has not checked yet is added to its list of requested videos (not checked on the spot). |
| `eidolum_check_call` | Someone just made a call on a stock: how did that same source do on that same stock before? Their checked record on the exact stock (and on calls in the same direction), on the stock's sector, and overall, plus how everyone else's calls on it split. |
| `eidolum_watchlist` | What happened lately with the forecasters you follow (pass up to 10 names): for each, which calls just got a result (right / close / wrong) and which new calls they made in the period. |
| `eidolum_compare` | Two forecasters side by side, optionally in one sector ("Goldman vs Morgan Stanley on chips"): accuracy, return vs the S&P 500, the always-up comparison, a head-to-head on the stocks both called, and who leads on each (or "about even" / "too few calls"). |
| `eidolum_recently_scored` | What was checked lately: calls whose time window just ended, how many were right / close / wrong per source, who had the most right calls in the period, and the latest checked calls. |
| `eidolum_decided_soon` | Which open calls reach their check date soon ("what gets decided this week?", optionally for one stock or source): how many, and each call with the caller's own checked record, strongest records first. Still-open calls, not a forecast. |
| `eidolum_source_showdown` | Wall St vs YouTube vs X on the same yardsticks ("are YouTubers better than Wall Street?", optionally for one sector and period): accuracy, up calls vs the S&P 500 (average and middle call), direction vs always saying up, how many forecasters beat the S&P 500, and who leads on each (or "about even"). |
| `eidolum_verify_call` | Has this call changed since it was sealed? Pass a call's number or its eidolum.com link: whether it is sealed, corrected since its seal or not sealed yet, the seal date, whether the seal came before the call's check day, and how to check the public timestamp yourself. A seal does not show the call was right, or that its date is right. |
| `eidolum_overview` | What Eidolum tracks, how calls are picked, checked and sealed (with the measured error rate of the filter that picks calls and the known limits), and the date each source (Wall St, YouTube, X) is updated through. |

Every result includes `eidolum_url` links so a reader can check the source page.
Every answer also says when it was built (`as_of`) and the date its data reaches
(`data_through`), and every call it lists carries its seal (see "Proof in every answer").

### Visual scorecard

In apps that support [MCP Apps](https://github.com/modelcontextprotocol/ext-apps)
(interactive cards inside the chat), every tool also shows a card next to the
assistant's answer. A question about one forecaster gets the scorecard:

<img src="docs/scorecard.png" alt="Scorecard: accuracy with right / close / wrong bars per period, return vs the S&P 500 and the always-up comparison" width="400">

*Drawn from the repository's test data.*

For a stock ("who was right most on NVDA?") the card ranks up to five Wall St
analysts with 10 or more checked calls on it:

<img src="docs/stock-card.png" alt="Stock card: five analysts ranked on one stock, each with a right / close / wrong bar, plus how many calls Eidolum tracks on it" width="400">

*Drawn from the repository's test data; the names are made up.*

For a leaderboard question ("who was best in tech last year?") the card shows the
first five Wall St analysts in the order the board ranked them:

<img src="docs/leaderboard-card.png" alt="Leaderboard card: five analysts ranked by how far their up calls beat the S&P 500 in 2025, each with a right / close / wrong bar" width="400">

*Drawn from the repository's test data; the names are made up.*

The other questions have a card too:

| Question | Card |
|---|---|
| "What did the experts say about my stocks?" (portfolio screenshot) | <img src="docs/portfolio-card.png" alt="Portfolio card: for each holding the Wall St analyst with the best checked record on it, a right / close / wrong bar and their newest call on it, plus the holdings without data" width="300"> |
| "What was checked this week?" | <img src="docs/checked-lately-card.png" alt="Checked lately card: all Wall St calls checked in the last 7 days with a right / close / wrong bar, the analysts with the most right calls and the latest results" width="300"> |
| "What did the people I follow do this week?" | <img src="docs/watchlist-card.png" alt="Watchlist card: for each forecaster the calls checked in the period with a right / close / wrong bar and the new calls" width="300"> |
| "Find Fischer" (several matches) | <img src="docs/search-card.png" alt="Search card: four forecasters matching a name, each with accuracy, number of checked calls, source and last call date" width="300"> |
| "What is Eidolum? How fresh is the data?" | <img src="docs/overview-card.png" alt="Overview card: forecasters tracked, calls checked, and the date each source is updated through" width="300"> |

*Drawn from the repository's test data; the names are made up.*

- The card draws the same numbers the tool returns and nothing else. It is one
  self-contained page (`src/eidolum_mcp/card.py`): no network requests, no external
  scripts, fonts or images. The brand font (Overpass, SIL Open Font License, see
  `src/eidolum_mcp/OVERPASS-OFL.txt`) travels inside the page as data; an app that
  blocks that shows its system font. A record under 10 calls is marked "too few to judge".
- A card for something you named (a forecaster, a call check, a comparison, a watchlist,
  a search) shows what you asked about, whatever its source. A card that picks names
  itself (the stock card, the portfolio card, the leaderboard card, "checked lately") lists Wall St analysts
  only. YouTube channels and X accounts stay in the tool's answer with their source
  named, but are not ranked on a card.
- The search card appears only when the search is the answer: two or more matches and
  none with exactly the asked name. A search that is a step on the way to a profile
  shows no card, so two cards do not stack.
- Where cards appear in Claude: according to Claude's documentation, on the web, in
  the desktop app and in the mobile apps for a connector added by URL, and in the
  desktop app for a local install. A local install reached from the phone through the
  desktop app answered in text only when we tried it (December 2026).
- A card's button asks the app to open the matching page on eidolum.com (the watchlist and search cards have no button).
- Apps without MCP Apps support ignore the card; the tools answer the same either way.
- Preview it without an AI app: `python scripts/preview_card.py card.html` and open the file.
- See the cards real answers draw: run the "MCP live check" workflow by hand with `sweep` and
  `answers` ticked (about 70 real questions, edge cases included; `scripts/live_sweep.py`), save
  the log, then `python scripts/preview_card.py cards.html light --answers log.txt`.
  The `deep` choice asks a quarter of a larger set instead (about 220 more questions: odd
  spellings of names and symbols, every sector word, periods, list limits), four runs for all of it.

## Install

### Easiest: add it by URL (nothing to install)

Connector URL:

```
https://eidolum-mcp.vercel.app/mcp
```

**Claude** (web, desktop and the phone apps): Settings → Connectors → **Add custom connector**,
paste the URL, save. Connectors added on the web or desktop also work in the phone apps,
and the scorecards show there too. No account, API key or sign-in.

**Claude Code:** `claude mcp add --transport http eidolum https://eidolum-mcp.vercel.app/mcp`

**ChatGPT, Cursor, VS Code and other apps:** add a remote MCP server of type "HTTP" /
"Streamable HTTP" with the same URL.

The hosted server answers with the same tools as the local one and keeps successful
answers for up to 5 minutes. Opening `https://eidolum-mcp.vercel.app/` in a browser shows a
short page with these steps; `/healthz` shows the running version.

### Or run it on your own machine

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

The local server calls Eidolum's public API (`https://api.eidolum.com`). Set
`EIDOLUM_API_BASE` to point it elsewhere, for example at a local copy of the backend.

### Host your own copy

Deploy the `mcp/` folder (entry point `app.py`, code in
`src/eidolum_mcp/http_app.py`) to any Python host, then add its `/mcp` address in your AI
app as a server of type "HTTP" / "Streamable HTTP" (in Claude: Settings → Connectors →
**Add custom connector**).

**Sign-in with Microsoft Entra ID (optional).** A copy can require an OAuth 2.0 bearer
token from a Microsoft Entra tenant, for example so only an organisation's Copilot Studio
agents and signed-in users can call it. Set `EIDOLUM_MCP_AUTH=entra`, `ENTRA_TENANT_ID`,
`ENTRA_AUDIENCE` (the API app registration's application ID URI, e.g. `api://<client id>`),
`EIDOLUM_MCP_PUBLIC_URL` (`https://<host>/mcp`) and optionally `ENTRA_REQUIRED_SCOPE`
(default `mcp.read`). The server then checks each token's signature against the tenant's
published keys, plus issuer, tenant, audience, expiry and scope, and serves OAuth
protected-resource metadata at `/.well-known/oauth-protected-resource/mcp`. Without these
variables the server stays open, as the public connector is. Code: `src/eidolum_mcp/entra_auth.py`.

## What it will and won't do

- **Read-only.** It reads the public API with `GET` requests only. Every tool is marked
  `readOnlyHint` / non-destructive.
- **Anonymous usage count.** Each tool call sends one small ping when it ends, so we can see
  whether anyone uses this and what breaks: the tool's name, "hosted" or "local", the AI
  app's name (the server reduces it to a family such as `claude` or `cursor`; anything else
  becomes `other`), and, each from a fixed list, how the call went (`ok`, `empty`,
  `not_found`, `bad_input`, `slow` over 5 s, `failed`), the kind of input it could not use as
  typed (`company_name`, `etf`, `hebrew`, `theme_word`, `bad_date`), whether the app draws
  cards (`yes` / `no` / `unknown`) and the plug-in's version. A call to a tool that does not
  exist is counted without its name. Never your question, and no IP address is stored.
  Turn it off for a local install with the environment variable `EIDOLUM_MCP_USAGE=off`.
- **Calls that went wrong are tested again.** When a call is not `ok` (or `slow`), its ping
  also carries the call's public arguments only: stock symbols, a forecaster's numeric id, a
  sector from the fixed list, a year or dates, and switches (source, direction, timeframe,
  limits). Typed names, Hebrew and any other free text are never sent, and the server checks
  the same list again before keeping anything. Eidolum keeps each case for 90 days after it
  was last seen; GitHub Actions asks them all again every night
  (`.github/workflows/mcp-replay-failures.yml`) and a case that works is kept as a
  regression test. Cases never touch rankings or anyone's record.
- **Reads what people type.** A company name (`Apple`, `Taiwan Semiconductor`, or common
  names in Hebrew such as `אפל`) is looked up as its symbol and the answer says how it was
  read; a theme word (`semiconductors`) points to the sector tools; an index fund (`VOO`)
  gets a plain message; Hebrew sector and bank names work; a month or a year in a date
  (`2025-03`, `2025`) is read as that period.
- **Every question can make Eidolum better.** When an answer comes up short, one more small
  request says what was missing, so the most-asked gaps get collected first: a forecaster
  name that matched nobody, a stock symbol with no calls, a quoted call that is newer than
  anything Eidolum has (who, which stock, up or down), or the id of a tracked forecaster you
  asked about. Never your question or anything about you. The answer tells you when a gap was
  noted. Eidolum then finds and checks the data in its own sources: nothing you type is added
  to anyone's record. Names are screened (no e-mail, link or phone number) and entries are
  deleted after 90 days. The same `EIDOLUM_MCP_USAGE=off` switch turns this off.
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

## Privacy

The plug-in needs no account or sign-in and stores nothing about you. Besides the
answers it reads, it sends only the anonymous per-call count described above (tool name,
hosted or local, AI app family, and from fixed lists: outcome, input kind, cards, version;
for a call that went wrong, its public arguments only, kept at most 90 days) and, when an
answer comes up short, an anonymous gap note
(a symbol, a forecaster id, or who / which stock / which way for a quoted call; never a
typed name, and none at all from a portfolio check or a watchlist; kept by day, at most
90 days). When you check a YouTube video Eidolum has not covered, Eidolum
saves that video's public id (nothing about you) on its list of requested videos, and the
most-requested ones are read first. Full policy: [eidolum.com/privacy](https://www.eidolum.com/privacy#ai-plugin),
section 9. Questions: open an issue on this repository.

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
  that stock (5 on a stock where fewer than 3 reach 10, and the answer says so). A
  3-for-3 record is too small to rank. A record on one stock gets a caution under 10
  calls and shows counts only ("2 of 3 right") under 5.
- **Most accurate in a sector, source, call length or period** (`sort: "accuracy"` with a
  filter) lists only forecasters with at least 30 checked calls there. When fewer than 10
  reach that, the list goes down to 20, then 10, and says so in `list_note`. Pass
  `min_calls: 10` to include the short records on purpose.
- **still_active**: `false` means no new call in 30+ days while Eidolum's feed for that
  forecaster kept running. `"unknown"` means the feed itself paused, so silence says
  nothing about the forecaster.

- **data_freshness**: for each source, the date of the newest call Eidolum has
  (`updated_through`), how many calls arrived in the last 7 and 30 days, and
  `thin_coverage_months`: months in the last year when Eidolum collected under a quarter
  of that source's typical month. The assistant is told to repeat this, so a month Eidolum
  did not collect is never presented as a quiet month.
- **Checked lately** groups calls by the day their time window ended. Old calls reach
  that day all the time, so there are new results every day even when few new calls
  are being collected. A week of results says what just happened, not who is skilled.
- **Check a call** reads from narrow to wide: the record on the exact stock is the most
  relevant but usually rests on very few calls (`evidence`: none, anecdote under 10,
  thin under 30, solid from 30), so the sector and overall records come with it. It
  reports past results only; it never says whether the new call will be right.

The server's instructions also tell the assistant to reach for these tools, before a web
search, whenever a question is about whether an analyst, bank or influencer is any good.

## Proof in every answer

Eidolum seals its calls in groups: each group of calls is fingerprinted and the
fingerprint gets a public [OpenTimestamps](https://opentimestamps.org) timestamp, so a
later change to a stored call would show. A new call waits until its group is sealed. Sealing began on Dec 9, 2026: a call made
before then was sealed on that day or later, not when it was made.

- **Each listed call** carries `seal`, one finished phrase: `sealed 2026-12-13, before its
  check day`, `sealed 2026-12-09, after its check day`, `sealed 2026-12-13` (check day
  unknown), `corrected after sealing on 2026-12-09` or `not sealed yet`. If the seal
  service cannot read its table, no call gets a seal rather than a wrong "not sealed yet".
  An answer that lists calls adds one `seal_note` and a `seal_check_url`
  (the record page); answers about one or a few calls also link each call's own check page.
  The seal facts are read in one request per answer (at most 200 calls a request, 3 seconds
  at most). If that fails or is slow, the answer goes out without them: never a guess.
- **`eidolum_verify_call`** checks one call in full and says how to check it yourself:
  open the call's check page on eidolum.com and download the group file and the timestamp
  proof; hash the list the way the file explains (the result must equal the seal, and the
  call's fingerprint must be in it); update the timestamp with the free OpenTimestamps tool
  (`ots upgrade`), then open it: it names a Bitcoin block, and that block on any block
  explorer must show the same value (`ots verify` does this with your own Bitcoin node;
  `ots --no-bitcoin verify` prints the block and the value to compare). That shows the
  seal existed by the block's time. It also carries the seal as fields
  (`seal_status`, `sealed_on`, `sealed_before_check_day`).
- **What a seal shows**: that the stored call has not changed since the seal. It does not
  show that the call was right, or that its date was right, and for a call made before
  Dec 9, 2026 it says nothing about the time before its seal.
- **Method**: the overview's `method` block, and the same text as the resource
  `eidolum://method`, say how calls are picked, checked and sealed, the measured error
  rate of the filter that decides what counts as a call (and what was not measured), and
  `known_limits`, each with the date it applies from.
- **`as_of` and `data_through`** head every answer: when it was built, and per source the
  date of the newest call Eidolum has.

## Quality report

[QUALITY.md](QUALITY.md) lists what this server promises (what it never shares, how it
avoids overstating, that its numbers add up, how it fails) and the automated test behind
each promise. The tests run on every change with no AI model involved, and a weekly live
check asks every tool a real question on api.eidolum.com and tests the answers against
fixed rules (`quality/invariants.py`).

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

`QUALITY.md` is generated. After changing a test or a promise in `quality/claims.py`, run
`python scripts/quality_report.py`; the test suite fails while the file is out of date.

Run the hosted version locally: `uvicorn eidolum_mcp.http_app:app --port 8000`, then
connect a client to `http://localhost:8000/mcp`. Eidolum's own connector tests use
`/mcp-test` instead (same tools; their calls are counted apart from people's; change the
path with `EIDOLUM_MCP_TEST_PATH`). On an always-on host the start command is
`python app.py` (it reads `$PORT`); [HOSTING.md](HOSTING.md) has the Railway steps, the
variables and the cost. On Vercel the project's root directory is `mcp/` and `app.py` is
the entrypoint. To check a hosted copy through its address, run the workflow "MCP hosted
check".

## Licence

See [LICENSE](../LICENSE) at the repository root.

<!-- mcp-name: io.github.nimrodryder/eidolum -->
