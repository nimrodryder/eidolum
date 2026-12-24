// Shapes of the API answers the site reads. Only the fields the site uses are
// listed; the server sends more. When the server changes a field, fix it here
// and `npm run check:api` (scripts/check-api.mjs) shows what broke.

/** One row of /api/leaderboard and of homepage-data.top_analysts. */
/** The verdict on a forecaster's whole record (backend/services/whole_record.py). */
export type WholeRecord = { record?: "proven" | "weak" | "not_proven" | string | null; record_reason?: string | null };

export type BoardRow = {
  whole_record?: WholeRecord | null;
  /** "bearish" on a calls-to-fall board: alpha_calls then counts calls to fall. */
  alpha_direction?: string | null;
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
  /** The number an alpha-ranked list is sorted by: alpha weighted by how many calls it rests on (server, k = 20). */
  alpha_score?: number | null;
  /** Plain 13-week averages behind alpha, same calls: how much their stocks moved, and the S&P 500 over the same days. */
  avg_stock_return_13w?: number | null;
  avg_sp500_return_13w?: number | null;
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
  best_expert_count?: number;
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
  /** Sent since the week list counts a close call as half (2026-12-15). */
  hits?: number;
  nears?: number;
  misses?: number;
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
  source_verbatim_quote?: string | null;
  evaluation_deferred?: boolean;
  evaluation_deferred_reason?: string | null;
};

/** One call, as /api/forecaster/{id} lists them. */
export type Call = {
  id: number;
  ticker: string;
  company_name?: string | null;
  direction: string;
  outcome?: string | null; // hit | near | miss | correct | incorrect | pending
  prediction_date: string;
  evaluation_date?: string | null;
  entry_price?: number | null;
  target_price?: number | null;
  actual_return?: number | null;
  window_days?: number | null;
  time_horizon?: string | null;
  source_url?: string | null;
  url_quality?: string | null;
  source_timestamp_seconds?: number | null;
  video_timestamp_sec?: number | null;
  exact_quote?: string | null;
  context?: string | null;
  /** The person's own words, word for word (YouTube and X calls; analysts have none). */
  source_verbatim_quote?: string | null;
  sector?: string | null;
  evaluation_deferred?: boolean;
  /** Why it is held out of every score: "rechecking...", "no_date", "fair_value" (lib/held.ts). */
  evaluation_deferred_reason?: string | null;
  prediction_category?: string | null;
};

export type Forecaster = {
  id: number;
  whole_record?: WholeRecord | null;
  name: string;
  handle?: string | null;
  slug?: string | null;
  platform?: string | null;
  primary_source?: string | null;
  channel_url?: string | null;
  profile_image_url?: string | null;
  bio?: string | null;
  firm?: string | null;
  firm_url?: string | null;
  accuracy_rate?: number | null;
  total_predictions?: number;
  correct_predictions?: number;
  avg_return?: number | null;
  first_prediction_date?: string | null;
  total_all_predictions?: number;
  /** Share right (close counts half) after each checked call, oldest check first; thinned to about 50 points. */
  accuracy_over_time?: { prediction_number: number; cumulative_accuracy: number; correct: number; total: number }[];
  prediction_counts?: {
    evaluated?: number;
    hits?: number;
    nears?: number;
    misses?: number;
    correct?: number;
    incorrect?: number;
    pending?: number;
  };
  predictions?: Call[];
  /** Only with ?ticker=: this person's calls on that one stock (newer API). */
  ticker_counts?: {
    ticker: string;
    all: number;
    evaluated: number;
    hits: number;
    nears: number;
    misses: number;
    pending: number;
    accuracy_rate: number | null;
  } | null;
  is_dormant?: boolean;
  last_prediction_at?: string | null;
};

export type TrackRecord = {
  available?: boolean;
  ranked?: boolean;
  min_calls?: number;
  recent_calls?: number;
  beat_market_pct?: number | null;
  /** Plain averages behind beat_market_pct (same recent up calls). */
  stock_return_pct?: number | null;
  sp500_return_pct?: number | null;
  total_picks?: number;
  profit_expert?: number;
  profit_market?: number;
  series?: { date: string; expert: number; market: number }[];
  direction_calls?: number;
  direction_right_pct?: number | null;
  always_up_pct?: number | null;
};

export type ForecasterSectors = {
  sector_strengths?: { sector: string; accuracy: number; count: number; scored?: number }[];
  prediction_counts?: { all?: number; bullish?: number; bearish?: number; neutral?: number; total?: number };
};

export type RecordLabels = {
  labels?: Record<string, "locked" | "corrected">;
  /** Newer API (PR 154): when each call's group was sealed, and whether that was before its check day. */
  seals?: Record<string, { sealed_at?: string | null; before_check_day?: boolean | null }>;
  verified_at?: string | null;
};

