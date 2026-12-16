import { wp } from '../constants/plainWords';
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { SlidersHorizontal, X } from 'lucide-react';
import { getLeaderboard } from '../api';
import useSEO from '../hooks/useSEO';
import Footer from '../components/Footer';
import { useFeatures } from '../context/FeatureContext';
import { HIDE_COMMUNITY, HIDE_COMPARE } from '../config/uiSwitches';
import { plainReturns } from '../components/simple/SimpleBits';

// Simple-mode expert ranking: one big number per expert, one Filter button.
// The engine (alpha ranking, shrinkage, minimum calls) lives in the backend;
// this page only shows its answer in plain words.

const SOURCES = [
  { key: 'all', label: 'Everyone' },
  { key: 'wallst', label: 'Wall St analysts' },
  { key: 'youtube', label: 'YouTube' },
  { key: 'x', label: 'X' },
];

const SECTORS = ['All', 'Technology', 'Healthcare', 'Financial Services', 'Consumer Cyclical', 'Consumer Defensive', 'Energy', 'Industrials', 'Communication Services', 'Real Estate', 'Utilities', 'Basic Materials', 'Crypto'];

// Minimum scored calls before an expert is ranked (backend ALPHA_MIN_CALLS).
const MIN_CALLS = 10;

function signed(v) {
  const n = Number(v) || 0;
  return `${n >= 0 ? '+' : '−'}${Math.abs(n).toFixed(0).replace(/^-0$/, "0")}%`;
}

function initials(name) {
  return (name || '?').split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase();
}

// Ways to rank, in plain words. Same engine as the old leaderboard:
// alpha is the API default, the others are its `sort` values.
const METRICS = [
  { key: 'alpha', label: 'Beat the S&P 500', note: 'Average move of the stocks they picked, 3 months after each call, next to the S&P 500 in the same 3 months. Whoever beat the S&P 500 by the most is first; longer records count for more.', col: 'Their stocks, 3 months later' },
  { key: 'hit_rate', label: 'Calls right', note: 'Ranked by how many of their calls came true.', col: 'calls right' },
  { key: 'avg_return', label: 'Average gain', note: 'Ranked by the average gain of their calls.', col: 'avg gain' },
];

const DIRECTIONS = [
  { key: 'All', label: 'All calls' },
  { key: 'bullish', label: 'Up calls' },
  { key: 'bearish', label: 'Down calls' },
];

const TIMEFRAMES = [
  { key: 'all', label: 'Any length' },
  { key: 'short', label: 'Up to 3 months' },
  { key: 'medium', label: '3 to 12 months' },
  { key: 'long', label: 'A year or more' },
];

const VIEWS = [
  { key: 'alltime', label: 'Best' },
  { key: 'week', label: 'This week' },
  { key: 'recent', label: 'Just checked' },
];

const PLATFORM_WORD = { youtube: 'YouTube', x: 'X', twitter: 'X', institutional: 'Wall St', analyst: 'Wall St', stocktwits: 'StockTwits', player: 'Community', insider: 'Insider', congress: 'Congress' };

// The one number for a row, in plain words.
export function headline(f, metric = 'alpha') {
  if (metric === 'avg_return') {
    const v = Number(f.avg_return) || 0;
    return { big: signed(v), good: v >= 0 };
  }
  if (metric === 'alpha' && f.ranked_by === 'alpha') {
    // The plain move of their stocks, with the S&P 500 under it; the gap
    // between the two only orders the list.
    const p = plainReturns(f.avg_stock_return_13w, f.avg_sp500_return_13w);
    // Green when the call beat the S&P 500 (alpha is sign-flipped for down calls).
    if (p) return { big: signed(p.stock), good: (f.alpha ?? 0) >= 0, small: `S&P 500 ${signed(p.sp)}` };
    const up = (f.alpha ?? 0) >= 0;
    return { big: signed(f.alpha), good: up };
  }
  const acc = Math.round(Number(f.accuracy_rate) || 0);
  return { big: `${wp(acc)}%`, good: acc >= 50 };
}

function Avatar({ f }) {
  const [broken, setBroken] = useState(false);
  if (f.profile_image_url && !broken) {
    return <img src={f.profile_image_url} alt="" onError={() => setBroken(true)} className="w-10 h-10 rounded-full object-cover shrink-0 bg-surface-2" />;
  }
  return (
    <div className="w-10 h-10 rounded-full bg-accent/15 text-accent flex items-center justify-center text-sm font-bold shrink-0" aria-hidden="true">
      {initials(f.name)}
    </div>
  );
}

function expertLink(f) {
  if (f.source === 'player' || f.platform === 'player') return `/profile/${f.id}`;
  return f.slug ? `/analyst/${f.slug}` : `/forecaster/${f.id}`;
}

