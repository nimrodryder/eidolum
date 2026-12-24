// Local stand-in for the API server, for working on the site without network
// access to api.eidolum.com. Numbers are a snapshot of real answers from 2026-12-14.
// Usage: node scripts/dev/mock-api.mjs 4310, then EIDOLUM_API_ORIGIN=http://localhost:4310 npm run dev
// Never used by the live site.
// and answers the API calls its pages make with a sample of today's real data.
import http from 'node:http';


const row = (o) => ({
  firm: null, nears: 0, streak: { type: 'winning', count: 2 }, platform: 'institutional', ranked_by: 'alpha', is_dormant: false,
  channel_url: '', conflict_rate: 0, neutral_count: 0, pending_count: 0, rank_movement: { change: 0, direction: 'none' },
  conflict_count: 0, primary_source: 'article', alpha_direction: 'bullish', evaluated_lists: 0, lists_published: 0,
  pair_call_total: 0, disclosure_count: 0, macro_call_total: 0, ranking_accuracy: null, sector_strengths: [],
  subscriber_count: 0, profile_image_url: null, regime_call_total: 0, sector_call_total: 0, binary_event_total: 0,
  pair_call_accuracy: null, macro_call_accuracy: null, primary_verified_by: 'massive_benzinga', regime_call_accuracy: null,
  sector_call_accuracy: null, avg_follow_through_3m: null, binary_event_accuracy: null, metric_forecast_total: 0,
  conditional_call_total: 0, has_disclosed_positions: false, metric_forecast_accuracy: null, conditional_call_accuracy: null,
  conditional_unresolved_total: 0, bearish_count: 0, ...o,
  handle: o.handle ?? o.name.replace(/[^A-Za-z]/g, ''), slug: o.slug ?? o.name.toLowerCase().replace(/[^a-z]+/g, '-'),
  scored_count: o.scored, total_predictions: o.scored, ticker_call_total: o.scored, verified_predictions: o.scored,
  evaluated_predictions: o.scored, correct_predictions: o.hits, ticker_call_accuracy: o.accuracy_rate,
  bullish_count: o.bullish_count ?? o.alpha_calls, avg_return: o.avg_return ?? o.alpha,
  // Same as the server (backend/services/alpha_rank.py shrunk_alpha_score, k = 20).
  alpha_score: o.alpha != null && o.alpha_calls ? Math.round((o.alpha * o.alpha_calls) / (o.alpha_calls + 20) * 100) / 100 : undefined,
  // Plain moves behind alpha (API 2026-12-16). DEV MOCK ONLY: the S&P 500 figure is a placeholder, not real data.
  avg_sp500_return_13w: o.alpha != null && o.alpha_calls ? 9.0 : undefined,
  avg_stock_return_13w: o.alpha != null && o.alpha_calls ? Math.round((o.alpha + 9.0) * 100) / 100 : undefined,
});
const tech = (acc, n) => [{ count: n, sector: 'Technology', accuracy: acc }];

