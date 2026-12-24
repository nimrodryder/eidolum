// Extra mock answers for the expert and stock pages (local work only).
const call = (id, ticker, company_name, direction, d, outcome, extra = {}) => ({
  id, ticker, company_name, direction, prediction_date: `${d}T00:00:00`, outcome,
  evaluation_date: outcome === 'pending' ? '2027-06-22T00:00:00' : `${Number(d.slice(0, 4)) + 1}${d.slice(4)}T00:00:00`,
  entry_price: 100.12, target_price: 140, actual_return: outcome === 'hit' ? 34.2 : outcome === 'miss' ? -12.5 : null,
  source_url: id % 2 ? `https://www.youtube.com/watch?v=abc${id}` : 'https://www.thefly.com/news/abc', url_quality: 'real_article',
  source_timestamp_seconds: id % 2 ? 754 : null, ...extra,
});
const calls = [
  call(151080, 'CIEN', 'Ciena', 'bullish', '2025-12-09', 'hit'),
  call(147986, 'LASR', 'nLIGHT', 'bullish', '2025-11-07', 'hit'),
  call(146059, 'CLS', 'Celestica', 'bullish', '2025-10-29', 'miss'),
  call(140687, 'CIEN', 'Ciena', 'neutral', '2025-09-05', 'near'),
  call(780076, 'PLXS', 'Plexus', 'bullish', '2026-06-22', 'pending'),
  call(139001, 'MU', 'Micron Technology', 'bullish', '2025-08-14', 'hit'),
  call(138002, 'WDC', 'Western Digital', 'bullish', '2025-07-30', 'hit'),
  call(137003, 'AAPL', 'Apple', 'neutral', '2025-07-02', 'miss'),
  call(136004, 'NVDA', 'NVIDIA', 'bullish', '2025-06-18', 'hit'),
];
const series = Array.from({ length: 40 }, (_, i) => ({ date: `2024-${String((i % 12) + 1).padStart(2, '0')}-01`, expert: i * 12 - 30 + (i % 5) * 9, market: i * 4 }));
const recent = [
  { id: 901, ticker: 'TSLA', company_name: 'Tesla, Inc.', direction: 'bearish', prediction_date: '2026-09-02T00:00:00', evaluation_date: '2026-12-02T00:00:00', outcome: 'hit', entry_price: 338.5, target_price: 290, actual_return: 9.8, forecaster_id: 7001, forecaster_name: 'Meet Kevin', source_verbatim_quote: "I think Tesla pulls back to the 290s before the next leg, the delivery numbers just don't support this price right now." },
  { id: 902, ticker: 'PLTR', company_name: 'Palantir Technologies Inc.', direction: 'bullish', prediction_date: '2026-09-10T00:00:00', evaluation_date: '2026-12-10T00:00:00', outcome: 'miss', entry_price: 171.2, target_price: 210, actual_return: -14.6, forecaster_id: 7002, forecaster_name: 'Financial Education', source_verbatim_quote: 'Palantir is going to 210, I am adding more here, this is the one I want to own into next year.' },
  { id: 903, ticker: 'AMD', company_name: 'Advanced Micro Devices, Inc.', direction: 'bullish', prediction_date: '2026-06-11T00:00:00', evaluation_date: '2026-12-11T00:00:00', outcome: 'hit', entry_price: 128.4, target_price: 160, actual_return: 27.3, forecaster_id: 624, forecaster_name: 'Ruben Roy' },
  { id: 904, ticker: 'NKE', company_name: 'NIKE, Inc.', direction: 'bullish', prediction_date: '2026-09-09T00:00:00', evaluation_date: '2026-12-09T00:00:00', outcome: 'near', entry_price: 74.9, target_price: 85, actual_return: 3.1, forecaster_id: 5838, forecaster_name: 'Asiya Merchant' },
  { id: 905, ticker: 'SOFI', company_name: 'SoFi Technologies, Inc.', direction: 'bullish', prediction_date: '2026-09-08T00:00:00', evaluation_date: '2026-12-08T00:00:00', outcome: 'hit', entry_price: 21.05, target_price: 26, actual_return: 22.4, forecaster_id: 7003, forecaster_name: 'stocktalkweekly', source_verbatim_quote: 'SoFi to 26 by Christmas. Member growth is the whole story and nobody is pricing it in.' },
];

