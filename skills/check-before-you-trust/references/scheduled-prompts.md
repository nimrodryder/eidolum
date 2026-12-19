# Ready prompts for scheduled checks

Offer these when the user wants a recurring check. They paste one into a
scheduled task (or a weekly reminder) in their Claude app. Replace the
bracketed parts. Each prompt uses the Eidolum connector only, is
read-only, and asks for no advice.

## 1. The people I follow (weekly)

> Every Monday: use Eidolum (eidolum_watchlist) for [Dan Ives, Goldman
> Sachs, Meet Kevin]. For each: calls checked in the last 7 days and how
> they turned out, any new calls, and their record in one line ("proven
> record", "not proven yet" or "weak record", with % right and return vs
> the S&P 500). Under 120 words. No buy or sell advice.

## 2. My stocks (weekly)

> Every Friday: use Eidolum (eidolum_portfolio_check) for [AAPL, NVDA,
> TSLA]. For each stock: who has the best checked record on it and what
> they said last, with dates. Name stocks Eidolum has no data on. No
> grades, no buy/sell/hold.

## 3. What gets decided this week

> Every Monday: use Eidolum (eidolum_decided_soon, 7 days) and list the
> calls whose check date falls this week: who said what, when, and their
> record. These calls are still open: do not present them as a forecast.

Keep the names and tickers in the prompt itself: Eidolum keeps no list
for the user.