/** The tag next to one call: sealed (or corrected after sealing), and when. */
export type SealTag = {
  label: "locked" | "corrected";
  sealedAt?: string | null;
  beforeCheckDay?: boolean | null;
};

export type RecordCorrection = { date: string; title: string; what: string; unchanged?: string | null; calls?: number };

/** /record/status: how much of the record is sealed, since when, and what changed after. */
export type RecordStatus = {
  available?: boolean;
  batches?: number;
  calls_locked?: number;
  from_id?: number;
  locked_through_id?: number;
  first_locked_at?: string | null;
  last_locked_at?: string | null;
  batches_stamped?: number;
  first_stamped_batch?: number | null;
  verified_at?: string | null;
  changed?: number;
  deleted?: number;
  broken_batches?: number[];
  corrections?: RecordCorrection[];
  explained?: number;
  groups?: { batch_no: number; from_id: number; to_id: number; n_calls: number; locked_at?: string | null }[];
};

/** /record/check/{id}: was this call changed after it was sealed? */
export type RecordCheck = {
  prediction_id: number;
  status: "locked" | "changed" | "deleted" | "not_yet" | "unknown" | "unavailable";
  batch_no?: number;
  locked_at?: string | null;
  fingerprint?: string;
  seal?: string;
  /** Newer API (PR 154). */
  check_day?: string | null;
  sealed_before_check_day?: boolean | null;
  call?: {
    ticker?: string | null;
    direction?: string | null;
    target_price?: number | null;
    prediction_date?: string | null;
    window_days?: number | null;
    outcome?: string | null;
    forecaster_id?: number | null;
    forecaster_name?: string | null;
    /** Where it was said (PR 154, second round). */
    source_url?: string | null;
    source_timestamp_seconds?: number | null;
    video_timestamp_sec?: number | null;
  };
};

/** A YouTube call's own words: the quote, the video and the second (/predictions/{id}/evidence). */
export type CallEvidence = {
  prediction_id: number;
  ticker?: string | null;
  source_verbatim_quote?: string | null;
  source_timestamp_seconds?: number | null;
  video_id?: string | null;
  video_url?: string | null;
  video_title?: string | null;
  channel_name?: string | null;
  video_publish_date?: string | null;
  video_available?: boolean | null;
};

/** /platforms/{id}: one source's list. Only the count of people on it is read. */
export type PlatformSummary = { id: string; forecaster_count?: number; total_predictions?: number };

export type LatestCall = { direction: string; outcome?: string | null; prediction_date: string };

export type StockExpert = {
  id: number;
  name: string;
  firm?: string | null;
  source?: string | null; // wallst | youtube | x
  ticker_accuracy?: number | null;
  ticker_predictions?: number;
  ticker_right?: number;
  ticker_close?: number;
  latest_call?: LatestCall | null;
};

/** A call on the stock page (recent_predictions / pending_predictions). */
export type StockCall = Call & {
  prediction_id?: number;
  forecaster?: { id: number; name: string; handle?: string | null; accuracy_rate?: number | null; platform?: string | null } | null;
  forecaster_id?: number;
  forecaster_name?: string | null;
};

export type AssetConsensus = {
  ticker: string;
  company_name?: string | null;
  description?: string | null;
  sector?: string | null;
  total_predictions?: number;
  total_all_predictions?: number;
  bullish_count?: number;
  bearish_count?: number;
  neutral_count?: number;
  pending_count?: number;
  bullish_pct?: number;
  bearish_pct?: number;
  recent_predictions?: StockCall[];
  pending_predictions?: StockCall[];
  top_accurate_forecasters?: StockExpert[];
  top_min_used?: number | null;
  few_calls_forecasters?: StockExpert[];
  up_call_baseline?: { checked: number; right_pct: number } | null;
};

export type TopExpertsOnStock = {
  available?: boolean;
  open_call_days?: number;
  verdict?: "up" | "down" | "split" | null;
  up?: number;
  down?: number;
  calls?: { expert: ExpertBrief; direction: "up" | "down"; date?: string | null }[];
};

export type PriceChart = {
  prices?: { date: string; close: number }[];
};

export type Price = { current_price?: number | null; price_change_percent?: number | null; price?: number | null; updated_at?: string | null };

/** One row of /consensus: a stock and how its calls split (counts from the server). */
export type ConsensusRow = {
  ticker: string;
  company_name?: string | null;
  sector?: string | null;
  total_predictions: number;
  bullish_count: number;
  bearish_count: number;
  neutral_count: number;
  /** Share of ALL its calls that said up (holds count in the total). */
  bullish_percentage: number;
};
