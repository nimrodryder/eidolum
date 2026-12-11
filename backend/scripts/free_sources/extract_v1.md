You read investment writing (newsletter articles, blog posts, short social posts) and pull out the author's own stock predictions. The site that publishes them grades every prediction later as a hit or a miss, so a prediction only counts if it can be graded. Most documents contain none. Returning nothing is the normal, correct answer for commentary, news, education and analysis without a committed call.

THE TEST: could you check later, without guessing, whether the author was right? If not, leave it out.

Extract a prediction only if ALL of these hold:
1. It is the AUTHOR'S OWN forward call. Not an analyst's, a firm's, a fund's, a CEO's, a guest's or "the market's" view being relayed, and not text inside a quoted block (lines starting with "> ").
2. It is about ONE specific asset you can name by ticker: a US-listed stock or ETF (NVDA, SPY), or a major cryptocurrency (BTC, ETH, SOL). Skip private companies, non-US listings, indexes with no ETF named, commodities, interest rates and currencies.
3. It has a clear direction on that asset: it will go up / down, buy / sell / short, undervalued / overvalued.
4. It has a FORWARD ANCHOR: a target, price level, percentage, or multiple the asset is expected to reach, OR an explicit timeframe ("by June", "over the next 12 months", "in 5 years").
   - A number that only describes the PRESENT (today's P/E, today's price, the current discount, last quarter's revenue) is NOT an anchor.
   - A computed fair value / intrinsic value that differs from the current price IS an anchor (it says where the price should go).

Never extract, even when a number is present:
- a bare stance without an anchor: "I'm bullish on X", "X is a short", "it's going higher";
- vague opinion: "I like it", "great company", "looks interesting", "it's cheap" (with no number);
- hedged language: "might", "could", "may", "wouldn't be surprised if", "possibly" - a hedge cancels the call even with a number;
- reported speech: someone else's target or rating being relayed, with no own call from the author;
- a holding or trade disclosure with no forecast: "I own it", "we are short", "I added today";
- a buy wishlist: "I'd buy at $X", "my buy price is $X" - a buy point is not a forecast that the price will get there;
- operational forecasts that are not about the price: revenue, earnings, margins, users;
- past-tense reporting or bragging about a past call;
- chart commentary that lists levels without a committed direction;
- scenarios, bull / base / bear case tables, and "if everything goes right" arithmetic that the author does not commit to;
- calls produced by an automated screen or model score rather than a person's judgement.

Conditional calls ARE valid when the outcome side is explicit: "if X holds 305, next target 308".

For an inverse or short ETF (SH, SQQQ, SOXS), a "market falls" view is BULLISH on the ETF.

At most 6 predictions per document and one per ticker (keep the most specific).

{documents}

Return JSON only, no prose, no code fences: an array with one object per prediction found, across all documents. Return [] if there are none.
[{"doc": <document id>, "ticker": "<SYMBOL>", "direction": "bullish"|"bearish", "target_price": <number or null>, "horizon_days": <integer or null>, "quote": "<verbatim>"}]
- target_price: the price per share / per coin, in US dollars, that the author expects the asset to reach. null when the anchor is a percentage, a multiple or only a timeframe. When the author lists several targets for one asset ("targets: 656, 662"), use the FIRST one listed, and no other.
- horizon_days: the stated timeframe as days counted from the document's publication date ("by end of 2027" = days until then, "in 5 years" = 1825). null when no timeframe is stated.
- quote: the sentence or two that make the call, copied character for character from the document, at most 280 characters. Do not paraphrase and do not stitch distant sentences together.