// Leaderboard: the 20 people on today's real default board (numbers from the API today).
const LB = [
  [1142, 'Mark Miller', 52.7, 94, 46, 7, 41, 53.01, 17, '2026-01-15'], [5838, 'Asiya Merchant', 70.9, 74, 51, 3, 20, 29.04, 68, '2026-05-08'],
  [5268, 'C J Muse', 50, 53, 20, 13, 20, 35.24, 28, '2026-06-22'], [624, 'Ruben Roy', 68.1, 80, 50, 9, 21, 28.31, 46, '2026-06-22'],
  [1831, 'Timothy Arcuri', 65.4, 146, 82, 27, 37, 24.37, 72, '2026-05-08'], [605, 'Vijay Rakesh', 48.3, 266, 114, 29, 123, 22.74, 92, '2026-05-12'],
  [2414, 'Wamsi Mohan', 48.3, 116, 47, 18, 51, 28.35, 31, '2026-06-18'], [1422, 'Joseph Moore', 55, 190, 101, 7, 82, 24.3, 43, '2026-05-06'],
  [3298, "Tom O'Malley", 69.8, 101, 69, 3, 29, 21.46, 66, '2026-05-08'], [1326, 'Ryan Koontz', 47.9, 117, 53, 6, 58, 23.14, 47, '2026-05-12'],
  [5644, 'Kelsey Goodwin', 35.7, 7, 2, 1, 4, 34.54, 17, '2026-05-08'], [876, 'Brian Chin', 56.6, 61, 34, 1, 26, 25.26, 33, '2026-06-18'],
  [4375, 'Mike Genovese', 61.5, 78, 42, 12, 24, 21.93, 40, '2026-05-08'], [12569, 'TheStockUp_', 68.1, 36, 20, 9, 7, 20.53, 48, '2026-06-15'],
  [2322, 'Craig Ellis', 50.2, 258, 120, 19, 119, 21.26, 40, '2026-06-18'], [2307, 'Krish Sankar', 52.9, 70, 33, 8, 29, 24.34, 25, '2026-05-06'],
  [1361, 'Matt Bryson', 64.2, 74, 40, 15, 19, 21.67, 33, '2026-06-22'], [1485, 'Erik Woodring', 44.5, 64, 28, 1, 35, 23.62, 26, '2026-05-01'],
  [2303, 'Kyle Mikson', 57, 57, 30, 5, 22, 21.41, 32, '2026-06-18'], [1984, 'Mike Crawford', 57.1, 42, 21, 6, 15, 38.77, 10, '2026-05-12'],
].map(([id, name, acc, scored, hits, nears, misses, alpha, alpha_calls, last], i) => row({
  id, name, rank: i + 1, accuracy_rate: acc, scored, hits, nears, misses, alpha, alpha_calls,
  last_prediction_at: last + 'T00:00:00', sector_strengths: tech(acc, scored), platform: name === 'TheStockUp_' ? 'x' : 'institutional',
  // DEV MOCK: whole-record verdicts in turn, so every label renders.
  whole_record: [{ record: 'proven' }, { record: 'weak', record_reason: 'low_accuracy' }, { record: 'not_proven', record_reason: 'few_checked' }][i % 3],
}));

