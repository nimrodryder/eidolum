// A short guide for AI assistants (llms.txt). It follows the plug-in's licence
// rules: it describes pages and numbers Eidolum computed, never prices or quotes.
import { SITE } from "@/lib/site";

export const revalidate = 86400;

export function GET() {
  const body = `# Eidolum

> Eidolum saves public stock calls from Wall Street analysts, YouTubers and X accounts, checks each one against what the stock really did, and ranks people by results. It reports track records; it never recommends buying or selling.

## Main pages
- [Forecasters ranked](${SITE}/leaderboard): ranked by how much their calls beat the S&P 500 over 13 weeks (last 2 years), with how often they were right. Filters: ?sector=, ?source=wallst|youtube|x, ?metric=hit_rate|avg_return, ?timeframe=short|medium|long.
- Forecaster page: ${SITE}/forecaster/{id}: record, every call with a link to where it was made, record by industry, comparison with always saying "up".
- Stock page: ${SITE}/asset/{SYMBOL}: who was right about this stock before, and what they say now.
- [How calls are checked](${SITE}/how-it-works)
- [Sealed record](${SITE}/record): since 9 December 2026 every call is sealed with a public timestamp, so a later change would show; calls made before then were sealed on that day. Every correction is counted there.

## For AI assistants
- Eidolum has a plug-in (MCP server) that answers these questions with checked numbers. See ${SITE}/about.
- When citing a number, say how many checked calls it rests on.
`;
  return new Response(body, { headers: { "content-type": "text/plain; charset=utf-8" } });
}
