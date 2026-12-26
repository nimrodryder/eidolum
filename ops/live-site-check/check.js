// One-off live page check of www.eidolum.com (read-only): status, console
// errors, empty or broken states, screenshots in both themes and two widths.
const { chromium } = require('playwright');
const fs = require('fs');
const BASE = 'https://www.eidolum.com';
const PAGES = [
  '/', '/leaderboard', '/leaderboard?source=youtube', '/leaderboard?source=x',
  '/leaderboard?source=wallst', '/leaderboard?source=youtube&direction=bearish',
  '/leaderboard?source=x&direction=bearish', '/leaderboard?direction=bearish',
  '/leaderboard?sector=Technology', '/leaderboard?sector=Healthcare',
  '/leaderboard?sector=Energy&source=youtube', '/leaderboard?timeframe=short',
  '/leaderboard?timeframe=long', '/leaderboard?metric=hit_rate', '/leaderboard?tab=recent',
  '/forecaster/9891', '/forecaster/9978', '/forecaster/9911', '/forecaster/12569',
  '/asset/NVDA', '/asset/TSLA', '/asset/AAPL', '/forecasters', '/analysts',
  '/predictions', '/how-it-works', '/methodology',
  '/admin/companies', '/admin/companies/MU', '/record',
  '/predictions?page=51', '/admin/address-check', '/admin/tools/brief',
];
const BAD = /(something went wrong|failed to load|\bundefined\b|\bNaN\b|\bnull\b|error loading)/;
(async () => {
  fs.mkdirSync('shots', { recursive: true });
  const b = await chromium.launch();
  const out = [];
  for (const theme of ['light', 'dark']) for (const w of [390, 1280]) {
    const ctx = await b.newContext({ viewport: { width: w, height: 900 }, colorScheme: theme });
    await ctx.addInitScript(t => { try { localStorage.setItem('eidolum_theme', t); } catch (e) {} }, theme);
    for (const path of PAGES) {
      const p = await ctx.newPage();
      const errs = [];
      p.on('console', m => { if (m.type() === 'error') errs.push(m.text().slice(0, 160)); });
      p.on('pageerror', e => errs.push('PAGEERR ' + String(e).slice(0, 160)));
      let status = 0;
      try {
        const r = await p.goto(BASE + path, { waitUntil: 'networkidle', timeout: 45000 });
        status = r ? r.status() : 0;
      } catch (e) { errs.push('GOTO ' + e.message.slice(0, 120)); }
      await p.waitForTimeout(2500);
      const info = await p.evaluate(() => {
        const t = document.body ? document.body.innerText : '';
        return { len: t.length, text: t.slice(0, 20000),
          overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
          theme: document.documentElement.getAttribute('data-theme') };
      }).catch(() => ({ len: 0, text: '', overflow: false, theme: null }));
      const bad = (info.text.match(BAD) || [null])[0];
      const names = ['Chip Stock Investor', 'Ales World of Stocks', 'MarcJacksonLA', 'TheStockUp_', 'SchwartzFinance', 'Dividend Data']
        .filter(n => info.text.includes(n));
      const near = names.map(n => { const i = info.text.indexOf(n); return info.text.slice(Math.max(0, i - 60), i + 160).replace(/\s+/g, ' '); });
      const name = `${theme}_${w}_${path.replace(/[^a-z0-9]+/gi, '_')}.png`;
      if (w === 390 || path.startsWith('/forecaster') || path === '/leaderboard') await p.screenshot({ path: 'shots/' + name, fullPage: false });
      out.push({ theme, w, path, status, len: info.len, overflow: info.overflow, data_theme: info.theme, bad, names, near: (theme === 'light' && w === 1280) ? near : [], head: (theme === 'light' && w === 1280) ? info.text.slice(0, 600).replace(/\s+/g, ' ') : '', errors: errs.slice(0, 5) });
      console.log(JSON.stringify(out[out.length - 1]));
      await p.close();
    }
    await ctx.close();
  }
  await b.close();
  fs.writeFileSync('results.json', JSON.stringify(out, null, 1));
})();
