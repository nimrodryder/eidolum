// Read-only timing of live filtered leaderboards, asked the way the plug-in
// asks (one retry 1.5 s after a 503). Prints one JSON line per board.
const API = 'https://api.eidolum.com/api/leaderboard';
const today = new Date().toISOString().slice(0, 10);
const y = today.slice(0, 4);
const UP = 'limit=25&min_predictions=30';
const ACC = 'limit=25&sort=accuracy';
const boards = [
  ['warm control: youtube up', `${UP}&source=youtube`],
  ['warm control: tech acc', `${ACC}&sector=Technology`],
  ['youtube+tech up', `${UP}&source=youtube&sector=Technology`],
  ['youtube+tech acc', `${ACC}&source=youtube&sector=Technology`],
  ['x+tech up', `${UP}&source=x&sector=Technology`],
  ['wallst+tech up', `${UP}&source=wallst&sector=Technology`],
  ['wallst+tech+short up', `${UP}&source=wallst&sector=Technology&timeframe=short`],
  ['wallst+tech+short acc', `${ACC}&source=wallst&sector=Technology&timeframe=short`],
  ['youtube+short up', `${UP}&source=youtube&timeframe=short`],
  ['youtube+bearish up', `${UP}&source=youtube&direction=bearish`],
  ['wallst+year up', `${UP}&source=wallst&date_from=${y}-01-01&date_to=${today}`],
  ['youtube+year acc', `${ACC}&source=youtube&date_from=${y}-01-01&date_to=${today}`],
  ['healthcare+short acc', `${ACC}&sector=Healthcare&timeframe=short`],
  ['tech+year up', `${UP}&sector=Technology&date_from=${y}-01-01&date_to=${today}`],
  ['x+energy acc', `${ACC}&source=x&sector=Energy`],
  ['site 100 rows default', `min_predictions=30`],
  ['x+tech+short acc', `${ACC}&source=x&sector=Technology&timeframe=short`],
  ['youtube+healthcare+long up', `${UP}&source=youtube&sector=Healthcare&timeframe=long`],
  ['x+energy+medium acc', `${ACC}&source=x&sector=Energy&timeframe=medium`],
  ['wallst+financials+long up', `${UP}&source=wallst&sector=Financial%20Services&timeframe=long`],
  ['wallst+utilities+medium acc', `${ACC}&source=wallst&sector=Utilities&timeframe=medium`],
  ['2025+drops up', `${UP}&direction=bearish&date_from=${y - 1}-01-01&date_to=${y - 1}-12-31`],
  ['not in list: wallst+tech+short+drops', `${UP}&source=wallst&sector=Technology&timeframe=short&direction=bearish`],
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
