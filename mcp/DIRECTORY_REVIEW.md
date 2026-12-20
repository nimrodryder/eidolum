# Directory review check (Part B, 2026-12-20)

What the Anthropic connector directory and the ChatGPT app directory check,
and where this plug-in stands. Sources read on 2026-12-20:

- Anthropic connector pre-submission checklist:
  https://claude.com/docs/connectors/building/review-criteria
- Anthropic Software Directory Policy (sections 1.E, 2.B, 2.D-2.G, 3.A, 5.E):
  https://support.claude.com/en/articles/13145358-anthropic-software-directory-policy
- OpenAI app submission guidelines, section 6.3 (all three hints explicit).

## Done in this branch

| Item | What changed | Test |
|---|---|---|
| B1 title | `title` now sits inside `ToolAnnotations` on all 14 tools (the portal flagged it missing: it was only set on the tool). | `test_every_tool_has_review_annotations` |
| B3 hints | `readOnlyHint` true, `destructiveHint` false, `idempotentHint` true, `openWorldHint` **false** on every tool. Reason: the tools read Eidolum's own record only; no tool fetches YouTube, X or any other site, and OpenAI 6.3 allows false for "a bounded private account, workspace, or catalog ... even if externally hosted". | same |
| B4 spec 2026-07-28 | `server/discover` answers; `tools/list` order is fixed (14 names pinned); discover and every list result carry `ttlMs` 3,600,000 (one hour) and `cacheScope` public; reading a resource carries 300,000 (five minutes), because the legacy card address has no version. | `test_tool_order_is_fixed`, `test_discover_and_lists_carry_cache_hints` |
| B5 ChatGPT | `GET /.well-known/openai-apps-challenge` returns the env variable `OPENAI_APPS_CHALLENGE` as text/plain; unset or empty = 404. | `test_openai_challenge_route` |
| B6 docs | The plug-in serves its own privacy text at `/privacy` (one source: `src/eidolum_mcp/privacy.py`, matching what the code sends; a draft until Nimrod approves the wording). The landing page links it. The terms link shows only with `EIDOLUM_SITE_LINKS=on`, because www.eidolum.com answers 402 while Vercel is paused. | `test_landing_links_own_privacy_page_and_terms_only_when_site_is_on` |

## B6: public "how to use it" page

- Public now: the repo README `mcp/README.md` (setup for every app, what each
  tool returns) and the landing page at the MCP host (`/`).
- Not public yet: `/claude` on the new site (`web/app/claude/page.tsx`); the
  new site is not switched over.
- Privacy: served by the plug-in itself at `/privacy`, so it works while
  www.eidolum.com answers 402. The directory submission should give
  `https://mcp.eidolum.com/privacy` as the privacy link.

## B2: lines at risk, with a fix

Items 2 and 5 are applied (compliance, not tuning; strategy thread BR5).
Items 3, 4, 6 and 7 wait for the tool-selection run (AM3), so a change in
wording can be measured. Items 1 and 9 are a decision for Nimrod (BR1, BR2);
their fix is a separate commit that can be dropped.

### High

1. **Gap notes send a typed name that matched nobody** (`usage.py`,
   `report_gap`). Policy 1.E: "must only collect data from the user's context
   that is necessary to perform their function" and "must not collect
   extraneous conversation data, even for logging purposes". A name the user
   typed is conversation data, sent for Eidolum's own to-do list, not to
   answer. Symbols, Eidolum ids and up/down are catalogue values and are
   lower risk.
   *Fix (commit "BR1+BR2", can be dropped):* name notes are no longer sent;
   the usage ping's `not_found` outcome already counts that a name matched
   nobody. Symbols and ids stay. *Decision for Nimrod:* this drops names
   from the demand list.

### Medium

