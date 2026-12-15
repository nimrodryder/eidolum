// Scratch: render one local build of the old site (before = main, after = fix
// branch) with real read-only API data. The production API only allows
// eidolum.com origins, so API GETs are fetched from Node (no CORS) and handed
// to the page. Nothing is written to the site or the API.
import { chromium } from 'playwright';
import AxeBuilder from '@axe-core/playwright';
import fs from 'node:fs';
import path from 'node:path';

const BASE = process.env.BASE || 'http://localhost:5173';
const LABEL = process.env.LABEL || 'after';
const OUT = path.join(process.env.OUT || 'results', LABEL);
fs.mkdirSync(OUT, { recursive: true });
const report = { label: LABEL, pages: {} };

async function wire(context) {
  // Public read-only calls go through the site's edge cache (/api/edge/...),
  // which only exists on the deployed site: fetch them from there.
  await context.route(`${BASE}/api/edge/**`, async route => {
    const u = new URL(route.request().url());
    try {
      const r = await route.fetch({ url: 'https://www.eidolum.com' + u.pathname + u.search });
      await route.fulfill({ response: r });
    } catch { await route.fulfill({ status: 502, body: '{}' }); }
  });
  await context.route('https://api.eidolum.com/**', async route => {
    const req = route.request();
    const cors = { 'access-control-allow-origin': BASE, 'access-control-allow-credentials': 'true',
      'access-control-allow-headers': '*', 'access-control-allow-methods': 'GET,POST,OPTIONS' };
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors });
    if (req.method() !== 'GET') return route.fulfill({ status: 403, headers: cors, body: '{}' }); // read-only
    try {
      const r = await route.fetch({ headers: { ...req.headers(), origin: 'https://www.eidolum.com' } });
      await route.fulfill({ response: r, headers: { ...r.headers(), ...cors } });
    } catch { await route.fulfill({ status: 502, headers: cors, body: '{}' }); }
  });
}

async function settle(page) {
  await page.waitForLoadState('networkidle', { timeout: 30000 }).catch(() => {});
  await page.waitForTimeout(1500);
}

const sizes = { phone: { width: 375, height: 812 }, desktop: { width: 1440, height: 900 } };
const browser = await chromium.launch();

