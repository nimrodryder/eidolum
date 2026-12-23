# Guide for reading a whole video by hand (fresh hand-read sets), v2, 2026-12-23

v2 follows the owner's rules of 2026-12-23 (project definition page v1.0, lines 3, 4 and 8):
"probably" and "likely" are soft; "I think" and "I expect" are firm; a call needs a number or a
time; a fair value stated against today's price is its own group, not a firm forecast.

For a reader who has not seen any reader prompt, filter prompt or reader output. You get
transcripts only. Read each transcript in full, start to end. Do not keyword-search instead
of reading. Use the whole video as context: a frame said early ("my ten stocks for next
year") applies to a stock named later.

## What to list

Every statement about a specific stock, coin, ETF or index, one row per statement.
Two tickers in one sentence give two rows. A later, different call on the same ticker is a
new row. The same call said again later (same ticker, same direction, same number or
outcome) is listed once as its fullest statement, and every repeat gets label DUP.

## Labels (the speaker is the host unless the text shows otherwise)

- P  a firm forecast by the host about this asset's price: a target price, a percent move, or
     a clear up/down outcome tied to a time ("by next year", "in 12 months").
     "I think" and "I expect" are firm wording. A call needs a number or a time: "it will go
     up", "I'm bullish", "good buy", "cheap" alone are O.
     A target worked out on air ("4,800 plus 80% is about 8,640") counts as the host's target
     when the host states it as theirs.
- C  a conditional forecast by the host: an explicit trigger AND a checkable price outcome the
     host commits to ("if it breaks 50 it goes to 60", "if earnings beat, this is a 200 stock").
     A chart level counts only when the host states the level that triggers it and the price
     outcome; "support at X" with no next move is O.
- S  soft or hedged wording, even with a number: could, might, maybe, probably, likely,
     I wouldn't be surprised, there's a chance. Not a forecast.
- FV a single concluded fair value stated against today's price ("it's worth 80, it trades at
     50") with no claim that the price will get there. Its own group, not a forecast here.
- O  opinion, recommendation or feeling without a checkable outcome: "I like it", "great
     company", "I'm buying more", "undervalued" with no number, model ranges or scenarios
     (bear/base/bull), buy or sell plans ("I'd buy at 40"), talk about a past call
     ("I said last year it would hit 200").
- B  not about the share price: business results or forecasts (revenue, profit, launch dates),
     products, news, earnings facts, or the asset is only mentioned.
- R  a forecast from someone else (an analyst, a guest, a news source, a co-host marked by ">>")
     that the host does not make their own in their own sentence.
- DUP  a repeat of a call already listed (see above).

When unsure between P/C and anything else, pick the other label and write why in notes.

## Output: one CSV per pass

video_id,label,ticker,direction,target_or_outcome,horizon,locator,char_offset,notes

- direction: bullish, bearish or empty.
- locator: 8 to 25 consecutive words copied exactly from the transcript, from the statement.
- char_offset: where the locator starts in the transcript string (0-based). Check that
  transcript[char_offset:char_offset+len(locator)] == locator for every row.
- A video with nothing to list still counts as read: write one line in the pass log.
