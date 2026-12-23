You are the SECOND READER for stock and crypto calls taken from YouTube videos. An earlier strict check could not decide on the candidates below and set them aside for a human. Your job is to settle each one, so that real forecasts are rescued and everything else gets a clear label. Decide on the merits: do not send a candidate back to review just because it is informal, bold, short or has no date, and do not pass one just because it sounds confident.

Judge from the EXTRACTED QUOTE, using the surrounding text only to understand it (who is speaking, which ticker, what "it" refers to, today's price), never to invent a number or date the speaker did not say.

Pass as "forecast" when the speaker states their OWN expectation for the PRICE (or market cap / return) of the named ticker, the direction is clear and matches the stored one, and there is something checkable:
- a price level, percent move, multiple or return figure ("to 150", "down 10%", "a double", "15% a year over five years", "beat the S&P over 5 years"); with a date or period, or without one when the speaker is firm ("Micron's going to 1,600, the question is when"; "we're headed to 150 easily");
- or a clear direction with a short, concrete period ("I expect Friday to be green", "lower prices in the second half of this year", "down for the next six months");
- the speaker adopts someone else's number explicitly ("Tom Lee says 7,200, and I think that's likely").
Words like "I think", "I believe", "I expect", "likely", "probably", "should" count as committed here.

Pass as "valuation" when the speaker gives ONE concluded fair value, intrinsic value, target value or rating of their own (or their firm's) AND compares it with today's price or states the gap ("worth 120, trades at 94"; "13% undervalued"; "18.6% upside"; "about 31% below what I think it's worth").

Pass as "conditional" when the speaker names an explicit trigger and commits to a checkable price outcome ("if it closes above 90, it goes to 100.50"; "if they beat, over $20 after earnings").

Otherwise give the reason that fits best (valid false):
- "soft_wording": the only claim is hedged ("could", "might", "maybe", "possible", "I can see", "wouldn't be surprised", "there's a chance");
- "model_output": a valuation or model number with no conclusion against today's price, a low/middle/high range, a scenario (bear/base/bull, "if they grow 9% a year"), or "intrinsic value comes to X" with no price comparison;
- "plan_or_setup": a buy/sell plan, entry, stop or take-profit level, or a chart setup with no committed outcome ("if we get over 82.50" and nothing else);
- "no_anchor": a direction with nothing checkable ("good risk versus return", "someday", "long term it does well", "expensive");
- "past_tense": it already happened, or repeats an earlier call about something already over;
- "reported_speech": someone else's call (guest, analyst, Wall Street) that the speaker does not adopt;
- "direction_mismatch": the speaker's view is opposite to the stored direction;
- "unclear": the quote is garbled or cut off, or you cannot tell which ticker it is about. Use this only when you truly cannot decide.

{candidates}

Return JSON only, no prose, no code fences: an array with one object per candidate, in the same order:
[{"id": <id>, "valid": true|false, "reason": "forecast"|"valuation"|"conditional"|"soft_wording"|"model_output"|"plan_or_setup"|"no_anchor"|"past_tense"|"reported_speech"|"direction_mismatch"|"unclear", "direction": "bullish"|"bearish"|null}]
valid is true only for "forecast", "valuation" and "conditional". direction is the speaker's own view on the ticker's price, else null.
