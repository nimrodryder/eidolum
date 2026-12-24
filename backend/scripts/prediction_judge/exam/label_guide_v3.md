# Guide for labelling exam rows, v3, 2026-12-23

v3 follows the project's definition page v1.16 (2026-12-23 13:04 UTC) and the versioned word
list version 11. Each rule below is marked OWNER (decided by the owner) or PROPOSED (written
by the team, not yet decided). Labels that depend on a PROPOSED rule are flagged, so the exam
can be scored with and without them.

For a reader who has not seen any reader prompt, filter prompt or filter verdict. Each row is
one stored call: a ticker, the stored direction, a quote and the text around it (and for X, the
post). Decide which group the call belongs to. Use all the text you are given: a frame said
earlier ("my ten stocks for next year") applies to a stock named later (OWNER).

## The groups (one per row)

Decide in this order and stop at the first that fits (PROPOSED order):
1. who said it and when, 2. soft wording on the outcome, 3. "if" with a firm or "probably"
outcome, 4. "probably" without "if", 5. the kind of claim.

- R    Not the speaker's own: a guest, an analyst, a news source, a quote, a co-host (">>"),
       or a panel where the speaker is unclear. A number from someone else counts as the
       speaker's only if they say it in their own sentence ("I think 800 too") (PROPOSED).
- S    Soft wording on the outcome, even with a number or an "if": could, might, maybe, can,
       potential, I wouldn't be surprised, there's a chance, a chance of 50% or less (OWNER for
       could/maybe/wouldn't be surprised and chance <= 50%; can/potential PROPOSED).
- C    A condition with a firm (or "probably") price outcome: "if it breaks 100 it goes to 150",
       "if rates fall this goes to 200" (OWNER). when/once/as long as/unless = if (PROPOSED).
       A condition with no price outcome is O (PROPOSED). A model result that depends on a
       condition is FV (PROPOSED).
- SP   "Said probably": probably, likely, should, my guess, looks like it's heading to / on the
       way to, I'm not sure about this, a stated chance above 50%, on the price itself (OWNER).
       Good chance / high chance with no number = same (PROPOSED). If two readings of where the
       doubt sits are possible, SP (PROPOSED).
- Then the kind of claim, for firm wording. Firm wording includes: I think, I expect, I feel,
       I'm pretty sure, I estimate, my price target is, just a matter of time (OWNER); I believe,
       I bet (PROPOSED). "I could be wrong", "not investment advice", "unless the whole market
       crashes" change nothing (OWNER).
  - P    A firm claim on the price of a traded asset (stock, coin, index, ETF, commodity) WITH a
         clear time: a number with a unit or a calendar point ("in 7 days", "by year end", "in Q1",
         "in the next two quarters", "a year or two from now"; a range of times counts by its end)
         (OWNER). With a price target, or direction only ("will be lower by year end";
         "I'm bearish on it for the next 6 months") (OWNER). "New all-time high by year end" (OWNER).
         A very wide range with a time ("100 to 500 within a year") is P, scored on direction only
         (OWNER). "Will rise 20% in the coming year" is P (OWNER). A model price called "my price
         target" with a time is P (PROPOSED).
  - ND   The same firm price claim with NO clear time ("no date"): no time at all, or a vague one
         ("soon", "in the coming weeks", "eventually", "long term", "in the next few quarters",
         "in the coming years") (OWNER). A level in words with no time ("back to its high") (PROPOSED).
         "I'm bullish/bearish on it" with no time (OWNER: no points; PROPOSED: shown on this line).
         A firm target said without time and the same target later with "can" plus a time stays
         ND (OWNER). Doubt only on the time ("it gets to 10,000, maybe it takes a few years") = ND
         (OWNER). A year that appears only in the calculation is not the time (OWNER).
  - SM   Direction "sometime" inside a period, with no price ("sometime this year Apple will be
         lower") (OWNER). With a price ("sometime this year it hits 90") it is P (PROPOSED).
  - LIM  A floor or a ceiling: "won't drop below 57,000", "won't go back to its high this year",
         "no new high" (OWNER), with or without a time (PROPOSED for the floor with a time).
  - CMP  A comparison: "will beat the market", "will outperform Nvidia" (OWNER).
  - SCN  Scenarios: "in the bull case it's 300"; several numbers for different cases ("80 if bad,
         150 most likely, 250 if good") (OWNER). One scenario stated as the speaker's own
         expectation is a normal call (PROPOSED). Valuation-model cases (base/bull/bear) are FV
         (PROPOSED).
  - FV   Fair value: a value or return stated as a number with no claim the price gets there
         ("worth 263, trades at 198"; "at today's price it's worth a 20% yearly return"; "7-8% a
         year from the dividend or the price") (OWNER). A % gap from an unstated fair value
         (PROPOSED). "Undervalued" or "margin of safety" with no value is O (PROPOSED).
  - HU   Held undecided: "almost guarantee", "almost 100%" (OWNER).
  - O    Everything else about the asset that is not a checkable price claim: opinion ("good buy",
         "cheap", "I like it", "will do very well", "massive gains coming", "it'll be a loved stock
         over the next year or two") (OWNER for these examples); a buy point or plan ("I'd buy at
         40") (OWNER); a measurement of today ("17% left to a new high") (OWNER); a time with no
         price claim ("great stock for 5 years") (PROPOSED); talk about a past call (PROPOSED);
         "watching for", "strong case for", "I understand ... will" (OWNER); a whole sector with no
         fund or index named (PROPOSED); a condition with no price outcome (PROPOSED).
  - B    Not about the asset's price: the company or the economy (revenue, deliveries, rates,
         recession), products, news, or the asset is only mentioned (PROPOSED: kept as its own group).

## Other fields

- direction: bullish, bearish or empty, as the speaker means it for this row ("going to zero" =
  bearish, no target) (OWNER). The script compares it with the stored direction.
- target: the number if one was said (a range: both ends), else empty.
- time: the time words as said, else empty.
- rests_on_proposed: yes if your group depends on a PROPOSED rule, else no.
- unsure: yes if you hesitated between two groups; name the other group in notes.
- notes: one short line, no more than 20 words, never copy more than 12 words of the text.

## Output: one CSV per pass

exam_id,group,direction,target,time,rests_on_proposed,unsure,other_group,notes

## Rulings added after the two passes (applied to every row by a targeted re-read)

These three owner rulings came after the passes and were applied by re-reading every row they
could touch (label_rev def_v1.16+C23-25_words_v15). Any later reader of this guide applies them.
- C23 "I would be surprised if it does not get to X" is firm, the same as saying it will (OWNER).
- C24 A calculated price that WILL BE, said with a time ("by 2027 that puts it at 300") is a
  forecast (P, or ND without a time) (OWNER). A calculation with no "will" stays FV.
- C25 "I'm looking for X at this level" is firm (OWNER); "watching for X" is O (OWNER).
