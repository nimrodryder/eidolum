// Part I3 pictures: the "ask Eidolum to add it" page, 6 states x 2 themes at 390 px.
// Nothing is forwarded to Eidolum: only loads, a client-side message, and one
// send the server refuses before forwarding (an e-mail address).
const { chromium } = require('playwright');
const fs = require('fs');
const AXE = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');
const A = 'http://127.0.0.1:8801/request';
const STATES = [
  ['r1-load-empty', A, null],
  ['r2-load-candidate', A + '#c=c36', null],
  ['r3-load-video', A + '#video=dQw4w9WgXcQ', null],
  ['r4-load-typed-name', A + '#name=Zorblat%20Finance', null],
  ['r5-press-with-empty-box', A, 'send'],
  ['r6-server-refuses-email', A + '#name=me%40example.com', 'send'],
];
(async () => {
  fs.mkdirSync('out', { recursive: true });
  const b = await chromium.launch();
  const report = [];
  for (const axePass of [false, true]) {
  for (const theme of ['light', 'dark']) {
    for (const [name, url, action] of STATES) {
      const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: theme, bypassCSP: axePass });
      const p = await ctx.newPage();
      const errs = [], foreign = [], posts = [];
      p.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
      p.on('pageerror', e => errs.push(String(e)));
      p.on('request', r => {
        if (!r.url().startsWith('http://127.0.0.1') && !r.url().startsWith('data:')) foreign.push(r.url());
        if (r.method() === 'POST') posts.push({ url: r.url(), body: r.postData() });
      });
      await p.goto(url, { waitUntil: 'load' });
      await p.waitForTimeout(300);
      const loadPosts = posts.length;
      if (action === 'send') { await p.tap('#send'); await p.waitForTimeout(800); }
      const info = await p.evaluate(() => ({
        sideways: document.documentElement.scrollWidth > window.innerWidth,
        value: document.getElementById('value').value,
        label: document.getElementById('value-label').textContent,
        kind: (document.querySelector('input[name="kind"]:checked') || {}).value,
        msg: document.getElementById('msg').textContent,
        small: [...document.querySelectorAll('button, a, input[type=text]')].filter(e => { const q = e.getBoundingClientRect(); return q.width > 0 && q.height > 0 && (q.height < 44 || q.width < 44) && getComputedStyle(e).display !== 'none'; }).map(e => e.outerHTML.slice(0, 70)),
        radioRows: [...document.querySelectorAll('.opt')].map(e => Math.round(e.getBoundingClientRect().height)),
      }));
      if (axePass) {
        await p.addScriptTag({ content: AXE });
        const res = await p.evaluate(async () => (await axe.run(document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21aa'] })).violations.map(v => v.id + ':' + v.nodes.length));
        const row = report.find(r => r.name === name && r.theme === theme);
        if (row) row.axe = res;
      } else {
        await p.screenshot({ path: `out/${name}-${theme}.png`, fullPage: true });
        report.push({ name, theme, loadPosts, posts, errs, foreign, axe: null, ...info });
      }
      await ctx.close();
    }
  }
  }
  await b.close();
  fs.writeFileSync('out/request-report.json', JSON.stringify(report, null, 1));
  for (const r of report) console.log(JSON.stringify(r));
})();
