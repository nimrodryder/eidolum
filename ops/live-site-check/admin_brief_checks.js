// Read-only checks for the admin brief tool (PR 225): signed-out access must
// look like any missing page, and nothing admin may be listed for crawlers.
const { chromium } = require('playwright');
const API = 'https://api.eidolum.com';
const out = (k, v) => console.log(JSON.stringify({ admin_check: k, ...v }));
(async () => {
  const heads = { none: {}, bearer_junk: { Authorization: 'Bearer junk' }, secret_wrong: { 'X-Admin-Secret': 'wrong' } };
  for (const p of ['/api/admin/private-pages', '/api/admin/private-pages/brief', '/api/admin/private-pages/brief/versions']) {
    for (const [hn, h] of Object.entries(heads)) {
      const r = await fetch(API + p, { headers: { 'user-agent': 'eidolum-live-check', ...h } });
      const t = await r.text();
      out('api', { path: p, auth: hn, status: r.status, body: t.slice(0, 120), ok: r.status === 404 && t.trim() === '{"detail":"Not found"}' });
    }
  }
  const rb = await (await fetch('https://www.eidolum.com/robots.txt')).text();
  out('robots', { disallow_admin: /Disallow:\s*\/admin/i.test(rb) });
  const sm = await fetch('https://www.eidolum.com/sitemap.xml');
  const smt = await sm.text();
  const bad = (smt.match(/<loc>[^<]*\/(admin|tools)[^<]*<\/loc>/gi) || []);
  out('sitemap', { status: sm.status, locs: (smt.match(/<loc>/g) || []).length, admin_or_tools: bad.slice(0, 10), ok: sm.status === 200 && bad.length === 0 });
  const b = await chromium.launch();
  const pg = await (await b.newContext()).newPage();
  const reqs = [];
  pg.on('request', q => { if (/private-pages/.test(q.url())) reqs.push(q.url()); });
  const r = await pg.goto('https://www.eidolum.com/admin/tools/brief', { waitUntil: 'networkidle', timeout: 45000 });
  await pg.waitForTimeout(2500);
  const title = await pg.title();
  const text = (await pg.evaluate(() => document.body.innerText)).slice(0, 300).replace(/\s+/g, ' ');
  out('page', { status: r ? r.status() : 0, title, text, private_pages_requests: reqs, ok: title === 'Page Not Found | Eidolum' && reqs.length === 0 });
  await b.close();
})();