for (const [sz, vp] of Object.entries(sizes)) {
  for (const scheme of sz === 'phone' ? ['light', 'dark'] : ['light']) {
    const context = await browser.newContext({ viewport: vp, colorScheme: scheme, deviceScaleFactor: 2,
      isMobile: sz === 'phone', hasTouch: sz === 'phone' });
    await wire(context);
    // Same state as a returning visitor who closed the welcome card once.
    await context.addInitScript(() => { try { localStorage.setItem('eidolum_onboarding_complete', 'true'); } catch {} });
    const page = await context.newPage();
    for (const [name, url] of [['home', '/'], ['nvda', '/asset/NVDA'], ['elf', '/asset/ELF'], ['about', '/about']]) {
      if (scheme === 'dark' && name !== 'home') continue;
      const key = `${name}_${sz}_${scheme}`;
      await page.goto(BASE + url, { waitUntil: 'domcontentloaded' });
      await settle(page);
      // close any first-visit popup so the page itself shows
      await page.keyboard.press('Escape').catch(() => {});
      await page.screenshot({ path: `${OUT}/${key}_first.png` });
      await page.screenshot({ path: `${OUT}/${key}_full.png`, fullPage: true });
      const text = await page.evaluate(() => document.body.innerText);
      fs.writeFileSync(`${OUT}/${key}.txt`, text);
      const info = { url };
      if (name === 'home') {
        info.search = await page.evaluate(() => {
          const s = document.querySelector('[data-testid="stock-answer-search"] input') || document.querySelector('input[type="search"], input[placeholder]');
          if (!s) return null;
          const r = s.getBoundingClientRect();
          return { top: Math.round(r.top), height: Math.round(r.height), onFirstScreen: r.bottom <= innerHeight, placeholder: s.placeholder };
        });
        info.smallTargets = await page.evaluate(() => {
          const out = [];
          for (const el of document.querySelectorAll('[data-testid="what-you-get"] a, [data-testid="what-you-get"] button, [data-testid="stock-answer-search"] a, [data-testid="stock-answer-search"] button, [data-testid="stock-answer-search"] input')) {
            const r = el.getBoundingClientRect();
            if (r.width && (r.height < 44 || r.width < 44)) out.push({ text: (el.innerText || el.placeholder || '').slice(0, 60), w: Math.round(r.width), h: Math.round(r.height) });
          }
          return out;
        });
      }
      if (name !== 'home') {
        info.explainer = text.split('\n').filter(l => /In simple terms/.test(l)).slice(0, 12);
        info.percents = text.split('\n').filter(l => /\d+%/.test(l)).slice(0, 40);
      }
      if (scheme === 'light') {
        const axe = await new AxeBuilder({ page }).analyze().catch(e => ({ violations: [], error: String(e) }));
        info.axe = axe.violations.map(v => ({ id: v.id, impact: v.impact, nodes: v.nodes.length }));
        const cc = axe.violations.find(v => v.id === 'color-contrast');
        if (cc) fs.writeFileSync(`${OUT}/${key}_contrast.txt`, cc.nodes.map(n => `${n.target.join(' ')} | ${(n.any[0]?.message || '').slice(0, 140)} | ${n.html.slice(0, 120)}`).join('\n'));
      }
      report.pages[key] = info;
    }
    // search states on the home page (phone + desktop, light)
    if (scheme === 'light') {
      await page.goto(BASE + '/', { waitUntil: 'domcontentloaded' });
      await settle(page);
      await page.keyboard.press('Escape').catch(() => {});
      const input = page.locator('[data-testid="stock-answer-search"] input').first();
      const fallback = page.locator('input').first();
      const box = (await input.count()) ? input : fallback;
      for (const [q, tag] of [['zzqxv', 'empty'], ['Henry', 'person'], ['NVDA', 'stock']]) {
        await box.fill('');
        await box.click();
        await box.type(q, { delay: 40 });
        await page.waitForTimeout(2500);
        await page.screenshot({ path: `${OUT}/search_${tag}_${sz}.png` });
        report.pages[`search_${tag}_${sz}`] = { query: q, dropdown: await page.evaluate(() => {
          const el = document.querySelector('[role="listbox"], [role="status"]');
          return el ? el.innerText.slice(0, 400) : null; }) };
      }
      // keyboard: first focus stops from the top of the page
      await page.goto(BASE + '/', { waitUntil: 'domcontentloaded' });
      await settle(page);
      const tabs = [];
      for (let i = 0; i < 12; i++) {
        await page.keyboard.press('Tab');
        tabs.push(await page.evaluate(() => { const a = document.activeElement; return `${a.tagName.toLowerCase()} ${(a.innerText || a.getAttribute('aria-label') || a.placeholder || '').trim().slice(0, 50)}`; }));
      }
      report.pages[`tab_${sz}`] = tabs;
    }
    // largest text: double root size on the phone home
    if (sz === 'phone' && scheme === 'light') {
      await page.goto(BASE + '/', { waitUntil: 'domcontentloaded' });
      await settle(page);
      await page.keyboard.press('Escape').catch(() => {});
      await page.addStyleTag({ content: 'html{font-size:200% !important}' });
      await page.waitForTimeout(500);
      await page.screenshot({ path: `${OUT}/home_phone_bigtext_first.png` });
      report.pages.bigtext_overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
    }
    await context.close();
  }
}
await browser.close();
fs.writeFileSync(`${OUT}/report.json`, JSON.stringify(report, null, 2));
console.log(JSON.stringify(report, null, 1).slice(0, 4000));
