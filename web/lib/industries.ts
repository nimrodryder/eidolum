// The industries the API groups calls by (the same 12 as the old site's lists).
export const INDUSTRIES = [
  "Technology", "Healthcare", "Financial Services", "Consumer Cyclical", "Consumer Defensive", "Energy",
  "Industrials", "Communication Services", "Real Estate", "Utilities", "Basic Materials", "Crypto",
];

/** The forecasters list for one industry. */
export const industryHref = (sector: string) => `/leaderboard?sector=${encodeURIComponent(sector)}`;

/** One forecaster's calls in one industry. */
export const industryCallsHref = (id: number, sector: string) => `/forecaster/${id}/industry/${encodeURIComponent(sector)}`;
