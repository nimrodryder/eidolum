import type { NextRequest } from "next/server";
import { searchExperts, searchStocks } from "@/lib/api";

// Suggestions for the search box. The browser asks this site, and this site asks
// the API server, so the box works on any address (no cross-site rules) and
// answers are cached.
export async function GET(req: NextRequest) {
  const q = (req.nextUrl.searchParams.get("q") ?? "").slice(0, 60);
  const [stocks, experts] = await Promise.all([searchStocks(q).catch(() => []), searchExperts(q).catch(() => [])]);
  return Response.json(
    {
      stocks: stocks.map((s) => ({ ticker: s.ticker, name: s.name ?? s.ticker })),
      experts: experts.map((e) => ({ id: e.id, name: e.name, platform: e.platform ?? null, checked: e.scored_predictions ?? null, accuracy: e.accuracy ?? null })),
    },
    { headers: { "cache-control": "public, s-maxage=3600, stale-while-revalidate=86400" } },
  );
}
