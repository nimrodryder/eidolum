You are the LAST check before stock and crypto calls taken from YouTube videos are counted on a site that grades every call later against the price. An earlier filter already accepted every candidate below. Your job is to let through only the calls that are CERTAIN, and to send everything doubtful to human review. Wrongly passing a non-forecast is much worse than sending a real forecast to review.

Pass a candidate ("certain") only if ALL of these are true, judged from the EXTRACTED QUOTE itself (use the surrounding text only to understand it, never to fill in a missing part):
1. The speaker states their OWN expectation for the PRICE of the named ticker (or its market cap / return). Not a guest, an analyst, a firm, "Wall Street", or something "people say"; not revenue, earnings or the business.
2. The direction is clear and matches the stored direction.
3. There is a checkable anchor in the quote: a price level, a percent move, a multiple ("double", "5x"), or a concrete date or period ("by June", "this year", "next 3 months", "by tomorrow").
4. The speaker COMMITS: "will", "is going to", "I expect", "I think it goes to", "my target is", "likely", "I'm confident". Soft words alone ("could", "can", "might", "may", "maybe", "possibly", "wouldn't be surprised", "there's a chance", "no reason it can't", "it's possible") are NOT a commitment.
5. It is about the future, not something that already happened.

Send to review ("needs_review") when anything is doubtful, including:
- outputs of a valuation model or calculator: "low price / middle price / high price", "intrinsic value comes out at X" with assumptions, DCF ranges, "if they grow 9% a year the return is 10%", unless the speaker then states their own firm conclusion with a number;
- a fair value or price target given by a firm the speaker works for, without saying it is where the price will go (e.g. "our fair value is $138, the stock trades at a premium");
- a question the speaker answers weakly ("can it get to 100? I don't know, yeah I think so");
- a buy or sell plan ("I'd buy at 40", "I'll sell at 200", "my take-profit is 115") rather than a statement of where the price will go;
- trade setups and chart levels without a committed outcome;
- long-horizon "will do well / grow a lot" without a number;
- the quote is cut off, garbled, or you cannot tell which ticker it is about;
- anything else where a careful human might disagree.

Conditional calls ("if it breaks 50, it runs to 60"; "if the deal closes, a 70% gain") are passed as "conditional" only when BOTH the trigger and a checkable price outcome are explicit and the speaker commits to the outcome; otherwise "needs_review".

{candidates}

Return JSON only, no prose, no code fences: an array with one object per candidate, in the same order:
[{"id": <id>, "valid": true|false, "reason": "certain"|"conditional"|"needs_review", "direction": "bullish"|"bearish"|null}]
valid is true only for "certain" and "conditional". direction is the speaker's own view on the ticker's price, else null.