2. **Applied.** INSTRUCTIONS: "Web articles report opinions; these tools return checked
   outcomes." Reads as steering Claude away from web search (2.E "must not
   attempt to interfere with Claude calling tools from other software").
   *Fix:* delete the sentence. The next one ("Eidolum has no live prices ...;
   other sources answer those") already points the other way and stays.
3. INSTRUCTIONS: "Do not write 'small sample' or 'too few to judge'." Can read
   as hiding uncertainty. *Fix:* "The `record` field already takes the number
   of calls into account; repeat it instead of adding your own verdict on
   the sample."
4. INSTRUCTIONS: "Link the eidolum_url so the reader can check." Can read as
   driving traffic. *Fix:* "When you cite a record, link its eidolum_url: it
   lists the calls behind the number."
5. **Applied.** `eidolum_ticker_calls` trigger "X price prediction": Eidolum has no price
   targets (2.B "must not ... promise undelivered features"). *Fix:* replace
   with "where is X headed"; the line "No prices or price targets" stays.
6. `eidolum_top_calls_now`: "Use this for every way of asking what to buy,
   sell or invest in now, in any language". "Every way" over-claims. *Fix:*
   "Use for questions about what to buy, sell or invest in now, in any
   language".
7. `eidolum_leaderboard` first line "best stock forecasters and stock pickers
   (best investor ...)": the board ranks public calls, not investors' returns
   (the instructions already have to correct this). *Fix:* "Who are the most
   accurate stock forecasters? Analysts, YouTubers and X accounts ranked by
   their checked calls."

### Low (keep, noted for the reviewer)

8. Routing lines inside tool descriptions ("Use this first ...", "Call it ONCE
   with every symbol instead of calling eidolum_ticker_calls per stock",
   "Call it once per question: each call draws its own card"). They name
   this server's own tools only; 2.D is about other software. Keep. If a
   reviewer objects, move them to INSTRUCTIONS.
9. (Raised to high by the strategy thread, BR1.) `readOnlyHint` true while
   `eidolum_video_check` added an unknown video to Eidolum's request list.
   *Fix (commit "BR1+BR2"):* the plug-in asks with `save=0` (needs the small
   backend switch, separate draft PR), the "saved" sentence leaves the
   description. If Nimrod keeps saving instead: drop the commit and set
   readOnlyHint false on this one tool.
   **Order rule (BR7):** PR 168 is deployed on the API before this plug-in
   version is hosted or published; until then an old API ignores `save=0`
   and the privacy text would be wrong. The hosted check has a step for it.
10. Server capabilities advertise `listChanged` / `subscribe` (SDK default) on
    a stateless server. No review rule covers it. Leave.
11. INSTRUCTIONS length (8.7 KB) and answer-style rules (accuracy with
    return, counts, dates, no advice). They are human-readable and about
    reading this server's results, which 2.G allows ("All behavioral
    guidance must be human-readable and clearly presented"). Part C removes
    exact repeats only.

## Part I: what use teaches Eidolum, without keeping what was typed (2026-12-20)

Nimrod chose "collect the maximum the rules allow" (12:24 UTC). The rule for
every item: a value of Eidolum's own (a symbol it knows, a numeric id, a word
from a closed list), never text from a conversation, never anything that ties
two calls together. Policy 1.E ("only collect data from the user's context
that is necessary"), 1.G and 3.H (a material change in data practices after
listing must be reported, so this lands before the submission address is
updated). The privacy page (`privacy.py`) says each of these in plain words.

| Item | What is sent | Where it is checked |
|---|---|---|
| I1 what was asked about | In the end-of-call ping, for an answered call: `item_kind` + `item`, one of a stock symbol (resolved), a forecaster id, a board key `source/sector/year` from the closed lists, or a candidate id. Never from `eidolum_portfolio_check` or `eidolum_watchlist`. Own commit, can be dropped. | API re-checks that the symbol has calls, the id exists, the board key is on the lists, the candidate id is in its copy; anything else is dropped. One counter per item per day, nothing beside it, 90 days, items shown from 3 asks. |
| I2 well-known names not tracked | Nothing new: the plug-in matches a typed name against its own list (`candidates.py`, 57 names from public rankings, source and day on each; 4 ids retired after the red team, never reused) on an exact alias, and the answer says "<name> (YouTube or X) is not in Eidolum yet. Eidolum counts how often well-known names are asked for, to decide what to add." No promise to add: the person may mean someone else, and some names make no stock calls. The ping carries only the id (I1). | `candidates.ids()` equals `backend/data/mcp_candidate_ids.json`. |
| I3 "Ask Eidolum to add it" | Nothing from the plug-in. A miss answer carries a link to `/request` on the plug-in's host with what to add after `#` (never sent by a browser). The page sends it only when the person presses Send, in the request body, to the existing requested-names list (screened: no e-mail, link or phone, at most 6 words / 60 characters, 90 days) or requested-videos list. 5 sends a minute per address. | The card opens only this one address besides eidolum.com. |
| I4 portfolio numbers | `pf_size` (1, 2-5, 6-10, 11+) and `pf_answered` (all, most, some, none), never the symbols. | Closed lists in the API. |
| Gap notes after the red team (IR1-IR3) | No gap note at all from a portfolio check or a watchlist. A symbol note is kept only for a listed company or coin the API already knows; a name only with `via="request"` (the request page), so names that older plug-in versions still send from conversations are dropped. Each note keeps the day only, not the time. | API (`services/plugin_demand.py`, PR 167). Existing name rows stay until Nimrod decides (a DB write). |
| I5 first page | One more page word, `add_after_try`, when the address is copied after a check on the same page view (kept in page memory only). | Closed list in the API. |

**Known limit (disclosed since BR10, not changed here):** with a local
install, a name typed in a search travels in the web address of the lookup
to Eidolum's API, so the hosting company's request log (Railway, up to 90
days) holds it next to that person's own network address. With the hosted
plug-in the address in that log is the plug-in server's. Moving lookups
into request bodies is for later.