function ExpertRow({ f, metric, rank, sub }) {
  const h = headline(f, metric);
  const total = Number(f.total_predictions) || 0;
  const right = Number(f.correct_predictions) || 0;
  const where = f.firm || PLATFORM_WORD[f.platform] || '';
  const line = sub ?? [where, total > 0 ? `Right ${right} of ${total}` : null].filter(Boolean).join(' · ');
  return (
    <Link
      to={expertLink(f)}
      className="flex items-center gap-3 py-3.5 px-1 border-b border-border last:border-b-0 hover:bg-surface-2/60 transition-colors min-h-[64px]"
    >
      <span className="w-6 text-right text-sm text-muted tabular-nums shrink-0">{rank ?? f.rank}</span>
      <Avatar f={f} />
      <div className="flex-1 min-w-0">
        <div className="text-[15px] font-semibold text-text-primary truncate">{f.name}</div>
        <div className="text-[13px] text-text-secondary truncate">{line}</div>
      </div>
      {h && (
        <div className="text-right shrink-0">
          <div className={`text-xl font-semibold tabular-nums ${h.good ? 'text-positive' : 'text-negative'}`}>{h.big}</div>
          {h.small && <div className="text-[12px] text-text-secondary tabular-nums">{h.small}</div>}
        </div>
      )}
    </Link>
  );
}

