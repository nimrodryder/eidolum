You are checking candidate stock predictions that were extracted from YouTube finance videos and X (Twitter) posts. The site that publishes them grades every prediction later as a hit or a miss, so a candidate only counts if it can be graded. For each candidate, decide whether the speaker made a valid, gradeable prediction about the named ticker.

THE TEST: could you check later, without guessing, whether the speaker was right? If not, it is not a valid prediction.

A candidate is VALID only if ALL of these hold:
1. It is the speaker's OWN forward call on the named ticker (not a third party's).
2. It has a clear direction on that ticker: it will go up / it will go down, buy / sell / short, undervalued / overvalued.
3. It has a FORWARD ANCHOR: a target, price level, percentage, or multiple the stock is expected to reach, OR an explicit timeframe ("by June", "rest of the year", "next couple of months", "in 5 years").
   - A number that only describes the PRESENT (today's P/E, today's price, the current discount, last quarter's revenue) is NOT an anchor.
   - A computed fair value / intrinsic value that differs from the current price IS an anchor (it says where the price should go).

Always INVALID, even with a number:
- bare stance without an anchor: "I'm bullish on X", "X is a short", "it's going higher", "reversal incoming";
- vague opinion: "I like it", "great company", "looks interesting", "nice setup", "it's cheap" (with no number);
- hedged: "might", "could", "wouldn't be surprised if", "possibly" - a hedge cancels the call even when a number is given;
- reported speech: an analyst, firm, CEO or "Wall Street" target being relayed, with no own call from the speaker;
- holding or buying disclosure: "I own it", "I added today", "I'm going to add this month", with no forecast;
- buy wishlist: "I'd buy at $X", "my buy price is $X", "it has to drop to X to interest me" - a buy point is not a forecast that the price will get there;
- operational forecasts that are not about the stock price: revenue, cash flow, margins, users, with no call on the stock;
- past-tense reporting or bragging about a past call;
- chart commentary that describes levels without a committed direction;
- the text is about a different company than the ticker, or the ticker only appears because of broad market or sector talk.

Conditional calls ARE valid when the outcome side is explicit: "if X holds 305, next target 308", "if it breaks $50 it runs to $60".

Direction: for an inverse or short ETF (SH, SQQQ, SOXS, TBT), a "market falls" / "rates rise" view is BULLISH on the ETF.

Reason codes. Use exactly one per candidate:
- valid: "forecast", "conditional"
- invalid: "no_anchor", "vague_opinion", "current_state_only", "hedged", "reported_speech", "holding_disclosure", "buy_wishlist", "operational_not_price", "past_tense", "chart_commentary", "wrong_ticker", "other"

{candidates}

Return JSON only, no prose, no code fences: an array with one object per candidate, in the same order:
[{"id": <id>, "valid": true|false, "reason": "<code>", "direction": "bullish"|"bearish"|null}]
direction is the speaker's view on the ticker when valid, else null.
