// Read-only check of the corrections page: API entries + /record in 2 widths x 2 themes.
const { chromium } = require('playwright');
const fs = require('fs');
const API = 'https://api.eidolum.com/api/record/status';
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  let body = null, tries = 0;
  for (; tries < 3; tries++) {
    const r = await fetch(API, { headers: { 'cache-control': 'no-cache' } });
    body = await r.json().catch(() => null);
    const n = body && body.corrections ? body.corrections.length : 0;
    console.log(JSON.stringify({ rec_api: 'try', n: tries + 1, status: r.status, corrections: n, at: new Date().toISOString() }));
    if (n >= 13) break;
    if (tries < 2) await sleep(330000);
  }
  const corr = (body && body.corrections) || [];
  const top = {}; for (const k of Object.keys(body || {})) if (k !== 'corrections') top[k] = body[k];
  console.log(JSON.stringify({ rec_api: 'top', keys: Object.keys(body || {}), top: JSON.stringify(top).slice(0, 1500) }));
  const sorted = [...corr].sort((a, b) => String(b.date || '').localeCompare(String(a.date || '')));
  for (const c of sorted.slice(0, 3)) console.log(JSON.stringify({ rec_api: 'entry', entry: JSON.stringify(c).slice(0, 1500) }));
  fs.mkdirSync('shots', { recursive: true });
  const b = await chromium.launch();
  for (const theme of ['light', 'dark']) for (const w of [390, 1280]) {
    const ctx = await b.newContext({ viewport: { width: w, height: 900 }, colorScheme: theme });
    await ctx.addInitScript(t => { try { localStorage.setItem('eidolum_theme', t); } catch (e) {} }, theme);
    const p = await ctx.newPage();
    const errs = [];
    p.on('console', m => { if (m.type() === 'error') errs.push(m.text().slice(0, 140)); });
    const r = await p.goto('https://www.eidolum.com/record', { waitUntil: 'networkidle', timeout: 45000 });
    await p.waitForTimeout(3000);
    const t = await p.evaluate(() => document.body.innerText);
    const ov = await p.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1);
    const i = t.search(/26 Dec|Dec(ember)? 26|2026-12-26|26\/12/);
    await p.screenshot({ path: `shots/record_${theme}_${w}.png`, fullPage: true });
    for (const title of ['Checked again 6,466 calls', 'Gave 698 Wall Street calls']) {
      const j = t.indexOf(title);
      console.log(JSON.stringify({ rec_title: { theme, w, title, found: j >= 0, text: j >= 0 ? t.slice(Math.max(0, j - 40), j + 900).replace(/\s+/g, ' ') : '' } }));
    }
    console.log(JSON.stringify({ rec_page: { theme, w, status: r && r.status(), overflow: ov, has_dec26: i >= 0,
      count_dec26: (t.match(/26 Dec|Dec(ember)? 26|2026-12-26|26\/12/g) || []).length,
      around: i >= 0 ? t.slice(Math.max(0, i - 100), i + 1400).replace(/\s+/g, ' ') : t.slice(0, 1200).replace(/\s+/g, ' '),
      errors: errs.filter(e => !/401/.test(e)).slice(0, 3) } }));
    await ctx.close();
  }
  await b.close();
})();
