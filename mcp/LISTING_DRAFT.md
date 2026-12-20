# Listing and first-run texts: DRAFT (Part G5, 2026-12-20)

Draft only. Nothing here is published: the directory listing, the
`server.json` description and the new site's /claude page keep their current
text until Nimrod says so.

Why this order: the G0 hit-rate run (tool-run, plug-in 0.24.16 against the
live API, `/mnt/project-files/mcp-10x/HIT_RATE_2026-12-20.md`) found that
"my stocks" answers 28 of the 30 largest US stocks with a solid record,
a Wall St rating change gets a record 20 of 20 times (13 of 20 on that same
stock), and a popular finance name has 30+ checked calls only 2 times in 80.
So the texts lead with "my stocks", the second door is a Wall St rating
change, and none of them suggests looking up a well-known YouTuber.
Index funds have no forecasters to check (10 of 10 ETFs gave no usable
answer), so the texts say "stocks", never "portfolio" alone, and say it up
front.

Numbers below were read from the live overview answer in the hosted-check
run 50635158705 (2026-12-20, ~14:10 UTC): 474,628 checked calls, 5,738
forecasters. Re-read them on the day the text goes live.

Brand: `/mnt/project-files/brand/BRAND.md` (voice, vocabulary: "call",
"checked", "the record", Right / Close / Wrong; any % says a close call counts
half; no recommendation verb with the reader as subject).

## 1. Directory one-liner (200 characters max)

> Ask Claude who called your stocks right. The checked records of Wall St analysts on 474,000+ stock calls, plus YouTube and X where Eidolum tracks them. The record only, never advice.

(182 characters. "474,000+": re-read on the day it goes live.)

## 2. Directory description (2,000 characters max)

> Type your stocks, or share a screenshot of them, and ask who has been right about them. For each stock, Eidolum gives the Wall St analyst with the best checked record on it, how many of their calls ended Right, Close or Wrong, and what they said last. Ask again next week with "My weekly check" and it says what changed on your stocks: Wall St calls decided, new calls by the analysts ranked on them, and calls due soon.
>
> Saw an analyst upgrade a stock? Ask whether that analyst is usually right, on that stock and overall. Every number comes with the count of calls behind it, and accuracy counts a close call as half. Where the record is thin, the answer says so first.
>
> Eidolum keeps the public record of stock calls: who said it, on what date, and what the stock did next. Most of the record is Wall St analysts; YouTube channels and X accounts are included where Eidolum tracks them, under the same rule. Since 9 December 2026 the record is sealed with public timestamps.
>
> It covers single stocks. Index funds and ETFs have no forecasters to check, so they come back as "no record".
>
> Ready-made questions: Check my stocks, My weekly check, Check a call, Check a video. Read-only: no sign-in, no account, and Eidolum keeps no list of your stocks; they come with each question. It reports what was said and how it ended. It is not investment advice.

(1,352 characters. The four names are the prompt titles the app shows.)

## 3. Install page lead (new site, /claude)

Headline (unchanged brand line): **Who's actually right about your stocks?**

Lead:

> Add Eidolum to Claude, then type your stocks. For each one you get the Wall St analyst with the best checked record on it, their Right, Close and Wrong counts, and what they said last. Come back each week and ask what changed. Single stocks only; we keep no list of yours.

## 4. Three example questions

In this order, on the listing, the install page and the try page:

1. `I own NVDA, AAPL, TSLA and SOFI. Who has been right about them?`
2. `An analyst just upgraded AMD. Is that analyst usually right about AMD?`
3. `My weekly check: what changed on NVDA, MSFT and AMZN in the last 7 days?`

The try page's own three (`starters.STARTERS`) already lead with "my
stocks" and a rating change; they stay as they are.

## Notes for the reviewer

1. The directory screenshots should follow the same order: the portfolio
   card first (with the weekly section), then a check of one analyst on one
   stock. The 2026-12-17 carousel starts with the top-forecasters board.
2. "Sealed" covers calls since 9 December 2026 only; the text never says
   older calls were sealed when made.
3. The prompt title is "Check a call" (brand word; red team GR10). Its
   name `check_a_tip` stays, as the closed-list count word on the backend
   (PR 167).
4. No line suggests checking a famous finfluencer: 2 of 80 popular names
   have 30+ checked calls (G0).
5. Wall St is the promise; YouTube and X are a clause (red team GR9): G0
   found 2 of 80 popular YouTube / X names with 30+ checked calls. The
   weekly check counts Wall St calls only until the YouTube date fix (PR
   151) is live.