// Home page: copied from the live /api/homepage-data answer today (trimmed to the fields above).
const big = (id, ticker, company, fid, fname, entry, target, ret, date, acc) => ({
  id, ticker, outcome: 'hit', accuracy: acc, logo_url: null, direction: 'bullish', entry_price: entry, logo_domain: null,
  source_type: 'article', verified_by: 'massive_benzinga', company_name: company, target_price: target, actual_return: ret,
  forecaster_id: fid, forecaster_name: fname, prediction_date: date + 'T00:00:00', evaluation_deferred: false, evaluation_deferred_reason: null,
});
const HOME = {
  stats: { avg_accuracy: 48.5, months_of_data: 24, total_predictions: 577849, forecasters_tracked: 5719, verified_predictions: 473538 },
  // Live answer at 15:12 UTC (after the trust fixes of PR 109: top 5 right on more than half their calls, "experts disagree").
  most_divided: [['SMCI', 14, 7, 'Super Micro Computer, Inc.'], ['SMR', 10, 5, 'Nuscale Power Corp'], ['EIX', 8, 4, 'Edison International'], ['SMH', 8, 4, null], ['SOL', 26, 14, 'Solana']]
    .map(([ticker, total, bullish, company_name]) => ({ total, ticker, bearish: total - bullish, bullish, bull_pct: Math.round((1000 * bullish) / total) / 10, logo_url: null, logo_domain: null, company_name })),
  top_analysts: [
    row({ id: 5838, name: 'Asiya Merchant', rank: 1, alpha: 29.04, avg_return: 194.95, hits: 51, nears: 3, misses: 20, scored: 74, accuracy_rate: 70.9, alpha_calls: 68, streak: { type: 'winning', count: 3 }, pending_count: 23, last_prediction_at: '2026-05-08T00:00:00', sector_strengths: [{ count: 68, sector: 'Technology', accuracy: 68.4 }, { count: 5, sector: 'Industrials', accuracy: 100.0 }] }),
    row({ id: 624, name: 'Ruben Roy', rank: 2, alpha: 28.31, avg_return: 65.84, hits: 50, nears: 9, misses: 21, scored: 80, accuracy_rate: 68.1, alpha_calls: 46, streak: { type: 'winning', count: 4 }, pending_count: 25, last_prediction_at: '2026-06-22T00:00:00', sector_strengths: [{ count: 77, sector: 'Technology', accuracy: 66.9 }] }),
    row({ id: 1831, name: 'Timothy Arcuri', rank: 3, alpha: 24.37, avg_return: 67.32, hits: 82, nears: 27, misses: 37, scored: 146, accuracy_rate: 65.4, alpha_calls: 72, streak: { type: 'winning', count: 9 }, pending_count: 38, last_prediction_at: '2026-05-08T00:00:00', sector_strengths: [{ count: 146, sector: 'Technology', accuracy: 65.4 }] }),
    row({ id: 1422, name: 'Joseph Moore', rank: 4, alpha: 24.3, avg_return: 48.66, hits: 101, nears: 7, misses: 82, scored: 190, accuracy_rate: 55.0, alpha_calls: 43, streak: { type: 'losing', count: 3 }, pending_count: 11, last_prediction_at: '2026-05-06T00:00:00', sector_strengths: [{ count: 185, sector: 'Technology', accuracy: 54.3 }] }),
    row({ id: 3298, name: "Tom O'Malley", rank: 5, alpha: 21.46, avg_return: 99.15, hits: 69, nears: 3, misses: 29, scored: 101, accuracy_rate: 69.8, alpha_calls: 66, streak: { type: 'losing', count: 1 }, pending_count: 30, last_prediction_at: '2026-05-08T00:00:00', sector_strengths: [{ count: 98, sector: 'Technology', accuracy: 69.9 }] }),
  ],
  biggest_calls: [
    big(109113, 'OKLO', 'Oklo Inc', 6842, 'Ryan Pfingst', 6.61, 10.0, 1945.8, '2024-09-19', 57.1),
    big(878, 'OCGN', 'Ocugen Inc', 880, 'Kristen Kluska', 0.36, 1.0, 1880.4, '2020-10-09', 41.0),
    big(141206, 'SNDK', 'Sandisk Corporation', 1422, 'Joseph Moore', 84.3, 96.0, 1837.5, '2025-09-11', 55.0),
    big(189826, 'TNDM', 'Tandem Diabetes Care Inc', 29, 'Oppenheimer', 3.24, 5.5, 1809.3, '2018-02-27', 45.2),
    big(1747, 'SM', 'SM Energy Company', 711, 'Leo Mariani', 1.84, 7.0, 1808.7, '2020-11-03', 64.1),
  ],
  featured_prediction: { ...big(139474, 'CAKE', 'Cheesecake Factory (The)', 957, 'Brian Vaccaro', 62.99, 73.0, 80.0, '2025-08-15', 50), firm: null, evaluation_date: '2026-08-15T00:00:00' },
};
const ex = (id, name, slug, alpha) => ({ id, name, slug, firm: null, profile_image_url: null, alpha });
const PICKS = { available: true, open_call_days: 180, best_expert_count: 100, picks: [
  { ticker: 'MU', verdict: 'up', agree: 3, total: 3, avg_target: 1333.33, experts: [ex(876, 'Brian Chin', 'brian-chin', 25.26), ex(1361, 'Matt Bryson', 'matt-bryson', 21.67), ex(664, 'Kevin Cassidy', 'kevin-cassidy', 9.36)], company_name: 'Micron Technology, Inc.' },
  { ticker: 'JBL', verdict: 'up', agree: 2, total: 2, avg_target: 455.0, experts: [ex(624, 'Ruben Roy', 'ruben-roy', 28.31), ex(821, 'Samik Chatterjee', 'samik-chatterjee', 14.36)], company_name: 'Jabil Inc.' },
  { ticker: 'AAPL', verdict: 'up', agree: 2, total: 2, avg_target: 380.0, experts: [ex(2414, 'Wamsi Mohan', 'wamsi-mohan', 28.35), ex(8119, 'Rosenblatt', 'rosenblatt', 11.28)], company_name: 'Apple Inc.' },
  { ticker: 'AVGO', verdict: 'up', agree: 2, total: 2, avg_target: null, experts: [ex(12574, 'SchwartzFinance', 'schwartzfinance', 15.54), ex(1812, 'Cantor Fitzgerald', 'cantor-fitzgerald', 8.67)], company_name: 'Broadcom Inc.' },
  { ticker: 'HUM', verdict: 'up', agree: 2, total: 2, avg_target: 519.0, experts: [ex(4, 'Bank of America', 'bank-of-america', 15.54), ex(1812, 'Cantor Fitzgerald', 'cantor-fitzgerald', 8.67)], company_name: 'Humana Inc.' },
] };

