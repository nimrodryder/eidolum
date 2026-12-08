import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { SlidersHorizontal, X } from 'lucide-react';
import { getLeaderboard } from '../api';
import useSEO from '../hooks/useSEO';
import Footer from '../components/Footer';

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
  return `${n >= 0 ? '+' : '−'}${Math.abs(n).toFixed(1)}%`;
}

function initials(name) {
  return (name || '?').split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase();
}

// The one number for a row, in plain words.
export function headline(f) {
  if (f.ranked_by === 'alpha') {
    const up = (f.alpha ?? 0) >= 0;
    return { big: signed(f.alpha), good: up };
  }
  const acc = Math.round(Number(f.accuracy_rate) || 0);
  return { big: `${acc}%`, good: acc >= 50 };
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

function ExpertRow({ f }) {
  const h = headline(f);
  const total = Number(f.total_predictions) || 0;
  const right = Number(f.correct_predictions) || 0;
  return (
    <Link
      to={f.slug ? `/analyst/${f.slug}` : `/forecaster/${f.id}`}
      className="flex items-center gap-3 py-3.5 px-1 border-b border-border last:border-b-0 hover:bg-surface-2/60 transition-colors min-h-[64px]"
    >
      <span className="w-6 text-right text-sm text-muted tabular-nums shrink-0">{f.rank}</span>
      <Avatar f={f} />
      <div className="flex-1 min-w-0">
        <div className="text-[15px] font-semibold text-text-primary truncate">{f.name}</div>
        <div className="text-[13px] text-text-secondary truncate">
          {total > 0 ? `Right ${right} of ${total}` : (f.firm || '')}
        </div>
      </div>
      <div className="text-right shrink-0">
        <div className={`text-xl font-semibold tabular-nums ${h.good ? 'text-positive' : 'text-negative'}`}>{h.big}</div>
      </div>
    </Link>
  );
}

function FilterSheet({ source, sector, onApply, onClose }) {
  const [src, setSrc] = useState(source);
  const [sec, setSec] = useState(sector);
  return (
    <div className="fixed inset-0 z-[70] bg-bg/80 backdrop-blur-sm flex items-end sm:items-center justify-center" onClick={onClose}>
      <div
        role="dialog"
        aria-label="Filter experts"
        className="w-full sm:max-w-md bg-surface border border-border rounded-t-2xl sm:rounded-2xl p-5 pb-[calc(20px+env(safe-area-inset-bottom,0px))]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-semibold">Filter</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="w-11 h-11 flex items-center justify-center text-muted"><X className="w-5 h-5" /></button>
        </div>
        <div className="text-sm font-medium text-text-secondary mb-2">Who</div>
        <div className="flex flex-wrap gap-2 mb-5">
          {SOURCES.map(s => (
            <button key={s.key} type="button" onClick={() => setSrc(s.key)}
              className={`px-4 min-h-[44px] rounded-full text-sm font-medium border transition-colors ${src === s.key ? 'bg-accent/15 text-accent border-accent/40' : 'bg-surface-2 text-text-secondary border-border'}`}>
              {s.label}
            </button>
          ))}
        </div>
        <label htmlFor="sector-filter" className="block text-sm font-medium text-text-secondary mb-2">Sector</label>
        <select id="sector-filter" value={sec} onChange={(e) => setSec(e.target.value)}
          className="w-full min-h-[48px] bg-surface-2 border border-border rounded-xl px-3 text-base text-text-primary mb-6">
          {SECTORS.map(s => <option key={s} value={s}>{s === 'All' ? 'All sectors' : s}</option>)}
        </select>
        <div className="flex gap-2">
          <button type="button" onClick={() => onApply('all', 'All')} className="flex-1 min-h-[48px] rounded-xl border border-border text-sm font-medium text-text-secondary">Clear</button>
          <button type="button" onClick={() => onApply(src, sec)} className="flex-1 min-h-[48px] rounded-xl btn-primary text-sm font-semibold">Show experts</button>
        </div>
      </div>
    </div>
  );
}

export default function ExpertsSimple() {
  useSEO({
    title: 'Best experts | Eidolum',
    description: 'Which stock experts beat the market? Every call checked against real prices.',
  });
  const [searchParams, setSearchParams] = useSearchParams();
  const source = searchParams.get('source') || 'all';
  const sector = searchParams.get('sector') || 'All';
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [filterOpen, setFilterOpen] = useState(false);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setFailed(false);
    const params = {};
    if (source !== 'all') params.source = source;
    if (sector !== 'All') params.sector = sector;
    getLeaderboard(params)
      .then(r => { if (alive) setRows(Array.isArray(r) ? r : []); })
      .catch(() => { if (alive) { setRows([]); setFailed(true); } })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [source, sector]);

  function apply(src, sec) {
    const next = {};
    if (src !== 'all') next.source = src;
    if (sec !== 'All') next.sector = sec;
    setSearchParams(next, { replace: true });
    setFilterOpen(false);
  }

  const byAlpha = rows[0]?.ranked_by === 'alpha';
  const activeFilters = [
    source !== 'all' ? SOURCES.find(s => s.key === source)?.label : null,
    sector !== 'All' ? sector : null,
  ].filter(Boolean);

  return (
    <div>
      <div className="max-w-2xl mx-auto px-4 sm:px-6 pt-6 sm:pt-10 pb-8">
        <div className="flex items-start justify-between gap-3 mb-2">
          <h1 className="headline-serif text-3xl sm:text-4xl text-text-primary leading-tight">Best experts</h1>
          <button type="button" onClick={() => setFilterOpen(true)}
            className="inline-flex items-center gap-1.5 min-h-[44px] px-4 rounded-full border border-border bg-surface text-sm font-medium text-text-primary shrink-0">
            <SlidersHorizontal className="w-4 h-4" /> Filter{activeFilters.length ? ` (${activeFilters.length})` : ''}
          </button>
        </div>
        <p className="text-sm sm:text-[15px] text-text-secondary mb-1">
          {byAlpha || loading
            ? 'Ranked by how much their picks beat the S&P 500, 3 months after each call.'
            : 'Ranked by how many of their calls came true.'}
        </p>
        {activeFilters.length > 0 && (
          <p className="text-sm text-accent mb-1">Showing: {activeFilters.join(' · ')}</p>
        )}

        {!loading && !failed && rows.length > 0 && (
          <div className="flex justify-end text-xs text-muted mt-5 pb-1 pr-1">{byAlpha ? 'vs S&P 500' : 'calls right'}</div>
        )}
        <div className={`border-t border-border ${loading || failed || rows.length === 0 ? 'mt-5' : ''}`}>
          {loading ? (
            <div className="py-16 text-center text-sm text-muted">Loading experts...</div>
          ) : failed ? (
            <div className="py-16 text-center text-sm text-muted">Couldn't load the ranking. Try again in a minute.</div>
          ) : rows.length === 0 ? (
            <div className="py-16 text-center text-sm text-muted">
              Nobody here has enough checked calls yet.
              {activeFilters.length > 0 && <> <button type="button" onClick={() => apply('all', 'All')} className="text-accent font-medium">Show everyone</button></>}
            </div>
          ) : (
            rows.map(f => <ExpertRow key={f.id} f={f} />)
          )}
        </div>

        <p className="text-xs text-muted mt-4 leading-relaxed">
          Experts with fewer than {MIN_CALLS} checked calls aren't ranked yet.{' '}
          <Link to="/how-it-works" className="text-accent">How we check calls</Link>
        </p>
      </div>
      {filterOpen && <FilterSheet source={source} sector={sector} onApply={apply} onClose={() => setFilterOpen(false)} />}
      <Footer />
    </div>
  );
}
