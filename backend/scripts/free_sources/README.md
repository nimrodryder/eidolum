# Free prediction sources: newsletters / blogs and Bluesky

Two collectors that cost nothing to run. They sit next to the YouTube and X
collectors on the PC and classify through `claude -p` on the Claude
subscription (Haiku), so there is no API bill and no paid scraper.

Both are **off by default**. Nothing is inserted until a switch file says so.

## What they read

| Source | How | Terms checked 2026-12-10 |
|---|---|---|
| Investor newsletters and blogs | The public RSS / Atom feed of each publication in `seeds_newsletters.json`. Never the web pages. | RSS is published for readers; Substack's robots.txt allows `/feed` (only `/feed/private` is disallowed). Substack's Terms (updated 2026-10-06) ban crawling or scraping "any page, data, or portion of Substack" and storing a significant portion of its content, with no stated RSS exception, so this is a grey area: see "Keeping it polite". |
| Bluesky | The open API, no account: `public.api.bsky.app` (profiles, author feeds) and `api.bsky.app` (post search). | Bluesky's docs say these hosts need no sign-in and have generous limits. Terms of Service (2025-08-14) have no scraping clause. Developer Guidelines ask for a way to delete content on request and a monitored public contact e-mail. |

Looked at and not built:

- **Podcasts.** Only 8 of 58 investing podcast feeds sampled (14%) carry a transcript in the feed, and the big stock-picking shows are not among them. The rest would need speech-to-text. Shows that also publish on YouTube are better added to the YouTube collector.
- **StockTwits.** Terms (revised 2026-07-10) forbid scraping or data-mining without written permission or an approved API.
- **Reddit.** Free API is for non-commercial use.

## What the first real run found (2026-12-10)

One read-only run with the real model, nothing written to the database.

- **Newsletters / blogs:** 40 feeds read, 38 articles reached the model, **2 accepted predictions**, both crypto. One of the two ("will grind up in price over the coming decade") had no number, target or horizon; such calls are now dropped in code (`no_anchor`). Five feeds were dead or empty and are switched off in the seed file. Paid newsletters publish only a teaser in the feed, so most of their posts never reach the model, and they should not: only the public feed is read.
- **Bluesky:** 25 accounts looked at, **1 clears the bar** (short-term options trade ideas, about 7 accepted calls a week). The rest were bots relaying analyst targets, accounts under 100 followers, or people with fewer than two real calls.
- **Cost:** 37 model calls, about 1.5M Haiku tokens, on the subscription.

So expect a handful of predictions a week from both sources together, not hundreds. The same run showed three bugs, fixed here: an account found both by handle and by search was read twice; a post that lists several targets gave a different target on a re-run (the prompt now says to take the first); and double-encoded feed text ("bitcoinâ€™s") is repaired before it is stored.

## What counts as a prediction

Two model passes, both Haiku:

1. `extract_v1.md` reads the text and returns the author's own calls, each with a quote copied from the text.
2. `judge_v2_guideline.md` is the production prediction judge prompt, byte-identical (sha256 `82fe06b6d9…`, the prompt that scored 87% against human labels). A call is kept only if the judge says it is valid **and** agrees on the direction.

Code checks in between: the quote must really be in the text, the ticker must be one the site already knows, at most one call per ticker per post.

So a row is inserted only for the author's own call with a direction and a target, level, percentage or date. Relayed analyst targets, "I like it", "might", holdings and buy-wishlists are dropped.

## What is stored

One row per call in `predictions`, like an X row: ticker, direction, optional target, window, the post's date and link, and **one quote of at most 280 characters**. The article itself is never stored. Rows carry `source_type` `newsletter` / `bluesky` and `verified_by` `newsletter_scout` / `bluesky_scout`. No new tables or columns; which feeds and accounts are followed lives in local state files under `~/eidolum-ops/free_sources/`.

A newsletter call with no stated timeframe is given 365 days; a Bluesky post gets 90 days, like X.

## One person, one profile

A newsletter written by someone who already has a profile (from YouTube or X) is filed under that profile, not a new one. Either set `forecaster_id` on the feed in `seeds_newsletters.json`, or mark the feed `"person": true`: it is then matched to the one creator profile with exactly that name. Publication names and Bluesky display names are never matched by name.

## Running it

From `backend/`:

```bash
# 1. Measure. No database, nothing written but a report file.
python3 -m scripts.free_sources.collect newsletters --probe
python3 -m scripts.free_sources.collect bluesky --probe --discover

# 2. Dry run. Reads the database to check tickers and duplicates, writes nothing.
DATABASE_PUBLIC_URL=... python3 -m scripts.free_sources.collect newsletters

# 3. Live. Refused unless the switch is on.
echo 1 > ~/quantanalytics/.newsletter_scout_enabled
DATABASE_PUBLIC_URL=... python3 -m scripts.free_sources.collect newsletters --live

python3 -m scripts.free_sources.collect report --days 7   # runs + model usage
```

`ops/free_sources_daily.sh` is the cron wrapper (one run a day, both switches respected).

Turn off: write `0` to `~/quantanalytics/.newsletter_scout_enabled` / `.bluesky_scout_enabled`.

## Keeping it polite

- Only feeds and the documented API. One honest User-Agent (`EidolumFeedReader`), robots.txt respected, two seconds between requests to a host, conditional GET so an unchanged feed is one tiny request.
- Set `FREE_SOURCES_CONTACT` to a monitored e-mail before going live; it is shown in the User-Agent so an author can ask to be left out. Bluesky refuses `--live` without it. The daily wrapper reads it from `~/eidolum-ops/.free_sources_contact`.
- Opt-out: `python3 -m scripts.free_sources.collect forget --forecaster-id N --commit` blanks the stored quotes and hides that author's rows; set `"enabled": false` on the feed (or remove the Bluesky account from the state file) so it is not read again.
- Bluesky accounts that are programs, news wires or signal sellers are not followed.

## Tests

`python -m pytest tests/test_free_sources.py` (no network, no model, SQLite).
