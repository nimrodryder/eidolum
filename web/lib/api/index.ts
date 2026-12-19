// Everything the site reads from the API server, in one list.
// A page asks for data only through these functions.
import { FRESH, apiGet } from "./client";
import type { CallEvidence, FeaturedCall, AssetConsensus, ConsensusRow, PriceChart, TopExpertsOnStock, BoardRow, Forecaster, ForecasterSectors, PlatformSummary, RecordCheck, RecordLabels, RecordStatus, SealTag, TrackRecord, ExpertHit, Freshness, GlobalStats, HomepageData, StockHit, Timeframes, TopPicks, WeekBoard } from "./types";

export * from "./types";

export const getHomepageData = () => apiGet<HomepageData>("/homepage-data");
export const getGlobalStats = () => apiGet<GlobalStats>("/stats/global");
/** Calls checked in the last 30 days, newest first (the server picks and orders them). */
export const getRecentlyScored = () => apiGet<FeaturedCall[]>("/activity/recently-scored", { revalidate: FRESH.page });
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

// ---- Expert page ----

export const CALLS_PER_PAGE = 25;

/** Which calls a forecaster page lists. The API's own filter names: hit, near, miss, pending. */
export const CALL_FILTERS = { right: "hit", close: "near", wrong: "miss", waiting: "pending" } as const;
export type CallFilter = keyof typeof CALL_FILTERS;

export const getForecaster = (id: number, page = 1, show?: CallFilter) =>
  apiGet<Forecaster>(`/forecaster/${id}`, {
    query: show ? { page, limit: CALLS_PER_PAGE, filter: CALL_FILTERS[show] } : { page, limit: CALLS_PER_PAGE },
    revalidate: FRESH.page,
  });

/** One person's calls on one stock (?ticker=), up to 100, with that stock's counts. */
export const getForecasterOnStock = (id: number, ticker: string) =>
  apiGet<Forecaster>(`/forecaster/${id}`, { query: { ticker, limit: 100 }, revalidate: FRESH.page });

/** One person's newest calls in one industry (?sector=), up to 100. */
export const getForecasterInIndustry = (id: number, sector: string) =>
  apiGet<Forecaster>(`/forecaster/${id}`, { query: { sector, limit: 100 }, revalidate: FRESH.page });

export const getForecasterBySlug = (slug: string) =>
  apiGet<Forecaster>(`/forecaster/by-slug/${encodeURIComponent(slug)}`, { query: { limit: 1 }, revalidate: FRESH.page });

export const getTrackRecord = (id: number) => apiGet<TrackRecord>(`/forecaster/${id}/track-record`, { revalidate: FRESH.page });

export const getForecasterSectors = (id: number) =>
  apiGet<ForecasterSectors>(`/forecaster/${id}/sectors`, { revalidate: FRESH.page });

/** The sealed-record tag for each call: "locked" / "corrected", with the seal date where the API sends it. */
export async function getRecordLabels(ids: number[]): Promise<Record<string, SealTag>> {
  if (ids.length === 0) return {};
  const res = await apiGet<RecordLabels>("/record/labels", { query: { ids: ids.slice(0, 200).join(",") }, revalidate: FRESH.page });
  const out: Record<string, SealTag> = {};
  for (const [id, label] of Object.entries(res?.labels ?? {})) {
    const s = res?.seals?.[id];
    out[id] = { label, sealedAt: s?.sealed_at ?? null, beforeCheckDay: s?.before_check_day ?? null };
  }
  return out;
}

/** The sealed record as a whole: counts, dates, corrections (the /record page). */
export const getRecordStatus = () => apiGet<RecordStatus>("/record/status", { revalidate: FRESH.minutes });

/** One call's live seal check (the /record/check/[id] page). */
export const getRecordCheck = (id: number) => apiGet<RecordCheck>(`/record/check/${id}`, { revalidate: FRESH.minutes });

/** A YouTube call's quote, video and second. Other sources answer 400, read as "none". */
export const getCallEvidence = (id: number) =>
  apiGet<CallEvidence>(`/predictions/${id}/evidence`, { revalidate: FRESH.slow, timeoutMs: 6_000 }).catch(() => null);

/** How many people one source has on the record (youtube, twitter). */
export const getSourceSummary = (id: "youtube" | "twitter") =>
  apiGet<PlatformSummary>(`/platforms/${id}`, { revalidate: FRESH.slow });

// ---- Compare two forecasters ----

export type HeadToHead = {
  ticker: string;
  a_direction?: string | null;
  a_outcome?: string | null;
  b_direction?: string | null;
  b_outcome?: string | null;
  /** The day both made the call (newer API only). */
  date?: string | null;
};

/** Calls both made on the same stock on the same day (the server picks them; at most 20). */
export async function getHeadToHead(a: number, b: number): Promise<HeadToHead[]> {
  const res = await apiGet<{ head_to_head?: HeadToHead[]; error?: string }>("/compare/forecasters", {
    query: { a, b },
    revalidate: FRESH.page,
  });
  return res?.head_to_head ?? [];
}

// ---- Stock page ----

export const cleanTicker = (t: string) => t.toUpperCase().replace(/[^A-Z0-9.^-]/g, "").slice(0, 12);

export const getAssetConsensus = (ticker: string) =>
  apiGet<AssetConsensus>(`/asset/${encodeURIComponent(ticker)}/consensus`, { revalidate: FRESH.page });

/** What the top-ranked experts say about this stock now (same rule as the home page block). */
export const getTopExpertsOnStock = (ticker: string) =>
  apiGet<TopExpertsOnStock>(`/simple/ticker/${encodeURIComponent(ticker)}`, { revalidate: FRESH.page });

/** Every stock with 5+ calls (the 200 most called), with how its calls split. sort: bullish | bearish | divided. */
export const getConsensusList = (q: { sector?: string; sort?: string }) =>
  apiGet<ConsensusRow[]>("/consensus", { query: q, revalidate: FRESH.minutes });

export const getPriceChart = (ticker: string, period = "1y") =>
  apiGet<PriceChart>(`/ticker/${encodeURIComponent(ticker)}/chart`, { query: { period }, revalidate: FRESH.slow });
