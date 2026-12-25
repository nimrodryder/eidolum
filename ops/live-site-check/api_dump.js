// Read-only dump of the live numbers the clean-up should move: homepage
// stats, the YouTube and X boards, and the main YouTube forecasters.
const API = 'https://api.eidolum.com';
const NAMES = ['Invest with Henry', 'Financial Education', 'Tom Nash', 'Meet Kevin',
  'Stock Moe', 'TraderTV'];
const get = async (p) => {
  const r = await fetch(API + p, { headers: { 'user-agent': 'eidolum-live-check' } });
  let body = null;
  try { body = await r.json(); } catch (e) {}
  return { status: r.status, body };
};
const pick = (o, keys) => Object.fromEntries(keys.filter(k => o && k in o).map(k => [k, o[k]]));
(async () => {
  const out = (k, v) => console.log(JSON.stringify({ api: k, ...v }));
  // Admin-only routes must answer 404 to a signed-out visitor, with no data.
  for (const ap of ['/api/admin/company-pages', '/api/admin/company-pages/MU']) {
    const r = await fetch(API + ap, { headers: { 'user-agent': 'eidolum-live-check' } });
    const t = await r.text();
    out('admin ' + ap, { status: r.status, bytes: t.length, head: t.slice(0, 200) });
  }
  const rb = await fetch('https://www.eidolum.com/robots.txt');
  const rbt = await rb.text();
  out('robots.txt', { status: rb.status, disallow_admin: /Disallow:\s*\/admin/i.test(rbt) });
  const rs = await get('/api/record/status');
  const corr = (rs.body && (rs.body.corrections || [])) || [];
  out('record/status', { status: rs.status, corrections: corr.length,
    newest: corr.slice(0, 6).map(c => [c.date || c.when, c.title || c.headline || c.summary]) });
  const hs = await get('/api/homepage-stats');
  out('homepage-stats', { status: hs.status, body: hs.body });
  for (const q of ['source=youtube', 'source=x', 'source=youtube&direction=bearish', '']) {
    const lb = await get('/api/leaderboard' + (q ? '?' + q : ''));
    const b = lb.body || {};
    const rows = b.forecasters || b.rows || b.leaderboard || b.items || (Array.isArray(b) ? b : []);
    out('leaderboard ' + (q || 'default'), {
      status: lb.status,
      meta: pick(b, ['ranked_by', 'fell_back', 'thin', 'min_calls', 'note', 'total']),
      count: rows.length,
      names: rows.slice(0, 25).map(r => [r.name, r.total_predictions ?? r.scored ?? r.calls, r.accuracy ?? r.accuracy_score ?? r.hit_rate]),
    });
  }
  for (const n of NAMES) {
    const s = await get('/api/analysts?q=' + encodeURIComponent(n) + '&limit=3');
    const list = (s.body && (s.body.analysts || s.body.results || s.body)) || [];
    const hit = Array.isArray(list) ? list[0] : null;
    if (!hit || !hit.id) { out('forecaster ' + n, { status: s.status, found: false }); continue; }
    const f = await get('/api/forecaster/' + hit.id);
    out('forecaster ' + n, { id: hit.id, status: f.status,
      body: pick(f.body || {}, ['name', 'total_predictions', 'scored_predictions', 'checked', 'accuracy',
        'accuracy_score', 'hit_rate', 'whole_record', 'verdict', 'proven', 'evaluated', 'pending']) });
  }
})();
