// Read-only capture of the live site for a design review (2026-12-15).
// Opens public pages of www.eidolum.com at phone / tablet / desktop sizes,
// in dark and light, and saves: screenshots, page text, axe accessibility
// results and a short keyboard (Tab) walk. Clicks only "Follow" to see the
// popup; never types or submits anything.
import { chromium } from 'playwright';
import { AxeBuilder } from '@axe-core/playwright';
import fs from 'node:fs';
import path from 'node:path';

const BASE = process.env.SITE || 'https://www.eidolum.com';
const OUT = process.env.OUT || 'out';
fs.mkdirSync(OUT, { recursive: true });

const SIZES = { phone: { width: 375, height: 812 }, tablet: { width: 768, height: 1024 }, desktop: { width: 1440, height: 900 } };
const THEMES = ['dark', 'light'];
const log = [];
const note = (o) => { log.push(o); console.log(JSON.stringify(o)); };

async function open(browser, size, theme, firstVisit = false) {
  const ctx = await browser.newContext({ viewport: SIZES[size], colorScheme: theme, deviceScaleFactor: size === 'phone' ? 2 : 1 });
  // A returning visitor: theme chosen, splash and onboarding already seen.
  // firstVisit leaves storage empty, as a new visitor arrives.
  if (!firstVisit) await ctx.addInitScript((t) => { try { localStorage.setItem('eidolum_theme', t); localStorage.setItem('eidolum_visited', '1'); localStorage.setItem('eidolum_onboarding_complete', 'true'); } catch (e) {} }, theme);
  return ctx;
}

async function settle(page) {
  try { await page.waitForLoadState('networkidle', { timeout: 20000 }); } catch (e) {}
  await page.waitForTimeout(2500);
}

async function findExpertPath(browser) {
  const ctx = await open(browser, 'desktop', 'dark');
  const page = await ctx.newPage();
  await page.goto(BASE + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
  await settle(page);
  const href = await page.evaluate(() => {
    const a = document.querySelector('[data-testid="top-experts"] a[href*="/analyst/"], [data-testid="top-experts"] a[href*="/forecaster/"], a[href*="/analyst/"], a[href*="/forecaster/"]');
    return a ? a.getAttribute('href') : null;
  });
  await ctx.close();
  return href;
}

async function shoot(browser, name, urlPath, size, theme, opts = {}) {
  const ctx = await open(browser, size, theme, !!opts.firstVisit);
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  const t0 = Date.now();
  let status = null;
  try {
    const r = await page.goto(BASE + urlPath, { waitUntil: 'domcontentloaded', timeout: 60000 });
    status = r && r.status();
  } catch (e) { errors.push('goto: ' + e.message); }
  await settle(page);
  const base = `${name}_${size}_${theme}`;
  if (opts.clickFollow) {
    const btn = page.getByRole('button', { name: /^follow/i }).first();
    try { await btn.click({ timeout: 8000 }); await page.waitForTimeout(1200); } catch (e) { errors.push('follow click: ' + e.message); }
  }
  // first screen (what a visitor sees before scrolling) + full page
  await page.screenshot({ path: path.join(OUT, `${base}_fold.jpg`), type: 'jpeg', quality: 72 });
  if (!opts.clickFollow) await page.screenshot({ path: path.join(OUT, `${base}_full.jpg`), type: 'jpeg', quality: 60, fullPage: true });
  const info = await page.evaluate(() => ({
    title: document.title,
    url: location.href,
    height: document.documentElement.scrollHeight,
    hscroll: document.documentElement.scrollWidth > window.innerWidth + 1,
    smallTargets: [...document.querySelectorAll('a,button,[role=button],input,select')]
      .filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && (r.width < 44 || r.height < 44) && getComputedStyle(e).visibility !== 'hidden'; })
      .length,
    fonts: [...new Set([...document.querySelectorAll('body *')].slice(0, 3000).map(e => getComputedStyle(e).fontFamily.split(',')[0].trim()))].slice(0, 12),
  }));
  if (size !== 'tablet' && !opts.clickFollow) {
    fs.writeFileSync(path.join(OUT, `${base}_text.txt`), await page.evaluate(() => document.body.innerText));
    try {
      const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
      const slim = axe.violations.map(v => ({ id: v.id, impact: v.impact, help: v.help, count: v.nodes.length, examples: v.nodes.slice(0, 4).map(n => ({ target: n.target, summary: (n.failureSummary || '').slice(0, 300), html: n.html.slice(0, 200) })) }));
      fs.writeFileSync(path.join(OUT, `${base}_axe.json`), JSON.stringify({ url: info.url, violations: slim, passes: axe.passes.length, incomplete: axe.incomplete.length }, null, 1));
    } catch (e) { errors.push('axe: ' + e.message); }
  }
  if (opts.keyboard) {
    const walk = [];
    for (let i = 0; i < 14; i++) {
      await page.keyboard.press('Tab');
      walk.push(await page.evaluate(() => {
        const e = document.activeElement; if (!e) return null;
        const s = getComputedStyle(e); const r = e.getBoundingClientRect();
        return { tag: e.tagName, text: (e.innerText || e.getAttribute('aria-label') || '').trim().slice(0, 40), outline: s.outlineStyle + ' ' + s.outlineWidth, boxShadow: s.boxShadow.slice(0, 40), visible: r.width > 0 && r.top < innerHeight && r.bottom > 0 };
      }));
    }
    await page.screenshot({ path: path.join(OUT, `${base}_tab14.jpg`), type: 'jpeg', quality: 72 });
    fs.writeFileSync(path.join(OUT, `${base}_keyboard.json`), JSON.stringify(walk, null, 1));
  }
  note({ name, size, theme, status, ms: Date.now() - t0, ...info, errors });
  await ctx.close();
}

const browser = await chromium.launch();
const expert = (await findExpertPath(browser)) || '/leaderboard';
for (const size of ['phone', 'desktop']) await shoot(browser, 'home-first-visit', '/', size, 'dark', { firstVisit: true });
const PAGES = [
  ['home', '/'],
  ['leaderboard', '/leaderboard'],
  ['expert', expert],
  ['stock', '/asset/NVDA'],
  ['about', '/about'],
];
for (const theme of THEMES) {
  for (const size of Object.keys(SIZES)) {
    for (const [name, p] of PAGES) {
      await shoot(browser, name, p, size, theme, { keyboard: name === 'home' && size === 'desktop' });
    }
    if (size !== 'tablet') await shoot(browser, 'follow-popup', expert, size, theme, { clickFollow: true });
  }
}
fs.writeFileSync(path.join(OUT, 'pages.json'), JSON.stringify({ base: BASE, expert, captured_at: new Date().toISOString(), log }, null, 1));
await browser.close();
