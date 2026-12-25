// Read-only timing of live filtered leaderboards, asked the way the plug-in
// asks (one retry 1.5 s after a 503). Prints one JSON line per board.
const API = 'https://api.eidolum.com/api/leaderboard';
const today = new Date().toISOString().slice(0, 10);
const y = today.slice(0, 4);
const UP = 'limit=25&min_predictions=30';
const ACC = 'limit=25&sort=accuracy';
const boards = [
  ['last in round: x+crypto+long acc', `${ACC}&source=x&sector=Crypto&timeframe=long`],
  ['x+basic materials+medium acc', `${ACC}&source=x&sector=Basic%20Materials&timeframe=medium`],
  ['x+utilities+short acc', `${ACC}&source=x&sector=Utilities&timeframe=short`],
  ['youtube+real estate+long acc', `${ACC}&source=youtube&sector=Real%20Estate&timeframe=long`],
  ['wallst+comm services+medium acc', `${ACC}&source=wallst&sector=Communication%20Services&timeframe=medium`],
  ['wallst+consumer def+short up', `${UP}&source=wallst&sector=Consumer%20Defensive&timeframe=short`],
  ['wallst+tech+short up', `${UP}&source=wallst&sector=Technology&timeframe=short`],
  ['youtube+tech acc', `${ACC}&source=youtube&sector=Technology`],
];
const one = async (q) => {
  const t = Date.now();
  const r = await fetch(`${API}?${q}`, { headers: { 'user-agent': 'eidolum-board-probe' } });
  const txt = await r.text();
  return { status: r.status, ms: Date.now() - t, bytes: txt.length, rows: (() => { try { const b = JSON.parse(txt); return Array.isArray(b) ? b.length : null; } catch (e) { return null; } })() };
};
(async () => {
  for (const [name, q] of boards) {
    const t0 = Date.now();
    const first = await one(q);
    let second = null;
    if ([502, 503, 504].includes(first.status)) {
      await new Promise(r => setTimeout(r, 1500));
      second = await one(q);
    }
    const plugin_total_ms = Date.now() - t0;
    const again = await one(q);
    console.log(JSON.stringify({ name, q, first, second, plugin_total_ms, again }));
  }
})();
