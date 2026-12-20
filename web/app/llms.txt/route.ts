// A short guide for AI assistants (llms.txt). It follows the plug-in's licence
// rules: it describes pages and numbers Eidolum computed, never prices or quotes.
import { MCP_URL, SITE } from "@/lib/site";
import { isOn } from "@/lib/switches";

export const revalidate = 86400;

// Shown with the /agents page (switch agentsPage).
const agentLines = `- MCP server address: ${MCP_URL} (read-only, no account).
- [Eidolum for AI agents](${SITE}/agents): every plug-in answer carries as_of (when it was built) and data_through (per source, the date of the newest call); every call it lists carries seal, one phrase such as "sealed 2026-12-13, before its check day", "corrected after sealing on 2026-12-09" or "not sealed yet".
- A seal shows the stored call has not changed since the seal. It does not show that the call was right, or that its date was right.
- Check one call: ${SITE}/record/check/{id}.
`;

export function GET() {
  const body = `# Eidolum

> Eidolum saves public stock calls from Wall Street analysts, YouTubers and X accounts, checks each one against what the stock really did, and ranks people by results. It reports track records; it never recommends buying or selling.

## Main pages
- [Forecasters ranked](${SITE}/leaderboard): ranked by how much their calls beat the S&P 500 over 13 weeks (last 2 years), with how often they were right. Filters: ?sector=, ?source=wallst|youtube|x, ?metric=hit_rate|avg_return, ?timeframe=short|medium|long.
- Forecaster page: ${SITE}/forecaster/{id}: record, every call with a link to where it was made, record by industry, comparison with always saying "up".
- Stock page: ${SITE}/asset/{SYMBOL}: who was right about this stock before, and what they say now.
- [How calls are checked](${SITE}/how-it-works)
- [Sealed record](${SITE}/record): since 9 December 2026 every call is sealed with a public timestamp, so a later change would show; a call made before then was sealed on that day or later, not when it was made. Every correction is counted there.

## For AI assistants
- Eidolum has a plug-in (MCP server) that answers these questions with checked numbers. See ${SITE}/about.
- When citing a number, say how many checked calls it rests on.
${isOn("agentsPage") ? agentLines : ""}`;
  return new Response(body, { headers: { "content-type": "text/plain; charset=utf-8" } });
}
