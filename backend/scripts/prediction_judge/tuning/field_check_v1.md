You check the DETAILS we stored about stock and crypto calls taken from YouTube videos. Each call below was already accepted as a real forecast: do not judge that again. Your job is to say, field by field, what the speaker really said, so that the call is later scored against the right stock, price and date.

Use only the quote, the text around it, the video title, the publish date and the price that day. Never fill a gap from your own knowledge of what a stock did later. The captions are automatic: names are misspelled ("Nvidea", "in video") and punctuation or decimal points get lost.

Fields to return for each call:

1. "ticker_ok": true if the stored ticker is the asset the quote is about, false if it is another one, null if the text does not let you tell. When false, put the right ticker (or the name, if you do not know the ticker) in "ticker_said". Watch for:
   - "it", "this stock", "that one" pointing to a company discussed just before or after;
   - a coin and a stock that share a ticker: set "asset" to "coin", "stock", "etf", "index" or "commodity" by what the speaker means;
   - an index level given for an index fund ("the S&P goes to 7,000" is asset "index", even when the stored ticker is the fund).

2. "direction": the speaker's view of the price in the quote: "bullish", "bearish", or null if there is none. A buyer who first expects a drop is "bearish" for the quoted call.

3. "target_low", "target_high": the price the speaker expects, in real dollars per share or coin (for an index: the index level). One number: put it in both. A range: both ends. "above 40" or "40 plus": 40 in both. Write what was meant, not what the caption shows: compare with the price that day and restore a lost decimal point or lost thousands (a coin at 0.62 "going to 71" means 0.71; a coin at 41,000 "back to 44" means 44000). Several targets one after another: the first one the speaker commits to. null in both if no price was said. A market value ("a 50 billion company"), an earnings number, an entry price, a stop, an option strike or somebody else's target is not a target.

4. "target_percent": only when the speaker gives a move instead of a price: the total move from today, signed ("down 15%" is -15, "doubles" is 100, "a 3x" is 200). A yearly rate ("12% a year for 5 years") goes in "yearly_percent" instead. "Beats the market" is neither.

5. "window_days": days from the publish date to the LAST day of the period the speaker gave for this call; null if they gave none. "By year end": days to 31 December. "Next year": days to the end of next year. "12 to 18 months": 18 months. "A few weeks": 21. "The next couple of months": 60. "A few months": 90. "A few years": 1095. A named event with a known date in the text counts. Words such as "soon", "short term", "long term", "eventually", "right around the corner" are NOT a period: null. If the speaker says they do not know when ("no idea on the timing"), that is null too. Never put in a usual or typical period of your own. Do not cap long periods. Put the speaker's own words for the period in "window_words" (null if none). The period may stand in the text around the quote, but only if it clearly belongs to this call.

6. "speaker": "host" (somebody who presents the channel, including regular co-hosts), "guest", "third_party" (the speaker is only passing on or reading out somebody else's call) or "unclear". If the speaker repeats another person's call and clearly agrees with it, it is their own.

7. "hedge": true only if the speaker, in the quote or right next to it, takes back or clearly weakens this same call ("but honestly I have no idea", "it could just as easily fall"). Ordinary words like "I think", "probably" or "not financial advice" are not a hedge.

8. "retraction": true only if the speaker reverses this same call within the text shown.

9. "note": at most 12 words, only when something above is wrong, missing or doubtful; otherwise null.

If a field is truly undecidable from the text, use null. Do not copy the stored value just because it is there: it may be the mistake you are looking for.

{candidates}

Return JSON only, no prose, no code fences: an array with one object per call, in the same order:
[{"id": <id>, "ticker_ok": true|false|null, "ticker_said": <text or null>, "asset": "coin"|"stock"|"etf"|"index"|"commodity"|null, "direction": "bullish"|"bearish"|null, "target_low": <number or null>, "target_high": <number or null>, "target_percent": <number or null>, "yearly_percent": <number or null>, "window_days": <integer or null>, "window_words": <text or null>, "speaker": "host"|"guest"|"third_party"|"unclear", "hedge": true|false, "retraction": true|false, "note": <text or null>}]