// Extreme cases for scripts/layout-check.mjs (2026-12-24): the largest real
// numbers and the longest real names and words, so a layout that only fits
// small numbers fails the check. Bank of America's live counts, a five-digit
// price, a long name, a long unbroken link in a quote, an unranked lead.
const bigCalls = [
  call(990101, 'NVR', 'NVR, Inc.', 'bullish', '2025-03-10', 'hit', { entry_price: 7540.25, target_price: 8900, actual_return: 18.4 }),
  call(990102, 'BRK-A', 'Berkshire Hathaway Inc. Class A Common Stock', 'bearish', '2025-02-11', 'miss', { entry_price: 712345, target_price: 650000, actual_return: -9.1 }),
  call(990103, 'AZO', 'AutoZone, Inc.', 'bullish', '2025-01-15', 'near', { entry_price: 3412.5, target_price: 3900, actual_return: 4.2,
    source_verbatim_quote: 'Read the whole note at https://www.example-research-house.com/notes/autozone-2025-outlook-and-the-long-thesis-explained-in-full before you buy.' }),
  ...calls,
];
export const extremes = {
  'forecaster/4': {
    id: 4, name: 'Bank of America', slug: 'bank-of-america', platform: 'institutional', firm: null, channel_url: 'https://www.bankofamerica.com',
    accuracy_rate: 47.1, total_predictions: 2828, correct_predictions: 1188, avg_return: 3.2,
    first_prediction_date: '2012-03-01', total_all_predictions: 3033, last_prediction_at: '2026-12-22T00:00:00',
    prediction_counts: { evaluated: 2828, hits: 1188, nears: 289, misses: 1351, pending: 50 }, predictions: bigCalls,
    whole_record: { record: 'weak', record_reason: 'low_accuracy' },
  },
  'forecaster/4/track-record': { available: true, ranked: false, recent_calls: 3, min_calls: 10, total_picks: 971, beat_market_pct: null, series, direction_calls: 4, direction_right_pct: null, always_up_pct: null },
  'forecaster/4/sectors': { sector_strengths: [{ sector: 'Technology', accuracy: 51.2, count: 1204 }, { sector: 'Consumer Discretionary', accuracy: 44.9, count: 610 }], prediction_counts: { bullish: 10264, bearish: 7281, neutral: 12790 } },
  'forecaster/1084': {
    id: 1084, name: 'Swayampakula Ramakanth', slug: 'swayampakula-ramakanth', platform: 'institutional', firm: 'H.C. Wainwright & Co. Equity Research', channel_url: '',
    accuracy_rate: 38.4, total_predictions: 13, correct_predictions: 5, avg_return: -2,
    first_prediction_date: '2021-05-01', total_all_predictions: 22, last_prediction_at: '2026-11-02T00:00:00',
    prediction_counts: { evaluated: 13, hits: 5, nears: 0, misses: 8, pending: 9 }, predictions: bigCalls.slice(0, 4),
    whole_record: { record: 'not_proven', record_reason: 'few_checked' },
  },
  'forecaster/1084/track-record': { available: true, ranked: false, recent_calls: 0, min_calls: 10, total_picks: 0, beat_market_pct: null, series: [] },
  'forecaster/1084/sectors': { sector_strengths: [], prediction_counts: { bullish: 15, bearish: 4, neutral: 3 } },
  'asset/NVR/consensus': {
    ticker: 'NVR', company_name: 'NVR, Inc. Homebuilding and Mortgage Banking Holding Company', sector: 'Consumer Discretionary', total_all_predictions: 12044,
    bullish_count: 8800, bearish_count: 1120, neutral_count: 2124, pending_count: 250,
    top_accurate_forecasters: [
      { id: 1084, name: 'Swayampakula Ramakanth', source: 'wallst', firm: 'H.C. Wainwright & Co. Equity Research', ticker_accuracy: 40, ticker_predictions: 6, latest_call: { direction: 'bullish', outcome: 'pending', prediction_date: '2026-06-18T00:00:00' } },
      { id: 4, name: 'Bank of America', source: 'wallst', ticker_accuracy: 52.4, ticker_predictions: 1021, latest_call: { direction: 'bearish', outcome: 'hit', prediction_date: '2026-05-02T00:00:00' } },
    ],
    top_min_used: 5, up_call_baseline: { checked: 6400, right_pct: 61.2 },
    recent_predictions: bigCalls.slice(0, 3).map((c) => ({ ...c, prediction_id: c.id, forecaster: { id: 4, name: 'Bank of America' } })),
    pending_predictions: [],
  },
  'ticker/NVR/chart': { prices: Array.from({ length: 60 }, (_, i) => ({ date: `2026-${String(1 + Math.floor(i / 6)).padStart(2, '0')}-${String(1 + (i % 6) * 4).padStart(2, '0')}`, close: 7200 + i * 13 + (i % 7) * 30 })) },
};