function Pills({ options, value, onChange }) {
  return (
    <div className="flex flex-wrap gap-2 mb-5">
      {options.map(o => (
        <button key={o.key} type="button" onClick={() => onChange(o.key)}
          className={`px-4 min-h-[44px] rounded-full text-sm font-medium border transition-colors ${value === o.key ? 'bg-accent/15 text-accent border-accent/40' : 'bg-surface-2 text-text-secondary border-border'}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export const DEFAULT_FILTERS = { metric: 'alpha', source: 'all', sector: 'All', direction: 'All', timeframe: 'all', inactive: false };

function FilterSheet({ value, sources, onApply, onClose }) {
  const [v, setV] = useState(value);
  const set = (k) => (x) => setV(prev => ({ ...prev, [k]: x }));
  return (
    <div className="fixed inset-0 z-[70] bg-bg/80 backdrop-blur-sm flex items-end sm:items-center justify-center" onClick={onClose}>
      <div
        role="dialog"
        aria-label="Filter experts"
        className="w-full sm:max-w-lg max-h-[88vh] overflow-y-auto bg-surface border border-border rounded-t-2xl sm:rounded-2xl p-5 pb-[calc(20px+env(safe-area-inset-bottom,0px))]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-semibold">Filter</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="w-11 h-11 flex items-center justify-center text-muted"><X className="w-5 h-5" /></button>
        </div>
        <div className="text-sm font-medium text-text-secondary mb-2">Rank by</div>
        <Pills options={METRICS} value={v.metric} onChange={set('metric')} />
        <div className="text-sm font-medium text-text-secondary mb-2">Who</div>
        <Pills options={sources} value={v.source} onChange={set('source')} />
        <div className="text-sm font-medium text-text-secondary mb-2">Which calls</div>
        <Pills options={DIRECTIONS} value={v.direction} onChange={set('direction')} />
        <div className="text-sm font-medium text-text-secondary mb-2">How long the call runs</div>
        <Pills options={TIMEFRAMES} value={v.timeframe} onChange={set('timeframe')} />
        <label htmlFor="sector-filter" className="block text-sm font-medium text-text-secondary mb-2">Sector</label>
        <select id="sector-filter" value={v.sector} onChange={(e) => set('sector')(e.target.value)}
          className="w-full min-h-[48px] bg-surface-2 border border-border rounded-xl px-3 text-base text-text-primary mb-5">
          {SECTORS.map(s => <option key={s} value={s}>{s === 'All' ? 'All sectors' : s}</option>)}
        </select>
        <label className="flex items-center gap-3 min-h-[44px] mb-6 text-[15px] text-text-primary">
          <input type="checkbox" checked={v.inactive} onChange={e => set('inactive')(e.target.checked)} className="w-5 h-5 accent-[var(--color-accent)]" />
          Include experts with no recent calls
        </label>
        <div className="flex gap-2">
          <button type="button" onClick={() => onApply(DEFAULT_FILTERS)} className="flex-1 min-h-[48px] rounded-xl border border-border text-sm font-medium text-text-secondary">Clear</button>
          <button type="button" onClick={() => onApply(v)} className="flex-1 min-h-[48px] rounded-xl btn-primary text-sm font-semibold">Show experts</button>
        </div>
      </div>
    </div>
  );
}

function readFilters(sp) {
  return {
    metric: sp.get('metric') || 'alpha',
    source: sp.get('source') || 'all',
    sector: sp.get('sector') || 'All',
    direction: sp.get('direction') || 'All',
    timeframe: sp.get('timeframe') || 'all',
    inactive: sp.get('inactive') === '1',
  };
}

export default function ExpertsSimple() {
  useSEO({
    title: 'Best experts | Eidolum',
    description: 'Which stock experts beat the market? Every call checked against real prices.',
  });
  const features = useFeatures();
  const [searchParams, setSearchParams] = useSearchParams();
  const view = searchParams.get('tab') || 'alltime';
  const f = readFilters(searchParams);
  const fKey = JSON.stringify(f);
  const [rows, setRows] = useState([]);
  const [week, setWeek] = useState(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [filterOpen, setFilterOpen] = useState(false);

  const sources = [
    ...SOURCES,
    { key: 'community', label: 'Community' },
    ...(features?.insider_congress_sources ? [{ key: 'insider', label: 'Insiders' }, { key: 'congress', label: 'Congress' }] : []),
  ];

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setFailed(false);
    const params = {};
    if (view === 'week') {
      params.tab = 'week';
    } else {
      if (view === 'recent') params.sort = 'recent';
      else if (f.metric === 'avg_return') params.sort = 'avg_return';
      else if (f.metric === 'hit_rate') params.sort = 'accuracy';
      if (f.source !== 'all') params.source = f.source;
      if (f.sector !== 'All') params.sector = f.sector;
      if (f.direction !== 'All') params.direction = f.direction;
      if (f.timeframe !== 'all') params.timeframe = f.timeframe;
      if (f.inactive) params.include_dormant = 'true';
    }
    getLeaderboard(params)
      .then(r => {
        if (!alive) return;
        if (view === 'week' && r && !Array.isArray(r)) { setWeek(r); setRows([]); }
        else { setWeek(null); setRows(Array.isArray(r) ? r : []); }
      })
      .catch(() => { if (alive) { setRows([]); setWeek(null); setFailed(true); } })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, fKey]);

  function writeParams(nextView, nf) {
    const next = {};
    if (nextView !== 'alltime') next.tab = nextView;
    if (nf.metric !== 'alpha') next.metric = nf.metric;
    if (nf.source !== 'all') next.source = nf.source;
    if (nf.sector !== 'All') next.sector = nf.sector;
    if (nf.direction !== 'All') next.direction = nf.direction;
    if (nf.timeframe !== 'all') next.timeframe = nf.timeframe;
    if (nf.inactive) next.inactive = '1';
    setSearchParams(next, { replace: true });
  }
  function apply(nf) { writeParams(view, nf); setFilterOpen(false); }

  const metric = METRICS.find(m => m.key === f.metric) || METRICS[0];
  // If the alpha board isn't ready the API falls back to accuracy.
  const shownMetric = f.metric === 'alpha' && rows.length && rows[0]?.ranked_by !== 'alpha' ? METRICS[1] : metric;
  const activeFilters = [
    f.metric !== 'alpha' ? metric.label : null,
    f.source !== 'all' ? sources.find(s => s.key === f.source)?.label : null,
    f.direction !== 'All' ? DIRECTIONS.find(d => d.key === f.direction)?.label : null,
    f.timeframe !== 'all' ? TIMEFRAMES.find(t => t.key === f.timeframe)?.label : null,
    f.sector !== 'All' ? f.sector : null,
    f.inactive ? 'Including inactive' : null,
  ].filter(Boolean);

  const scoredWeek = week?.scored_this_week || [];
  const newWeek = week?.new_calls_this_week || [];

  return (
    <div>
      <div className="max-w-2xl lg:max-w-3xl mx-auto px-4 sm:px-6 pt-6 sm:pt-10 pb-8">
        <div className="flex items-start justify-between gap-3 mb-2">
          <h1 className="headline-serif text-3xl sm:text-4xl text-text-primary leading-tight">Best experts</h1>
          {view !== 'week' && (
            <button type="button" onClick={() => setFilterOpen(true)}
              className="inline-flex items-center gap-1.5 min-h-[44px] px-4 rounded-full border border-border bg-surface text-sm font-medium text-text-primary shrink-0">
              <SlidersHorizontal className="w-4 h-4" /> Filter{activeFilters.length ? ` (${activeFilters.length})` : ''}
            </button>
          )}
        </div>

        <div role="tablist" className="inline-flex p-1 rounded-full bg-surface-2 border border-border mt-2 mb-3">
          {VIEWS.map(v => (
            <button key={v.key} role="tab" aria-selected={view === v.key} type="button" onClick={() => writeParams(v.key, f)}
              className={`px-4 min-h-[40px] rounded-full text-sm font-medium transition-colors ${view === v.key ? 'bg-surface text-text-primary shadow-sm' : 'text-text-secondary'}`}>
              {v.label}
            </button>
          ))}
        </div>

        <p className="text-sm sm:text-[15px] text-text-secondary mb-1">
          {view === 'week' ? 'Who got calls checked this week, and who made new ones.'
            : view === 'recent' ? 'Experts whose calls were checked most recently.'
            : shownMetric.note}
        </p>
        {view !== 'week' && activeFilters.length > 0 && (
          <p className="text-sm text-accent mb-1">Showing: {activeFilters.join(' · ')}</p>
        )}

        {loading ? (
          <div className="mt-5 border-t border-border py-16 text-center text-sm text-muted">Loading experts...</div>
        ) : failed ? (
          <div className="mt-5 border-t border-border py-16 text-center text-sm text-muted">Couldn't load the ranking. Try again in a minute.</div>
        ) : view === 'week' ? (
          <div className="lg:grid lg:grid-cols-2 lg:gap-10">
            <section className="mt-6">
              <h2 className="text-[17px] font-semibold text-text-primary">Checked this week</h2>
              <div className="mt-3 border-t border-border">
                {scoredWeek.length === 0
                  ? <p className="py-6 text-sm text-muted">No calls were checked this week yet.</p>
                  : scoredWeek.map((x, i) => <ExpertRow key={`s${x.id}`} f={x} metric="hit_rate" rank={i + 1}
                      sub={`Right ${x.correct_predictions || 0} of ${x.total_predictions || 0} this week`} />)}
              </div>
            </section>
            <section className="mt-6">
              <h2 className="text-[17px] font-semibold text-text-primary">Made new calls this week</h2>
              <div className="mt-3 border-t border-border">
                {newWeek.length === 0
                  ? <p className="py-6 text-sm text-muted">No new calls this week yet.</p>
                  : newWeek.map((x, i) => (
                    <Link key={`n${x.id}-${i}`} to={expertLink(x)} className="flex items-center gap-3 py-3.5 px-1 border-b border-border last:border-b-0 hover:bg-surface-2/60 transition-colors min-h-[64px]">
                      <Avatar f={x} />
                      <div className="flex-1 min-w-0">
                        <div className="text-[15px] font-semibold text-text-primary truncate">{x.name}</div>
                        <div className="text-[13px] text-text-secondary truncate">{PLATFORM_WORD[x.platform] || ''}</div>
                      </div>
                      <div className="text-right shrink-0 text-[15px] text-text-primary tabular-nums">{x.new_predictions} new</div>
                    </Link>
                  ))}
              </div>
            </section>
          </div>
        ) : (
          <>
            {rows[0]?.min_calls_note && (
              <p className="text-xs text-muted mt-5 leading-relaxed">{rows[0].min_calls_note}</p>
            )}
            {rows.length > 0 && (
              <div className={`flex justify-end text-xs text-muted ${rows[0]?.min_calls_note ? 'mt-2' : 'mt-5'} pb-1 pr-1`}>{shownMetric.col}</div>
            )}
            <div className={`border-t border-border ${rows.length === 0 ? 'mt-5' : ''}`}>
              {rows.length === 0 ? (
                <div className="py-16 text-center text-sm text-muted">
                  Nobody here has enough checked calls yet.
                  {activeFilters.length > 0 && <> <button type="button" onClick={() => apply(DEFAULT_FILTERS)} className="text-accent font-medium">Show everyone</button></>}
                </div>
              ) : (
                rows.map((x, i) => <ExpertRow key={x.id} f={x} metric={shownMetric.key} rank={x.rank ?? i + 1} />)
              )}
            </div>
          </>
        )}

        <p className="text-xs text-muted mt-4 leading-relaxed">
          Experts with fewer than {MIN_CALLS} checked calls aren't ranked yet.{' '}
          <Link to="/how-it-works" className="text-accent">How we check calls</Link>
        </p>
        <div className="mt-6 flex flex-wrap gap-x-6">
          <Link to="/forecasters" className="text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">All experts A to Z</Link>
          <Link to="/leaderboard/report-cards" className="text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">Monthly report cards</Link>
          <Link to="/power-rankings" className="text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">Power rankings</Link>
          {!HIDE_COMMUNITY && <Link to="/community" className="text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">Community ranking</Link>}
          {!HIDE_COMPARE && features?.compare_analysts && <Link to="/compare" className="text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">Compare two experts</Link>}
        </div>
      </div>
      {filterOpen && <FilterSheet value={f} sources={sources} onApply={apply} onClose={() => setFilterOpen(false)} />}
      <Footer />
    </div>
  );
}
