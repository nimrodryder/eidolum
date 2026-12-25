// Read-only: print one plug-in board and one site board as JSON (size check).
const API = 'https://api.eidolum.com/api/leaderboard';
(async () => {
  for (const q of ['limit=25&sort=accuracy&sector=Technology', 'min_predictions=30']) {
    const r = await fetch(`${API}?${q}`, { headers: { 'user-agent': 'eidolum-board-probe' } });
    console.log('BOARD ' + q + ' ' + (await r.text()));
  }
})();
