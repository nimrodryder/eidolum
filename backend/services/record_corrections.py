"""Public list of corrections made to calls AFTER they were locked.

The locked record makes every later edit visible. When we fix something on
purpose (a duplicate profile, a misspelled stock symbol), we say so here, in
plain words, and the /record page shows it next to the live count of changed
calls. Add an entry for every deliberate fix to a locked call; never re-seal.

``calls`` is the most calls this fix can explain (some fixes overlap).
"""

CORRECTIONS = [
    {
        "date": "2026-12-10",
        "title": "Merged duplicate analyst profiles and stock symbols",
        "what": (
            "Some analysts appeared twice under slightly different names "
            "(for example \"Ken Goldman\" and \"Kenneth Goldman\"). We moved "
            "2,824 calls to the right person, corrected 100 calls where the same "
            "stock was spelled two ways (for example BRK-B and BRK.B), and "
            "removed 4 calls that were exact copies of another call."
        ),
        "unchanged": "The company, up or down, price target and date of each call stayed the same.",
        "calls": 2928,
    },
    {
        "date": "2026-12-17",
        "title": "Corrected misread stock symbols on 10 YouTube calls",
        "what": (
            "Our reader turned a few spoken company names into the wrong stock "
            "symbol, so these calls could not be checked. We changed the symbol "
            "on 10 calls to the company the speaker named: VCI to VICI (VICI "
            "Properties, 7 calls), MCP to MCHP (Microchip), OZRK to OZK (Bank "
            "OZK) and WIN to WYNN (Wynn Resorts)."
        ),
        "unchanged": "The person, up or down, price target, date and source of each call stayed the same.",
        "calls": 10,
    },
    {
        "date": "2026-12-21",
        "title": "Corrected the date on 6,574 YouTube calls",
        "what": (
            "Our video reader saved some YouTube calls with the day it read the "
            "video instead of the day the video came out, usually about 7 months "
            "late. We set each of these 6,574 calls to the day its video was "
            "published, and checked again the 2,248 of them that already had a "
            "result, from that day."
        ),
        "unchanged": "The person, stock, up or down, price target and source of each call stayed the same.",
        "calls": 6574,
    },
    {
        "date": "2026-12-23",
        "title": "Corrected the result of 6,374 Wall Street calls on stocks that split",
        "what": (
            "When a stock splits, its past prices are restated on the new scale, "
            "but an analyst's price target stays in the money of its day. Our "
            "checker compared old targets with restated prices, so some calls "
            "were marked wrong or right by mistake. We checked these 6,374 calls "
            "again with the price and the target on the same scale. Calls where the "
            "split could not be read clearly were left as they were for review. "
            "We also hid 15 X posts about a coin or a futures contract that had "
            "been checked against a stock with the same letters."
        ),
        "unchanged": "The person, stock, up or down, price target, date and source of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
    {
        # Date = the day stage B is applied; change it if it goes in later.
        "date": "2026-12-23",
        "title": "Hid 195,881 Wall Street calls that were stored twice",
        "what": (
            "One of our Wall Street data feeds stored many analyst actions twice: "
            "once a day apart, or again under another listing of the same company "
            "(for example a German or London ticker). Both copies were being "
            "checked, so one action counted twice. We kept one row for each action "
            "and hid the 195,881 copies, so they no longer show or count. Nothing "
            "was deleted: each hidden copy points to the row that was kept."
        ),
        "unchanged": "The kept calls are unchanged, and the hidden copies are still stored as they were locked, so no locked call changed.",
        "calls": 0,
    },
    {
        "date": "2026-12-24",
        "title": "Hid 4,640 YouTube and X comments that were not forecasts",
        "what": (
            "We read every live YouTube and X call again against a written rule "
            "for what counts as a forecast. 4,640 were opinions, business news, "
            "words of another speaker or other remarks, not forecasts, so we hid "
            "them. Another 739 are marked \"being re-checked\" and are not scored "
            "until they are read again. Nothing was deleted."
        ),
        "unchanged": "The stored person, stock, up or down, price target and date of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
    {
        "date": "2026-12-24",
        "title": "Corrected the date on 581 more YouTube calls",
        "what": (
            "Our video reader on one machine still saved some YouTube calls with "
            "the day it read the video instead of the day it came out. We "
            "set these 581 calls to the day their video was published and fixed "
            "the reader so it does not happen again."
        ),
        "unchanged": "The person, stock, up or down, price target and source of each call stayed the same.",
        "calls": 581,
    },
    {
        "date": "2026-12-25",
        "title": "Stopped scoring 1,956 YouTube calls that gave no date or hung on an \"if\"",
        "what": (
            "A call is scored only when the speaker said what will happen and by "
            "when. 1,956 YouTube calls did not: 1,160 were a view of fair value, "
            "375 gave no time, and 421 were \"if\" calls, \"probably\" calls or "
            "similar, which we are reading again. They stay on the site with the "
            "reason shown and no longer count for or against anyone. New YouTube "
            "and X calls without a stated time are now stored the same way. "
            "Separately, we added 511 new YouTube calls that do give a date, "
            "found by reading stored video transcripts; each links to its video."
        ),
        "unchanged": "The person, stock, up or down, price target and date of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
    {
        "date": "2026-12-25",
        "title": "Corrected stock prices filed a day late from 7 to 24 December",
        "what": (
            "Our price feed changed the time stamp on its daily prices on "
            "7 December, and our import read it as the next day. So from then on "
            "each day's closing price was stored one day late, some days were "
            "missed, and a few live quotes had been stored as closing prices. "
            "The prices themselves were right; their dates were not. We put "
            "every price back on its own day for 17 November to 24 December and "
            "checked again the 807 calls whose result had read a moved price: "
            "31 changed between right, close and wrong (15 better, 16 worse). "
            "We also fixed the start price of 9 open calls and 68 rows of the "
            "13-week measure. Weekend rows were moved aside, not deleted. "
            "Stocks that split in this period were left for a separate check."
        ),
        "unchanged": "The person, stock, up or down, price target, date and source of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
    {
        "date": "2026-12-25",
        "title": "Set 20,064 Wall Street calls back to the direction of their own rating",
        "what": (
            "From 29 March to 11 April 2026 our checker set the up or down of "
            "some Wall Street calls from the price target against a start price "
            "that, for one feed, still held the analyst's previous target. So "
            "calls rated Buy or Outperform could be stored as calls for a fall, "
            "and the other way round. A fix on 11 April stopped new cases but "
            "did not repair the calls already stored. We set these 20,064 calls "
            "to the direction of their own rating and checked their result again "
            "from stored prices: 17,522 results changed (10,089 from right to "
            "wrong, 5,093 from wrong to right, 2,340 to close). Calls whose "
            "rating, target or wording disagree, or whose prices need a closer "
            "look, were left as they were for review."
        ),
        "unchanged": "The analyst, stock, rating, price target and date of each call stayed the same.",
        "calls": 20064,
    },
    {
        "date": "2026-12-25",
        "title": "Gave 3,506 Wall Street calls back the up or down of their own rating",
        "what": (
            "Until 25 December, each restart of our server set some Wall Street "
            "calls to neutral when the price target sat within 3% of the start "
            "price, whatever the analyst's rating said, and did not check their "
            "result again. We removed that step on 25 December and gave these "
            "3,506 calls back the direction of their own rating (2,423 up, "
            "1,083 down). Their results had been checked with that direction "
            "before, so only 3 changed (2 from right to wrong, 1 from wrong to "
            "right). 89 calls whose prices need a closer look were left as they "
            "were for review."
        ),
        "unchanged": "The analyst, stock, rating, price target and date of each call stayed the same.",
        "calls": 3506,
    },
    {
        "date": "2026-12-26",
        "title": "Checked again 6,466 calls that were scored before the market closed or on a wrong price",
        "what": (
            "Our checker made a call due at midnight of its end date and then "
            "took the nearest stored price, so a call could be scored before "
            "that day's close, with another day's price. We changed the checker "
            "on 26 December to wait for the close, and checked these calls again "
            "with the closing price of their end date. We also put the December "
            "prices of 499 stocks that split back on their own day, and moved "
            "aside 1,610 stored prices that were plainly wrong for one day (for "
            "example a coin's price filed under a fund with the same letters). "
            "302 results changed between right, close and wrong (146 better, "
            "156 worse); for the other calls only the return moved. We also "
            "fixed the start price of 7 open calls and 9 rows of the 13-week "
            "measure. 160 calls whose prices need a closer look, often because "
            "the stock split after the call, were left as they were for review. "
            "No price was deleted."
        ),
        "unchanged": "The person, stock, up or down, price target, date and source of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
    {
        "date": "2026-12-26",
        "title": "Gave 698 Wall Street calls the up or down of their own rating",
        "what": (
            "In March and April 2026 our checker set the up or down of some Wall "
            "Street calls from where the price target sat, not from the analyst's "
            "rating, so a Buy whose target sat under the price was counted as a "
            "call that the stock would fall. We gave these 698 calls the direction "
            "of their own rating (318 up, 380 down) and checked their results again "
            "from our stored prices. From 26 December a price target set on the "
            "other side of the start price is no longer used: such a call is scored "
            "only on whether the stock went the way the rating said. 660 results "
            "changed (323 from wrong to right, 315 from right to wrong, 22 from "
            "close to wrong). 5,850 similar calls whose prices or past scores need "
            "a closer look were left as they were for review."
        ),
        "unchanged": "The analyst, stock, rating, price target and date of each call stayed the same.",
        "calls": 698,
    },
    {
        "date": "2026-12-26",
        "title": "Checked 255 calls with doubtful prices against a second price source",
        "what": (
            "Later on 26 December we compared 255 calls with a second, independent "
            "source of daily prices: the 160 calls left for review earlier that day "
            "and calls whose start or end price was a suspected wrong price. Where "
            "the second source showed the stored score was wrong, and where it "
            "matched our own prices on the days around the call, we fixed it: 128 "
            "calls, of which 20 results changed between right, close and wrong (7 "
            "better, 13 worse); for the others only the return moved. Two of these "
            "put back earlier values that the first check of that day had changed "
            "by mistake, one of them because a stock split was missing from our "
            "list of splits. A second pass checked the 72 calls among the rest that "
            "could still be wrong: 3 more results changed (all to right or close, "
            "one of them the second call affected by the missing split), 2 more returns "
            "moved, and 53 calls whose prices neither source could confirm are now "
            "marked \"being re-checked\": they stay on the site but count in no "
            "score until they are checked (7 of them had counted as right and 1 as "
            "close). The other calls were left as they were, because their stored "
            "score already matched or they are coin calls checked separately."
        ),
        "unchanged": "The person, stock, up or down, price target, date and source of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
    {
        "date": "2026-12-26",
        "title": "Took 122 X calls on coins, gold and oil off the scores",
        "what": (
            "Some X posts were about a coin, a token, gold or oil whose symbol "
            "has the same letters as a listed stock (for example FET, SUI, H, "
            "GOLD and WTI). We checked them against that stock's price, so the "
            "result said nothing about the call. We hid 122 such calls and took "
            "the result off 117 of them (64 had been marked wrong and 53 right), "
            "so they no longer count in anyone's record. From 26 December new X "
            "calls like these are held when they come in."
        ),
        "unchanged": "The person, symbol, up or down, price target, date and source of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
    {
        "date": "2026-12-26",
        "title": "Checked again 3,590 more Wall Street calls and marked 5,070 as being re-checked",
        "what": (
            "We went through the remaining Wall Street calls whose up or down did "
            "not match the analyst's own rating. We gave 3,590 of them the "
            "direction of their rating and scored them again from our stored "
            "prices, at the price level of the call's own date, so a later stock "
            "split no longer changes the result. 2,489 results changed (234 from "
            "wrong to right, 38 from close to right, 104 from wrong to close, 870 "
            "from close to wrong, 831 from right to wrong, 412 from right to "
            "close). Before the change we compared a random sample with a public "
            "second price source: 98 of the 99 calls it could judge agreed, and "
            "calls whose start price could sit on the wrong price level were left "
            "out. For 5,070 calls we could not rebuild the result safely (stored "
            "prices that jump with no split to explain it, an unclear split, a "
            "missing price, or a start price that does not fit the analyst's own "
            "target). They now show \"Being re-checked\" with the direction of "
            "their rating and count in no score until a second price source can "
            "check them."
        ),
        "unchanged": "The analyst, stock, rating, price target and date of each call stayed the same.",
        "calls": 6773,
    },
    {
        "date": "2026-12-26",
        "title": "Fixed the direction and result of 2 Wall Street calls",
        "what": (
            "Two Wall Street calls, on SAND and KLAC, had been checked as neutral "
            "although the analyst's rating said the stock would rise. We gave both "
            "the up direction of their rating and checked them again: both are now "
            "right."
        ),
        "unchanged": "The analyst, stock, rating, price target and date of each call stayed the same.",
        "calls": 2,
    },
    {
        "date": "2026-12-27",
        "title": "Took stock splits out of 130 rows of the 13-week measure",
        "what": (
            "The 13-week measure compares a call's stock with the S&P 500 over the "
            "13 weeks after the call. When the stock split inside those 13 weeks, "
            "our stored prices before and after the split were on different "
            "levels, so a 2-for-1 split read as a 50% fall. We now take a split out "
            "when our list of splits names it for those days, and we fixed 130 "
            "stored rows this way. Before the change we checked them against a "
            "public second price source: 127 agreed with the new value, none with "
            "the old one, and 3 could not be checked. 8 rows that the alpha board "
            "ranks moved; the top 20 and top 100 names did not change. Jumps that "
            "no listed split explains were left as real moves. From 27 December "
            "the daily job that adds new rows uses the same rule."
        ),
        "unchanged": "The person, stock, up or down, price target, date, source and result of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
    {
        "date": "2026-12-27",
        "title": "Put stored prices of 136 stocks back on their real level and checked 72 calls again",
        "what": (
            "When our nightly price job caught up on missed days late, it was given "
            "prices already adjusted for a stock split that happened after those days, "
            "so some stocks had a stretch of days stored at a level 2 to 30 times too "
            "low or too high (for example SITM from 18 August, at a third of its real "
            "price until its 3-for-1 split on 7 December). Using a public second price "
            "source, we put 9,166 such daily prices of 136 stocks back on the price "
            "they really traded at, and added 146 splits that were missing from our "
            "list of splits. The old prices were kept, not deleted. We then checked "
            "again the 72 calls whose dates span such a stretch: 12 results changed (8 "
            "from right to wrong, 2 from wrong to right, 2 from wrong to close), 12 "
            "returns moved, and 8 calls that the second source could not confirm are "
            "now marked \"being re-checked\" and count in no score until they are "
            "checked."
        ),
        "unchanged": "The person, stock, up or down, price target, date and source of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
    {
        "date": "2026-12-27",
        "title": "Set the target or end date that 104 YouTube and X calls actually said, and marked 16 as being re-checked",
        "what": (
            "An automatic check compared each shown YouTube and X call with its own "
            "words. Claude then read every flagged call twice, the second time without "
            "seeing the first answer; no person read them. Only calls where both reads "
            "agreed were changed. For 65 scored calls we stored the target (43) or the "
            "end date (27) that was said, and scored them again: 11 results changed (5 "
            "to right, 2 from right to wrong, 4 from right to close) and 11 are open "
            "again because their new end date has not come. For 39 calls not scored yet "
            "we stored the target (32) or the end date (7) that was said. 16 coin calls "
            "whose stored target was on the wrong scale (for example 70 for 70,000) are "
            "marked \"being re-checked\" and count in no score until the right number is "
            "settled. Ranges were stored as their middle, and calls with several targets "
            "as the last one."
        ),
        "unchanged": "The person, stock, up or down, call date and source of each call stayed the same.",
        "calls": 120,
    },
    {
        "date": "2026-12-27",
        "title": "Put 16 YouTube calls back on the words at their time in the video",
        "what": (
            "For some YouTube calls our reader replaced the saved quote with "
            "another sentence from near the same moment, but kept the original "
            "time in the video. We compared each quote with the video's captions. "
            "For 9 calls we put back the words actually said at the saved time; "
            "for 7 we kept the quote and corrected its time. None of these calls "
            "had a result yet."
        ),
        "unchanged": "The person, stock, up or down, price target, date and source of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
    {
        "date": "2026-12-27",
        "title": "Turned index levels into fund prices on 23 YouTube calls",
        "what": (
            "Some YouTube speakers named a level of the S&P 500 or another index "
            "(for example \"7,600 on the S&P\"), and our reader stored it as a "
            "price target on a fund such as SPY, or on the index itself, which we "
            "cannot price. On 23 such calls we turned the level into the fund's "
            "price with the ratio between the fund and the index on the call's own "
            "date, or removed a target the speaker never said. A converted target "
            "on the wrong side of the fund's price that day was not used. The "
            "label of 20 of these calls now names the fund price and the level as "
            "said, for example \"(S&P 500 at 7,600)\"."
        ),
        "unchanged": "The person, up or down, date and source of each call stayed the same.",
        "calls": 23,
    },
    {
        "date": "2026-12-27",
        "title": "Checked again 12 calls that were scored before their end date's close",
        "what": (
            "12 calls had been scored before the closing price of their end date "
            "was stored, with an earlier price. We sent them back to our checker, "
            "which scored them again with the close of their end date. All 12 "
            "results changed between right, close and wrong."
        ),
        "unchanged": "The person, stock, up or down, price target, date and source of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
    {
        "date": "2026-12-27",
        "title": "Fixed the result of 3 calls across reverse splits, marked 1 as being re-checked, and put back 6 missing daily prices",
        "what": (
            "A second check against a public price source found 3 calls whose "
            "stored result used a price on the wrong side of a reverse split "
            "(XAIR, GAUZ, LGVN): the stock had in fact fallen, so 2 results moved "
            "from right to wrong and 1 from close to wrong. One more call (SFUN), "
            "whose stored return the second source could not explain, is now marked "
            "\"being re-checked\" and counts in no score until it is checked. We also "
            "put back 6 daily prices (BKGFY, SITM, TLKMF) that had been set aside on "
            "26 December with nothing in their place; one SITM call now shows +34.9% "
            "instead of +51.2%. The old values were kept, not deleted. From the next "
            "update, the shown return of 14 calls with a stock split inside their "
            "window is also computed with the split taken out; 13 of them now match "
            "a public second price source, and 1 could not be checked there."
        ),
        "unchanged": "The person, stock, up or down, price target, date and source of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
    {
        "date": "2026-12-28",
        "title": "Hid 12 X calls with a target in another currency or a buy-only-if plan",
        "what": (
            "Ten X posts gave their price target in another currency, such as "
            "Danish kroner, euros or British pence, while we checked them against "
            "the share's dollar price, so the result said nothing about the call. "
            "We hid them, and one of them, which had been marked right, no longer "
            "counts in anyone's record. Two more posts were plans to buy only if a "
            "price was reached; they were stored as calls made now, so we hid them "
            "too. From 28 December new X calls with a target in another currency "
            "are held when they come in."
        ),
        "unchanged": "The person, symbol, up or down, price target, date and source of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
    {
        "date": "2026-12-28",
        "title": "Checked again 454 calls that were scored late on a later price",
        "what": (
            "Some calls were scored days after their end date, with the price of "
            "the day they were scored instead of the close of their end date. We "
            "compared each of 454 such calls, one by one, with a second, public "
            "source of daily prices before changing anything, and sent them back to "
            "our checker, which scored them with the close of their end date. 3 "
            "results changed (1 from close to right, 1 from right to wrong and 1 "
            "from close to wrong); for the other 451 only the saved return moved. "
            "16 calls the second source could not price were left as they were."
        ),
        "unchanged": "The person, stock, up or down, price target, date and source of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
]


def explained_calls() -> int:
    return sum(int(c.get("calls") or 0) for c in CORRECTIONS)
