// Part H pictures: the first page in 9 states x 2 themes at 390 px, phone emulation.
const { chromium } = require('playwright');
const fs = require('fs');
const AXE = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');
const A = 'http://127.0.0.1:8801/', B = 'http://127.0.0.1:8802/', C = 'http://127.0.0.1:8803/';
const STATES = [
  ['1-load-with-example', A, null],
  ['2-after-example-tap', A, 'chip'],
  ['3-own-solid', A, 'type:AAPL GOOGL AVGO'],
  ['4-one-thin-holding', A, 'type:PLTR NVDA'],
  ['5-unknown-symbol', A, 'type:ZZZQ'],
  ['6-empty-input', A, 'empty'],
  ['7-too-many-checks-429', B, 'limit'],
  ['8-cache-empty', C, null],
  ['9-index-fund', A, 'type:SPY'],
];
(async () => {
  fs.mkdirSync('out', { recursive: true });
  const b = await chromium.launch();
  const report = [];
  // Pass 1: the page as served (CSP on): errors, requests, layout, pictures.
  // Pass 2: same states with CSP bypassed, only to inject axe-core (an
  // injected script is inline, which the page's own CSP rightly blocks).
  for (const axePass of [false, true]) {
  for (const theme of ['light', 'dark']) {
    for (const [name, base, action] of STATES) {
      if (axePass && name.startsWith('7-')) continue;  // the 429 state would use up server B's minute again
      const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: theme, bypassCSP: axePass });
      const p = await ctx.newPage();
      const errs = [], foreign = [];
      p.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
      p.on('pageerror', e => errs.push(String(e)));
      p.on('request', r => { if (!r.url().startsWith('http://127.0.0.1') && !r.url().startsWith('data:')) foreign.push(r.url()); });
      const t0 = Date.now();
      await p.goto(base, { waitUntil: 'load' });
      let cardMs = null;
      try {
        await p.waitForFunction(() => { const f = document.getElementById('card'); return f && !f.hidden && f.offsetParent && parseInt(f.style.height || '0') > 50; }, null, { timeout: 4000 });
        cardMs = Date.now() - t0;
      } catch (e) {}
      const typ = async (v) => { await p.fill('#tickers', v); await p.tap('#go'); await p.waitForFunction(() => !document.getElementById('go').disabled, null, { timeout: 20000 }); await p.waitForTimeout(700); };
      if (action === 'chip') { await p.tap('.chip[data-n="1"]'); await p.waitForFunction(() => !document.getElementById('go').disabled, null, { timeout: 20000 }); await p.waitForTimeout(700); }
      if (action && action.startsWith('type:')) await typ(action.slice(5));
      if (action === 'empty') { await p.tap('#go'); await p.waitForTimeout(300); }
      if (action === 'limit') { for (const s of ['AAPL', 'MSFT', 'AMZN']) await typ(s); }
      const info = await p.evaluate(() => {
        const r = (id) => { const e = document.getElementById(id); return e ? e.getBoundingClientRect() : null; };
        return {
          sideways: document.documentElement.scrollWidth > window.innerWidth,
          msg: document.getElementById('msg').textContent,
          label: (document.getElementById('answer-label') || {}).textContent || null,
          note: (document.getElementById('note') && !document.getElementById('note').hidden) ? document.getElementById('note').textContent : null,
          h1Bottom: document.querySelector('h1').getBoundingClientRect().bottom,
          boxBottom: r('box').bottom,
          cardTop: (r('card') && !document.getElementById('card').hidden && !document.getElementById('answer').hidden) ? r('card').top : null,
          small: [...document.querySelectorAll('button, a, input')].filter(e => { const q = e.getBoundingClientRect(); return q.width > 0 && q.height > 0 && (q.height < 44 || q.width < 44) && getComputedStyle(e).display !== 'none'; }).map(e => e.outerHTML.slice(0, 70)),
        };
      });
      if (axePass) {
        await p.addScriptTag({ content: AXE });
        const axe = await p.evaluate(async () => (await axe.run(document)).violations.map(v => v.id + ':' + v.nodes.length + ':' + v.nodes.map(n => n.target.join(' ')).slice(0, 3).join('|')));
        const row = report.find(r => r.name === name && r.theme === theme);
        if (row) row.axe = axe;
        console.log('AXE', name, theme, JSON.stringify(axe));
        await ctx.close();
        continue;
      }
      await p.evaluate(() => window.scrollTo(0, 0));
      await p.screenshot({ path: `out/${name}-${theme}-first.png` });
      await p.screenshot({ path: `out/${name}-${theme}-full.png`, fullPage: true });
      const row = { name, theme, cardMs, errs, foreign, axe: null, ...info };
      report.push(row);
      console.log(JSON.stringify(row));
      await ctx.close();
    }
  }
  }
  fs.writeFileSync('out/report.json', JSON.stringify(report, null, 1));
  await b.close();
})();