export default {
  ...extremes,
  'activity/recently-scored': recent,
  'forecaster/624': {
    id: 624, name: 'Ruben Roy', slug: 'ruben-roy', platform: 'institutional', firm: 'Stifel', channel_url: '',
    accuracy_rate: 68.1, total_predictions: 80, correct_predictions: 50, avg_return: 65.84,
    first_prediction_date: '2017-02-22', total_all_predictions: 108, last_prediction_at: '2026-06-22T00:00:00',
    prediction_counts: { evaluated: 80, hits: 50, nears: 9, misses: 21, pending: 25 },
    // DEV MOCK: a held-back call (old video call being re-checked, 2026-12-24) and the whole-record verdict.
    predictions: [
      { id: 990, ticker: 'AMD', company_name: 'Advanced Micro Devices, Inc.', direction: 'bullish', prediction_date: '2025-11-02T00:00:00', evaluation_date: '2026-02-02T00:00:00', outcome: 'hit', entry_price: 150, target_price: 200, actual_return: 12, evaluation_deferred: true, evaluation_deferred_reason: 'rechecking: whole video' },
      ...calls,
    ],
    whole_record: { record: 'proven', record_reason: null },
  },
  'forecaster/624/track-record': { available: true, ranked: true, recent_calls: 46, beat_market_pct: 28.31, series, direction_calls: 48, direction_right_pct: 64.6, always_up_pct: 64.6 },
  'forecaster/624/sectors': { sector_strengths: [{ sector: 'Technology', accuracy: 66.9, count: 77 }, { sector: 'Communication Services', accuracy: 100, count: 3 }], prediction_counts: { bullish: 90, bearish: 10, neutral: 8 } },
  'record/labels': {
    labels: { 151080: 'locked', 147986: 'locked', 146059: 'corrected', 780076: 'locked' },
    seals: {
      151080: { sealed_at: '2026-12-09T11:06:52.1+00:00', before_check_day: false },
      147986: { sealed_at: '2026-12-09T11:06:52.1+00:00', before_check_day: false },
      146059: { sealed_at: '2026-12-09T11:06:52.0+00:00', before_check_day: false },
      780076: { sealed_at: '2026-12-09T11:06:59.2+00:00', before_check_day: true },
    },
  },
  'forecaster/by-slug/ruben-roy': { id: 624, name: 'Ruben Roy' },
  'forecaster/5838': {
    id: 5838, name: 'Asiya Merchant', slug: 'asiya-merchant', platform: 'institutional', firm: 'Citi', channel_url: '',
    accuracy_rate: 70.9, total_predictions: 74, correct_predictions: 51, avg_return: 40.1,
    first_prediction_date: '2019-03-01', total_all_predictions: 97, last_prediction_at: '2026-05-08T00:00:00',
    prediction_counts: { evaluated: 74, hits: 51, nears: 3, misses: 20, pending: 23 }, predictions: calls.slice(0, 3),
    whole_record: { record: 'not_proven', record_reason: 'videos_rechecking' },
  },
  'forecaster/5838/track-record': { available: true, ranked: true, recent_calls: 68, beat_market_pct: 29.04, series, direction_calls: 70, direction_right_pct: 71.4, always_up_pct: 62.9 },
  'forecaster/5838/sectors': { sector_strengths: [{ sector: 'Technology', accuracy: 68.4, count: 68 }], prediction_counts: { bullish: 80, bearish: 12, neutral: 5 } },
  'compare/forecasters': {
    head_to_head: [
      { ticker: 'MU', a_direction: 'bullish', a_outcome: 'hit', b_direction: 'bullish', b_outcome: 'hit', date: '2025-08-14' },
      { ticker: 'WDC', a_direction: 'bullish', a_outcome: 'miss', b_direction: 'neutral', b_outcome: 'near', date: '2025-06-02' },
    ],
  },
  'asset/MU/consensus': {
    ticker: 'MU', company_name: 'Micron Technology, Inc.', sector: 'Technology', total_all_predictions: 1044,
    bullish_count: 800, bearish_count: 120, neutral_count: 124, pending_count: 250,
    top_accurate_forecasters: [
      { id: 876, name: 'Brian Chin', source: 'wallst', firm: 'Stifel', ticker_accuracy: 78.6, ticker_predictions: 14, latest_call: { direction: 'bullish', outcome: 'pending', prediction_date: '2026-06-18T00:00:00' } },
      { id: 1361, name: 'Matt Bryson', source: 'wallst', ticker_accuracy: 71.4, ticker_predictions: 21, latest_call: { direction: 'bullish', outcome: 'pending', prediction_date: '2026-06-22T00:00:00' } },
      { id: 12569, name: 'TheStockUp_', source: 'x', ticker_accuracy: 70, ticker_predictions: 10, latest_call: { direction: 'bullish', outcome: 'hit', prediction_date: '2024-03-02T00:00:00' } },
      { id: 664, name: 'Kevin Cassidy', source: 'wallst', ticker_accuracy: 66.7, ticker_predictions: 12, latest_call: { direction: 'bearish', outcome: 'pending', prediction_date: '2026-05-02T00:00:00' } },
    ],
    top_min_used: 10, up_call_baseline: { checked: 640, right_pct: 61.2 },
    recent_predictions: [{ ...calls[0], prediction_id: 151080, forecaster: { id: 624, name: 'Ruben Roy' } }],
    pending_predictions: [{ ...calls[4], prediction_id: 780076, forecaster: { id: 876, name: 'Brian Chin' } }],
  },
  'simple/ticker/MU': { available: true, open_call_days: 180, verdict: 'up', up: 3, down: 0, calls: [{ expert: { id: 876, name: 'Brian Chin' }, direction: 'up', date: '2026-06-18' }] },
  'ticker/MU/chart': { prices: Array.from({ length: 60 }, (_, i) => ({ date: `2026-${String(1 + Math.floor(i / 6)).padStart(2, '0')}-${String(1 + (i % 6) * 4).padStart(2, '0')}`, close: 80 + i * 1.3 + (i % 7) * 3 })) },
};
