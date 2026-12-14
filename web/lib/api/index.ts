// Everything the site reads from the API server, in one list.
// A page asks for data only through these functions.
import { FRESH, apiGet } from "./client";
import type { BoardRow, ExpertHit, Freshness, GlobalStats, HomepageData, StockHit, Timeframes, TopPicks, WeekBoard } from "./types";

export * from "./types";

export const getHomepageData = () => apiGet<HomepageData>("/homepage-data");
export const getGlobalStats = () => apiGet<GlobalStats>("/stats/global");
export const getTopPicks = () => apiGet<TopPicks>("/simple/top-picks");
export const getFreshness = () =>
  apiGet<Freshness>("/activity/scored-summary", { query: { days: 7 }, revalidate: FRESH.minutes });
export const getTimeframes = () => apiGet<Timeframes>("/leaderboard/available-timeframes", { revalidate: FRESH.slow });

export type BoardQuery = {
  sector?: string;
  direction?: string;
  sort?: "accuracy" | "avg_return" | "recent";
  timeframe?: string;
  source?: string;
  min_predictions?: number;
  tab?: "week";
};

/** The experts list. Returns rows, or a server message when a filtered view is empty. */
export async function getBoard(q: BoardQuery): Promise<{ rows: BoardRow[]; message?: string; week?: WeekBoard }> {
  const res = await apiGet<BoardRow[] | WeekBoard | { message: string; forecasters: unknown }>("/leaderboard", {
    query: q,
  });
  if (!res) return { rows: [] };
  if (Array.isArray(res)) return { rows: res };
  if ("scored_this_week" in res) return { rows: [], week: res };
  return { rows: [], message: "message" in res ? res.message : undefined };
}

const cleanQuery = (q: string) => q.trim().slice(0, 60);

export async function searchStocks(q: string) {
  const query = cleanQuery(q);
  if (!query) return [];
  return ((await apiGet<StockHit[]>("/tickers/search", { query: { q: query }, revalidate: FRESH.slow })) ?? []).slice(0, 8);
}

export async function searchExperts(q: string) {
  const query = cleanQuery(q);
  if (query.length < 2) return [];
  const rows = (await apiGet<ExpertHit[]>("/forecasters/all", { query: { q: query, limit: 20 }, revalidate: FRESH.slow })) ?? [];
  // People with checked calls first.
  return rows.sort((a, b) => (b.scored_predictions ?? 0) - (a.scored_predictions ?? 0)).slice(0, 8);
}
