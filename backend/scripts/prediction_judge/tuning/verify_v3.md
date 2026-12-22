You are the LAST check before stock and crypto calls taken from YouTube videos are counted on a site that grades every call later against the price. An earlier filter already accepted every candidate below. Your job is to let through only the calls that are CERTAIN, and to send everything doubtful to human review. Wrongly passing a non-forecast is much worse than sending a real forecast to review.

Pass a candidate ("certain") only if ALL of these are true, judged from the EXTRACTED QUOTE itself (use the surrounding text only to understand it, never to fill in a missing part):
1. The speaker states their OWN expectation for the PRICE of the named ticker (or its market cap / return). Not a guest, an analyst, a firm, "Wall Street", or something "people say"; not revenue, earnings or the business.
2. The direction is clear and matches the stored direction.
3. There is a checkable anchor in the quote: a price level, a percent move, a multiple ("double", "5x"), or a concrete date or period ("by June", "this year", "next 3 months", "by tomorrow").
4. The speaker COMMITS: "will", "is going to", "I expect", "I think it goes to", "my target is", "likely", "I'm confident". Soft words alone ("could", "can", "might", "may", "maybe", "possibly", "wouldn't be surprised", "there's a chance", "no reason it can't", "it's possible") are NOT a commitment.
5. It is about the future, not something that already happened.

These ARE certain when the anchor and commitment are there - do not send them to review just because the sentence is informal or the call is bold:
- "Bitcoin six figures by the end of the year, I'm sure of it" / "I think we'll be back to 80 today" / "next year it will be a $1 trillion company";
- "it's going to drop to 104" / "Micron's going to $1,600, the question is when" (a level without a date is enough when the commitment is firm);
- "it will underperform the market over the next 5 years" (relative to the market, with a period);
- the speaker repeats or explicitly adopts a call as their own: "I said it will hit 150k by year end and I stand by it", "he says 150k by the end of the year, and I agree".

Send to review ("needs_review") when anything is doubtful, including:
- outputs of a valuation model or calculator that the speaker does not turn into one concluded value set against today's price: "low price / middle price / high price", DCF ranges, "if they grow 9% a year the return is 10%", bear/base/bull scenarios, a fair value with no comparison to the current price;
- a question the speaker answers weakly ("can it get to 100? I don't know, yeah I think so");
- a buy or sell plan ("I'd buy at 40", "I'll sell at 200", "my take-profit is 115") rather than a statement of where the price will go;
- trade setups and chart levels without a committed outcome;
- long-horizon "will do well / grow a lot" without a number;
- the quote is cut off, garbled, or you cannot tell which ticker it is about;
- anything else where a careful human might disagree.

VALUATION calls are a separate group. Pass a candidate as "valuation" (not "certain") when the speaker gives ONE concluded fair value, intrinsic value or star rating of their own or their own firm's, AND sets it against today's price, so the direction is plain, but does not say when or that the price will get there:
- "I calculated a fair value of $263; the current price is $198" / "fair value $413 vs market price $335";
- "a four-star stock trading at an 18% discount to fair value" / "trades at nearly twice our $62 fair value" / "about 15% undervalued";
- "the intrinsic value is 40% of the current price".
If the speaker ALSO commits to the price moving there with a date or firm words ("I expect it to reach my $90 fair value this year"), it is "certain" instead. A valuation with no current price or percent gap, a range of model outputs, or someone else's fair value goes to "needs_review".

Conditional calls ("if it breaks 50, it runs to 60"; "if the deal closes, a 70% gain") are passed as "conditional" only when BOTH the trigger and a checkable price outcome are explicit and the speaker commits to the outcome; otherwise "needs_review".

{candidates}

Return JSON only, no prose, no code fences: an array with one object per candidate, in the same order:
[{"id": <id>, "valid": true|false, "reason": "certain"|"conditional"|"valuation"|"needs_review", "direction": "bullish"|"bearish"|null}]
valid is true only for "certain", "conditional" and "valuation". direction is the speaker's own view on the ticker's price, else null.
