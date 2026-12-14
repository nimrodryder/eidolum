// Shapes of the API answers the site reads. Only the fields the site uses are
// listed; the server sends more. When the server changes a field, fix it here
// and `npm run check:api` (scripts/check-api.mjs) shows what broke.

/** One row of /api/leaderboard and of homepage-data.top_analysts. */
export type BoardRow = {
  id: number;
  name: string;
  slug?: string | null;
  firm?: string | null;
  rank?: number;
  platform?: string | null; // institutional | youtube | x | ...
  primary_source?: string | null;
  channel_url?: string | null;
  profile_image_url?: string | null;
  alpha?: number | null; // avg 13-week return above the S&P 500 on their calls, points
  alpha_calls?: number | null;
  ranked_by?: "alpha" | "accuracy" | string | null;
  accuracy_rate?: number | null;
  avg_return?: number | null;
  hits?: number;
  nears?: number;
  misses?: number;
  scored_count?: number;
  correct_predictions?: number;
  total_predictions?: number;
  pending_count?: number;
  bullish_count?: number;
  bearish_count?: number;
  neutral_count?: number;
  last_prediction_at?: string | null;
  sector_strengths?: { sector: string; accuracy: number; count: number }[];
  min_calls_note?: string | null;
  is_dormant?: boolean;
};

export type HomepageData = {
  featured_prediction?: FeaturedCall | null;
  stats?: { total_predictions?: number; forecasters_tracked?: number; verified_predictions?: number };
  top_analysts?: BoardRow[];
  most_divided?: {
    ticker: string;
    company_name?: string | null;
    total: number;
    bullish: number;
    bearish: number;
    bull_pct?: number;
  }[];
};

export type GlobalStats = {
  total_predictions?: number;
  total_forecasters?: number;
  total_scored?: number;
  active_predictions?: number;
};

export type ExpertBrief = { id: number; name?: string | null; slug?: string | null; firm?: string | null };

export type TopPicks = {
  available?: boolean;
  open_call_days?: number;
  picks?: {
    ticker: string;
    company_name?: string | null;
    verdict: "up" | "down";
    agree: number;
    total: number;
    experts?: ExpertBrief[];
  }[];
};

export type Freshness = {
  last_checked_at?: string | null;
  scored?: { scored?: number };
  freshness?: Record<string, { latest_call_date?: string | null }>;
};

export type WeekRow = {
  id: number;
  name: string;
  source?: string | null;
  handle?: string | null;
  platform?: string | null;
  accuracy_rate?: number;
  correct_predictions?: number;
  total_predictions?: number;
  alltime_accuracy?: number | null;
  new_predictions?: number;
  rank?: number;
};
export type WeekBoard = { scored_this_week?: WeekRow[]; new_calls_this_week?: WeekRow[]; message?: string };

export type Timeframes = Partial<Record<"all" | "short" | "medium" | "long", boolean>>;

export type StockHit = { ticker: string; name?: string | null };
export type ExpertHit = { id: number; name: string; platform?: string | null; scored_predictions?: number; accuracy?: number | null };

export type FeaturedCall = {
  id: number;
  ticker: string;
  company_name?: string | null;
  direction: string;
  outcome?: string | null;
  entry_price?: number | null;
  target_price?: number | null;
  actual_return?: number | null;
  forecaster_id: number;
  forecaster_name: string;
  prediction_date: string;
  evaluation_date?: string | null;
};