const API = {
  'homepage-data': HOME,
  'stats/global': { total_predictions: 577849, total_forecasters: 5719, total_users: 9, average_accuracy: 48.5, active_predictions: 20602, total_scored: 473538 },
  'simple/top-picks': PICKS,
  leaderboard: LB,
};

API['activity/scored-summary'] = { last_checked_at: '2026-12-14T13:05:00', scored: { scored: 811 }, freshness: { wallst: { latest_call_date: '2026-12-11' }, youtube: { latest_call_date: '2026-12-12' }, x: { latest_call_date: '2026-12-11' } } };
API['leaderboard/available-timeframes'] = { all: true, short: true, medium: true, long: true };
API['tickers/search'] = [{ ticker: 'MU', name: 'Micron Technology' }, { ticker: 'MSFT', name: 'Microsoft' }];
API['forecasters/all'] = [{ id: 624, name: 'Ruben Roy', platform: 'institutional', scored_predictions: 80 }];
// Sealed record (live answers of 2026-12-19, groups trimmed; seals per call as the API of PR 154 sends them).
API['record/status'] = {
  available: true, batches: 149, calls_locked: 733055, from_id: 1, locked_through_id: 783783,
  first_locked_at: '2026-12-09T11:06:49.951681+00:00', last_locked_at: '2026-12-19T06:59:59.184826+00:00',
  batches_stamped: 149, first_stamped_batch: 1, verified_at: '2026-12-19T07:01:08Z', changed: 3014, deleted: 4,
  broken_batches: [], explained: 2938,
  corrections: [
    { date: '2026-12-10', title: 'Merged duplicate analyst profiles and stock symbols', calls: 2928,
      what: 'Some analysts appeared twice under slightly different names (for example "Ken Goldman" and "Kenneth Goldman"). We moved 2,824 calls to the right person, corrected 100 calls where the same stock was spelled two ways (for example BRK-B and BRK.B), and removed 4 calls that were exact copies of another call.',
      unchanged: 'The company, up or down, price target and date of each call stayed the same.' },
    { date: '2026-12-17', title: 'Corrected misread stock symbols on 10 YouTube calls', calls: 10,
      what: 'Our reader turned a few spoken company names into the wrong stock symbol, so these calls could not be checked. We changed the symbol on 10 calls to the company the speaker named.',
      unchanged: 'The person, up or down, price target, date and source of each call stayed the same.' },
  ],
  groups: [{ batch_no: 1, from_id: 1, to_id: 5300, n_calls: 5000, locked_at: '2026-12-09T11:06:49.951681+00:00' },
    { batch_no: 146, from_id: 775500, to_id: 780900, n_calls: 5000, locked_at: '2026-12-09T11:06:59.292118+00:00' },
    { batch_no: 147, from_id: 780901, to_id: 781900, n_calls: 1000, locked_at: '2026-12-13T23:39:16.698932+00:00' },
    { batch_no: 149, from_id: 782800, to_id: 783783, n_calls: 980, locked_at: '2026-12-19T06:59:59.184826+00:00' }],
};
API['record/check/781000'] = { prediction_id: 781000, status: 'locked', batch_no: 147, locked_at: '2026-12-13T23:39:16.698932+00:00',
  fingerprint: '8fa6bb63aad5ab20d2ca2e5beed7a56e7584f5a5d934b7fe451e8a5c6d424988', seal: '42089ecfb93a7bc8b7c1e1e5b86c7b2f01e7cd118455a8aedd5fa325d607993f',
  check_day: '2027-03-12T00:00:00', sealed_before_check_day: true,
  call: { ticker: 'NVDA', direction: 'bullish', target_price: 160, prediction_date: '2026-12-12T00:00:00', window_days: 90, outcome: 'pending', forecaster_id: 624, forecaster_name: 'Ruben Roy' } };
API['record/check/151080'] = { prediction_id: 151080, status: 'locked', batch_no: 31, locked_at: '2026-12-09T11:06:52.1+00:00',
  fingerprint: '389883e20e024ad418d256ac1d968af37398a14ad941aef3c87486e7f2ef4e72', seal: '2a42eb610bde98683c7ef986ae6b377d80651ef971792e6c2ff9e6c19eac1426' };
