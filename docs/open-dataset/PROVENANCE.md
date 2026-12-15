# Open dataset: where every column comes from

Written 2026-12-15, before the first export, as the red team asked
(IDEAS_LEDGER, round 2026-12-15, idea 5). Rule: a column that needs a data
vendor's row to be read back out of the file is dropped. This is my reading
of the terms, not legal advice.

## What the inputs are

| Input | Where Eidolum gets it | Terms that matter |
|---|---|---|
| Wall St calls (who, date, direction) | Analyst feeds on personal / individual plans (Benzinga via Massive, FMP, plus free RSS feeds) | Personal, non-commercial use; data "derived from" Massive data stays Massive's "Information" (Massive individual terms). Redistribution of the rows is not allowed. |
| YouTube calls | Videos found through the YouTube Data API, calls extracted from what the creator said | YouTube API policy III.E.4.h: no "new or derived data or metrics" from API Data. YouTube flagged the site's YouTube accuracy under this clause in June 2026; the outcome is not recorded. |
| X calls | Posts collected by a scraper | X terms forbid scraping without written consent. |
| Prices (to check calls) | Tiingo, Massive grouped-daily, earlier FMP | No redistribution of prices (Tiingo needs a redistribution licence). |
| Sector labels | Eidolum's own mapping to 11 sector names | Sector names are generic words; the mapping is Eidolum's. |

## Column by column

Verdicts: **own** = Eidolum's own value; **aggregate** = computed by Eidolum
from vendor inputs, no vendor value can be read back; **fact** = a public
fact, no vendor value; **dropped** = not published.

### forecasters.csv (one row per forecaster with 30+ checked calls)

| Column | What it is | Inputs | Verdict |
|---|---|---|---|
| forecaster_id | Eidolum's id | none | own |
| name | Public name of the analyst, channel or account | Name as published by the person; carried in vendor/platform rows | fact (see risk 4) |
| source | "Wall St", "YouTube" or "X" | Eidolum's grouping | own |
| eidolum_url | Link to the profile on eidolum.com | none | own |
| first_call_date, last_call_date | Earliest and latest call date on the record | Call dates (vendor/platform) | aggregate: two dates out of 30+ calls, no ticker or rating attached |
| checked_calls, right, close, wrong | Counts of Eidolum's results | Call direction + prices | aggregate |
| accuracy_pct | (right + close/2) / checked | as above | aggregate |
| checked_up_calls, checked_down_calls, checked_neutral_calls | How many checked calls went each way | Call directions | aggregate: counts only |
| up_calls_13w_last_2y, avg_13w_vs_sp500_pts_last_2y | Number of up calls measured over 13 weeks in the last 2 years, and their average gap to the S&P 500 in points | Prices of the stock and SPY | aggregate: an average of 10+ calls; no price, return of one call, or ticker can be read back |
| up_calls_13w_all_time, avg_13w_vs_sp500_pts_all_time | Same, all years | as above | aggregate |
| direction_calls_last_2y, direction_right_pct_last_2y, always_up_pct_last_2y, edge_vs_always_up_pts_last_2y | The always-up comparison | Directions + prices | aggregate |

### forecaster_years.csv (forecaster x year, 10+ checked calls)

Same counts, accuracy and 13-week average for one calendar year (the year a
call's window ended). Verdict: aggregate. 10 calls is the floor so a row
cannot be traced back to one rating.

### forecaster_sectors.csv (forecaster x sector, 10+ checked calls)

Same counts and accuracy per sector. Verdict: aggregate. "Other" and
"Unknown" are left out.

### summary_by_source.csv

Totals per source over the published forecasters. Verdict: aggregate.

### Dropped, on purpose

| Not published | Why |
|---|---|
| Tickers, call-by-call rows | A row "analyst X rated Y on date Z" is the vendor's rating |
| Prices, price targets, returns of single calls | Vendor price data |
| Ratings text (Buy, Overweight...), firm names | Vendor rows; firm is left out to keep v1 to the red team's scope (a public fact, can be added if you want it) |
| Quotes, transcripts, video ids, post ids, timestamps, source links | Platform content; would also document the collection method |
| Data vendor names | House rule: no vendor names outside the code |
| Site users, StockTwits users, insider and Congress filings | Private people or another product; never published, whatever the settings |

## Remaining risks

1. **Derived data under personal plans.** Every number is Eidolum's own
   computation, and the same numbers are already public on eidolum.com. But
   the inputs came on personal-use plans, and Massive's terms say derived data
   stays theirs. A dataset under a licence is a bulk, permanent copy of what
   the site shows. The card's licence therefore covers only Eidolum's own
   work and says so. Not fully clean until a vendor says yes.
2. **YouTube rows.** A downloadable file of YouTube accuracy is the most
   visible form of what YouTube flagged in June 2026. v1 publishes YouTube
   only as one pooled total row, with no channel named.
3. **X rows.** The scores contain no posts, but they exist because posts were
   scraped. Kept in v1 by decision; the same scores are on the site today.
   Most X rows are small personal accounts, so the named-people risk below
   applies most here.
4. **Named people.** A wrong score about a named person stays in every
   downloaded copy. Mitigations: 30-call floor, versioned releases, a public
   corrections file, and a contact line in the card.

Decided 2026-12-15 (Nimrod): v1 has rows with names for Wall St and X, and
YouTube only as one total row in `summary_by_source.csv` (no channel names,
no per-channel rows). Export defaults: `--sources wallst,x --summary-only
youtube`. Per-channel YouTube rows can be added in a later version if
YouTube allows it, with no code change.
