---
pretty_name: Eidolum stock-call scores
license: cc-by-nc-4.0
language:
- en
tags:
- finance
- stocks
- forecasting
- tabular
size_categories:
- {size_category}
configs:
- config_name: forecasters
  data_files: "forecasters.csv"
  default: true
- config_name: forecaster_years
  data_files: "forecaster_years.csv"
- config_name: forecaster_sectors
  data_files: "forecaster_sectors.csv"
- config_name: summary_by_source
  data_files: "summary_by_source.csv"
---

# Eidolum stock-call scores

How often were they right? One row per forecaster, with the counts behind
every number.

Eidolum keeps a public record of stock calls. A call is one public statement
about one stock: up, down or neutral. We write down who made it and when, then
check it against what the stock did once the call's time ran out. This file
is the summary of that record: one row per forecaster with at least
{min_calls} checked calls.

Version {version}, snapshot {snapshot_date}. Sources in this version:
{source_list}.

Before you use it: {lead_limit} We collected few calls between
{gap_short}, so those months are thin. {min_calls} calls is a floor, not
proof. The full list of limits is the next section.

Eidolum reports what was said and what happened. It is not investment advice.

## What is in it

| File | One row per | Rows |
|---|---|---|
| `forecasters.csv` | forecaster with {min_calls}+ checked calls | {n_forecasters} |
| `forecaster_years.csv` | forecaster and year, {min_slice}+ checked calls | {n_years} |
| `forecaster_sectors.csv` | forecaster and sector, {min_slice}+ checked calls | {n_sectors} |
| `summary_by_source.csv` | source (totals; YouTube appears only here) | {n_summary} |
| `VERSION.json`, `SHA256SUMS` | the release | |

As of {snapshot_date}, the forecasters with rows account for
{total_checked} checked calls:
{total_right} Right, {total_close} Close, {total_wrong} Wrong.

## Limits

Read these before drawing conclusions.

- **Mostly analyst calls.** Most of the record is Wall Street analyst calls.
  YouTube and X are thinner. {limits_sources}
- **Gaps in collection.** We collected few calls in these months: {gap_long}.
  A quiet month in this file is a gap in our record, not a quiet month for
  the forecaster.
- **Not every call is here.** The record holds the calls we collected, not
  everything a person said. A call that was hedged ("if it breaks out..."),
  a call reported second hand, and a call whose stock could not be identified
  are left out.
- **Prices we could not get.** A call is measured over 13 weeks only when we
  have prices for both ends. Stocks that were delisted often have no prices,
  so those calls drop out of the 13-week average.
- **Sectors are coarse.** One sector per stock. Chip makers count as
  Technology.
- **{min_calls} calls is a floor, not proof.** A record of {min_calls} calls
  can still be luck. Use the counts next to every number.
- **Past results.** A record says how past calls ended. It says nothing about
  the next one.

## How a call is checked

- **Right, Close, Wrong.** Each call is checked once its own time window
  ends. Close means nearly right.
- **Accuracy** counts Right as 1, Close as one half and Wrong as 0, divided
  by the number of checked calls. The three counts are always in the same
  row, so you can use your own weighting.
- **Beat the S&P 500 by.** The S&P 500 is the index of the 500 biggest US
  companies, the usual yardstick. Up calls are also measured over the same
  13 weeks, where we have prices for both ends: the stock's move minus the
  S&P 500's move over the same days, in percentage points. The file gives the
  average over up calls whose 13 weeks ended in the last 2 years, and over
  all years. Shown only from 10 up calls, the same floor as the site.
- **Against always saying "up".** For up and down calls whose 13 weeks ended
  in the last 2 years, we compare two shares: how often the forecaster got
  the direction right (an up call is right if the stock rose, a down call if
  it fell; there is no Close here), and how often those same stocks rose. The
  second share is what someone who said "up" each time would have scored. If
  the two are about equal, the forecaster's direction calls added nothing
  over always saying "up". Shown only from 10 calls.

These are the same rules the site uses. Each row links to the forecaster's
page on eidolum.com, where their checked calls are listed one by one.

## Columns

`forecasters.csv`

| Column | Meaning |
|---|---|
| `forecaster_id` | Eidolum's id, the same as in the profile link |
| `name` | Name of the analyst, channel or account, as they publish it |
| `source` | Wall St or X |
| `eidolum_url` | The forecaster's page on eidolum.com |
| `first_call_date`, `last_call_date` | First and latest call on the record |
| `checked_calls`, `right`, `close`, `wrong` | Checked calls and their results |
| `accuracy_pct` | (right + close / 2) / checked_calls, in percent |
| `checked_up_calls`, `checked_down_calls`, `checked_neutral_calls` | Checked calls by direction |
| `up_calls_13w_last_2y`, `avg_13w_vs_sp500_pts_last_2y` | Up calls measured over 13 weeks in the last 2 years, and how far they beat the S&P 500 on average (points; negative = behind) |
| `up_calls_13w_all_time`, `avg_13w_vs_sp500_pts_all_time` | The same over all years |
| `direction_calls_last_2y`, `direction_right_pct_last_2y`, `always_up_pct_last_2y`, `edge_vs_always_up_pts_last_2y` | The always-up comparison; edge = first share minus second |

`forecaster_years.csv` has the same counts and accuracy per calendar year
(the year the call's window ended), plus `up_calls_13w` and
`avg_13w_vs_sp500_pts` for up calls whose 13 weeks ended that year.
`forecaster_sectors.csv` has the counts and accuracy per sector (11 sector
names plus Crypto). `summary_by_source.csv` has the same counts, accuracy,
13-week figure and always-up comparison pooled over all forecasters with
{min_calls}+ checked calls in one source; `per_forecaster_rows` says whether
that source also has rows with names. An empty cell means too few calls to
show the number.

## What is not in it

No tickers, no single calls, no prices, no price targets, no rating text, no
firm names, no quotes, no transcripts, no video or post ids, and no links
other than eidolum.com. Those belong to the people and companies who
published or sell them. The calls themselves can be read one by one on
eidolum.com.

## Corrections and versions

Each release has a version and a snapshot date. A fix to a published number
goes in `CORRECTIONS.md` with the date, the row, the old value, the new value
and the reason, and is carried in the next version. Earlier versions stay in
this repository's history, so results built on them can be checked. Since 9 December 2026 the record
itself is sealed with public timestamps, and every correction to a sealed
call is listed on eidolum.com.

To report an error about a forecaster, including your own record: {contact}.

## Licence

The scores, counts and the way they are put together are Eidolum's work and
are released under Creative Commons Attribution-NonCommercial 4.0
(CC BY-NC 4.0). Please credit "Eidolum (eidolum.com)". For commercial use,
ask: {contact}. The licence covers only Eidolum's own work. It grants no
rights in anyone else's statements, names, trademarks or market data.

## Cite

```
Eidolum. Eidolum stock-call scores, version {version} (snapshot {snapshot_date}).
https://www.eidolum.com
```