API['record/check/146059'] = { prediction_id: 146059, status: 'changed', batch_no: 30, locked_at: '2026-12-09T11:06:52.0+00:00',
  fingerprint: '11'.repeat(32), seal: '22'.repeat(32), check_day: '2026-10-29T00:00:00', sealed_before_check_day: false,
  call: { ticker: 'CLS', direction: 'bullish', target_price: 140, prediction_date: '2025-10-29T00:00:00', window_days: 365, outcome: 'miss', forecaster_id: 624, forecaster_name: 'Ruben Roy' } };
API['record/check/781573'] = { prediction_id: 781573, status: 'locked', batch_no: 147, locked_at: '2026-12-13T23:39:16.698932+00:00',
  fingerprint: 'ab'.repeat(32), seal: 'cd'.repeat(32), check_day: '2027-03-10T00:00:00', sealed_before_check_day: true,
  call: { ticker: 'BTC', direction: 'bullish', target_price: null, prediction_date: '2026-12-10T00:00:00', window_days: 90, outcome: 'pending',
    forecaster_id: 9944, forecaster_name: 'Meet Kevin', source_url: 'https://www.youtube.com/watch?v=orstkXlS7dg', source_timestamp_seconds: 754, video_timestamp_sec: null } };
API['predictions/781573/evidence'] = { prediction_id: 781573, ticker: 'BTC',
  source_verbatim_quote: "I think Bitcoin is going higher from here, I'm buying more of it this week.",
  source_timestamp_seconds: 754, video_id: 'orstkXlS7dg', video_url: 'https://www.youtube.com/watch?v=orstkXlS7dg&t=754s',
  video_title: 'Sample video title', channel_name: 'Meet Kevin', video_publish_date: '2026-12-04T21:09:32', video_available: true };
API['record/check/790000'] = { prediction_id: 790000, status: 'not_yet' };
API['record/check/5'] = { prediction_id: 5, status: 'not_yet' };
API['record/check/999999999'] = { prediction_id: 999999999, status: 'unknown' };
API['platforms/youtube'] = { id: 'youtube', forecaster_count: 140, total_predictions: 14363 };
API['platforms/twitter'] = { id: 'twitter', forecaster_count: 94, total_predictions: 4572 };
const extra = {};
export function add(key, value) { extra[key] = value; }
try { Object.assign(extra, (await import(process.env.MOCK_EXTRA ?? './mock-extra.mjs')).default); } catch {}

const PORT = Number(process.argv[2] || 4310);
http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x');
  const key = u.pathname.replace(/^\/api\//, '');
  const body = extra[key] ?? API[key];
  if (key === 'leaderboard' && u.searchParams.get('tab') === 'week') {
    res.writeHead(200, { 'content-type': 'application/json' });
    return res.end(JSON.stringify({ scored_this_week: LB.slice(0, 3).map((r, i) => ({ ...r, rank: i + 1, alltime_accuracy: r.accuracy_rate })), new_calls_this_week: LB.slice(3, 6).map((r) => ({ ...r, new_predictions: 4 })) }));
  }
  // ?ticker=MU on a forecaster: that stock's calls and counts, as the API does.
  const tk = u.searchParams.get('ticker');
  if (body && /^forecaster\/\d+$/.test(key) && tk) {
    const calls = (body.predictions ?? []).filter((c) => c.ticker === tk.toUpperCase());
    const n = (o) => calls.filter((c) => o.includes(c.outcome)).length;
    const hits = n(['hit', 'correct']), nears = n(['near']), misses = n(['miss', 'incorrect']), checked = hits + nears + misses;
    res.writeHead(200, { 'content-type': 'application/json' });
    return res.end(JSON.stringify({ ...body, predictions: calls, ticker_counts: { ticker: tk.toUpperCase(), all: calls.length, evaluated: checked, hits, nears, misses, pending: n(['pending']), accuracy_rate: checked ? Math.round(((hits + nears / 2) / checked) * 1000) / 10 : null } }));
  }
  if (body === undefined) { res.writeHead(404, { 'content-type': 'application/json' }); return res.end('{"detail":"Not found"}'); }
  res.writeHead(200, { 'content-type': 'application/json' });
  res.end(JSON.stringify(body));
}).listen(PORT, () => console.log('mock api on', PORT));