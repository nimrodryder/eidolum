// Scratch: (1) open stock pages of a local build, expand every "How did we
// check this?" panel and save its text with the call it belongs to;
// (2) read live API data (read-only GETs) to see the sign of actual_return on
// scored "down" calls and what the live bet-against endpoint does with them.
import { chromium } from 'playwright';
import fs from 'node:fs';
import path from 'node:path';

const BASE = process.env.BASE || 'http://localhost:5173';
const LABEL = process.env.LABEL || 'after';
const OUT = path.join(process.env.OUT || 'results', LABEL);
fs.mkdirSync(OUT, { recursive: true });

async function wire(context) {
  await context.route(`${BASE}/api/edge/**`, async route => {
    const u = new URL(route.request().url());
    try { await route.fulfill({ response: await route.fetch({ url: 'https://www.eidolum.com' + u.pathname + u.search }) }); }
    catch { await route.fulfill({ status: 502, body: '{}' }); }
  });
  await context.route('https://api.eidolum.com/**', async route => {
    const req = route.request();
    const cors = { 'access-control-allow-origin': BASE, 'access-control-allow-credentials': 'true',
      'access-control-allow-headers': '*', 'access-control-allow-methods': 'GET,POST,OPTIONS' };
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors });
    if (req.method() !== 'GET') return route.fulfill({ status: 403, headers: cors, body: '{}' });
    try { const r = await route.fetch({ headers: { ...req.headers(), origin: 'https://www.eidolum.com' } });
      await route.fulfill({ response: r, headers: { ...r.headers(), ...cors } }); }
    catch { await route.fulfill({ status: 502, headers: cors, body: '{}' }); }
  });
  await context.addInitScript(() => { try { localStorage.setItem('eidolum_onboarding_complete', 'true'); } catch {} });
}

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await wire(context);
const page = await context.newPage();
const panels = [];
for (const t of (process.env.TICKERS || 'NVDA,TSLA,INTC,AAPL').split(',')) {
  await page.goto(`${BASE}/asset/${t}`, { waitUntil: 'domcontentloaded' });
  await page.waitForLoadState('networkidle', { timeout: 30000 }).catch(() => {});
  await page.waitForTimeout(1500);
  // Scored rows open on click; the panel button sits inside an open row.
  const cards = page.locator('div.card.cursor-pointer');
  const nc = Math.min(await cards.count(), 40);
  for (let k = 0; k < nc; k++) { await cards.nth(k).click({ position: { x: 8, y: 8 } }).catch(() => {}); }
  await page.waitForTimeout(500);
  const btns = page.getByRole('button', { name: /How did we check this\?|How was this scored\?/ });
  const n = await btns.count();
  for (let i = 0; i < Math.min(n, 25); i++) {
    const b = btns.nth(i);
    await b.scrollIntoViewIfNeeded().catch(() => {});
    await b.click().catch(() => {});
    await page.waitForTimeout(150);
    const card = await b.evaluate(el => {
      let c = el; for (let k = 0; k < 6 && c.parentElement; k++) c = c.parentElement;
      return c.innerText;
    }).catch(() => '');
    panels.push({ ticker: t, i, text: card.replace(/\s+\n/g, '\n').slice(0, 1500) });
  }
}
fs.writeFileSync(`${OUT}/panels.json`, JSON.stringify(panels, null, 1));
await page.screenshot({ path: `${OUT}/last_panel.png` });
await browser.close();

if (LABEL === 'before') {
  // Live API, read-only.
  const get = async u => { try { const r = await fetch(u, { headers: { origin: 'https://www.eidolum.com' } }); return r.ok ? r.json() : { status: r.status }; } catch (e) { return { error: String(e) }; } };
  const lb = await get('https://api.eidolum.com/api/leaderboard');
  const rows = Array.isArray(lb) ? lb : (lb.forecasters || lb.leaderboard || lb.items || []);
  const api = { leaderboard_ids: rows.slice(0, 15).map(r => r.id ?? r.forecaster_id) };
  api.forecasters = [];
  for (const id of api.leaderboard_ids.slice(0, 8)) {
    const f = await get(`https://api.eidolum.com/api/forecaster/${id}?limit=100&filter=scored`);
    const preds = (f.predictions || []).filter(p => p.direction === 'bearish' && p.actual_return != null)
      .map(p => ({ ticker: p.ticker, outcome: p.outcome, actual_return: p.actual_return, entry: p.entry_price, target: p.target_price }));
    const inv = await get(`https://api.eidolum.com/api/inverse-portfolio/${id}`);
    const invBear = (inv.portfolio_over_time || []).filter(r => r.direction === 'bearish').slice(0, 10);
    api.forecasters.push({ id, name: f.name, bearish_scored: preds.slice(0, 15),
      inverse: { following_return_pct: inv.following_return_pct, inverse_return_pct: inv.inverse_return_pct,
        original_accuracy: inv.original_accuracy, inverse_accuracy: inv.inverse_accuracy,
        best: inv.best_inverse_trade || inv.best_inverse, worst: inv.worst_inverse_trade || inv.worst_inverse, bearish_rows: invBear } });
  }
  fs.writeFileSync(`${OUT}/live_api.json`, JSON.stringify(api, null, 1));
}
console.log('panels', panels.length);
