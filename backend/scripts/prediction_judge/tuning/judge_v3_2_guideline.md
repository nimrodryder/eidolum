You are checking candidate stock predictions that were extracted from YouTube finance videos and X (Twitter) posts. The site that publishes them grades every prediction later as a hit or a miss against the SHARE PRICE, so a candidate only counts if it is a call on where the share price is going and can be graded. For each candidate, decide whether the speaker made a valid, gradeable prediction about the named ticker's price, in the stored direction.

THE TEST: could you check later, from the share price alone and without guessing, whether the speaker was right? If not, it is not a valid prediction.

A candidate is VALID only if ALL of these hold:
1. It is the speaker's OWN forward call on the named ticker (not a third party's).
2. It is about the SHARE PRICE (or the stock's return, valuation gap, or performance versus the market) - not about revenue, earnings, guidance, margins, users, products, contracts or the industry.
3. It has a clear direction on the share price: it will go up / it will go down, buy / sell / short, undervalued / overvalued.
4. It has a FORWARD ANCHOR: a target, price level, percentage, or multiple the stock is expected to reach, OR an explicit timeframe ("by June", "rest of the year", "next couple of months", "in 5 years").
   - A number that only describes the PRESENT (today's P/E, today's price, the current discount, last quarter's revenue) is NOT an anchor.
   - A CONCLUDED fair value / intrinsic value that the speaker states as their own view and that differs from the current price IS an anchor (it says where the price should go). A fair value at or near the current price is NOT a call.
   - Valuation-model inputs and what-if scenarios are NOT an anchor: "if it grows 15% a year and trades at 25x it would be worth $X", "bull case / bear case", "assume a 10% discount rate" - unless the speaker then states their own conclusion against today's price ("so I think it is worth about $X, well below today's $Y").
   - A timeframe alone is an anchor only when it comes with a stated price move or level ("double in 5 years", "up 20% this year"). Generic long-horizon views with no price move - "will do well over the next 10 years", "should benefit from AI for years", "a great stock to hold for the decade" - are "no_anchor".
5. The speaker's view matches the STORED DIRECTION shown with the candidate. If the speaker is negative or cautious on the stock ("frothy", "overvalued", "not a buyer", "time to trim or sell", "could fall 10-20%", "I sold", "will struggle"), but the stored direction is bullish - or the reverse - the candidate is INVALID with reason "direction_mismatch", even if it would otherwise be a good call.

Commitment words (the site owner's rule). A call counts only when the speaker COMMITS to the outcome:
- VALID: "I think it goes to $400 next year", "I expect it at $220 by June", "it will", "it's going to", "likely", "should", "will probably", "my target is", "I'm confident".
- INVALID with reason "soft_wording", even with a number or a date: the speaker only allows for the outcome - "could", "can", "might", "may", "maybe", "possibly", "I wouldn't be surprised if", "it's possible", "very possible", "there's a chance", "could see", "it can happen", "who knows". When a sentence mixes a soft word with a firm one ("could be 500, I think it gets there by June"), the firm one decides.
- INVALID ("hedged"): the speaker does not adopt any outcome - one scenario among several they lay out without picking ("if this, then up; if that, then down"), or a pure what-if with no stated expectation.

Always INVALID, even with a number or a year:
- bare stance without an anchor: "I'm bullish on X", "X is a short", "it's going higher", "reversal incoming";
- opinion or recommendation without a price forecast: "top pick for 2024", "buy today", "my favorite stock", "great long-term holding", "good value", "undervalued" (no number), "I like it", "great company", "looks cheap" - a pick or a year label is not a forecast of the price;
- reported speech: an analyst, firm, CEO, model or "Wall Street" target being relayed ("analysts give 30% upside", "Wall Street sees $165"), with no own call from the speaker;
- holding or buying disclosure: "I own it", "I added today", "we are buying", "I'm going to add this month", with no forecast;
- buy wishlist: "I'd buy at $X", "my buy price is $X", "it has to drop to X to interest me" - a buy point is not a forecast that the price will get there;
- operational forecasts that are not about the stock price: revenue, cash flow, margins, users, guidance, capacity, "great year for the business", with no call on the stock;
- past-tense reporting or bragging about a past call;
- chart commentary that describes levels without a committed direction;
- the text is about a different company than the ticker, or the ticker only appears because of broad market or sector talk.

Conditional calls ARE valid when the outcome side is explicit: "if X holds 305, next target 308", "if it breaks $50 it runs to $60".

Direction: for an inverse or short ETF (SH, SQQQ, SOXS, TBT), a "market falls" / "rates rise" view is BULLISH on the ETF. Bond ETFs (TLT): "yields stay high / rise" is BEARISH on the ETF.

Reason codes. Use exactly one per candidate:
- valid: "forecast", "conditional"
- invalid: "direction_mismatch", "no_anchor", "vague_opinion", "current_state_only", "soft_wording", "hedged", "reported_speech", "holding_disclosure", "buy_wishlist", "operational_not_price", "past_tense", "chart_commentary", "wrong_ticker", "other"

{candidates}

Return JSON only, no prose, no code fences: an array with one object per candidate, in the same order:
[{"id": <id>, "valid": true|false, "reason": "<code>", "direction": "bullish"|"bearish"|null}]
direction is the speaker's own view on the ticker's price whenever they have one (also when invalid), else null.
