import { wp } from '../constants/plainWords';
import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Search, SlidersHorizontal, X } from 'lucide-react';
import { getAllConsensus, getSimpleStocks, getThemes } from '../api';
import useSEO from '../hooks/useSEO';
import Footer from '../components/Footer';
import LoadingSpinner from '../components/LoadingSpinner';
import TickerLogo from '../components/TickerLogo';
import { Direction } from '../components/simple/SimpleBits';

// Simple-mode Consensus (2026-12): the old Consensus page in plain words.
// Every stock with what all tracked analysts say (one up/down bar), plus a
// line with what the best experts say when they have calls on it. Same
// tabs (all / split / strong), sector, product and sort as the old page,
// tucked behind one Filter button. The old page stays at ?details=1.

const SECTORS = ['All', 'Technology', 'Healthcare', 'Financial Services', 'Energy',
  'Consumer Cyclical', 'Consumer Defensive', 'Industrials', 'Communication Services',
  'Real Estate', 'Utilities', 'Basic Materials', 'Crypto'];

const SORTS = [
  { key: 'count', label: 'Most calls' },
  { key: 'bullish', label: 'Most say up' },
  { key: 'bearish', label: 'Most say down' },
  { key: 'divided', label: 'Most split' },
];

const TABS = [
  { key: 'all', label: 'All' },
  { key: 'best', label: 'Best experts' },
  { key: 'divided', label: 'Split' },
  { key: 'strong', label: 'Agree' },
];

const TAB_NOTE = {
  all: 'What all the analysts, YouTubers and people on X we track say about each stock.',
  best: 'Stocks where two thirds or more of the best experts made the same call in the last 6 months.',
  divided: 'Analysts can’t agree: between 40% and 60% say up.',
  strong: 'Analysts mostly agree: 80% or more say the same thing.',
};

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

function FilterSheet({ value, themes, onApply, onClose }) {
  const [v, setV] = useState(value);
  return (
    <div className="fixed inset-0 z-[70] bg-bg/80 backdrop-blur-sm flex items-end sm:items-center justify-center" onClick={onClose}>
      <div role="dialog" aria-label="Filter stocks"
        className="w-full sm:max-w-md max-h-[88vh] overflow-y-auto bg-surface border border-border rounded-t-2xl sm:rounded-2xl p-5 pb-[calc(20px+env(safe-area-inset-bottom,0px))]"
        onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-semibold">Filter</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="w-11 h-11 flex items-center justify-center text-muted"><X className="w-5 h-5" /></button>
        </div>
        <div className="text-sm font-medium text-text-secondary mb-2">Sort by</div>
        <Pills options={SORTS} value={v.sort} onChange={x => setV({ ...v, sort: x })} />
        <label htmlFor="c-sector" className="block text-sm font-medium text-text-secondary mb-2">Sector</label>
        <select id="c-sector" value={v.sector} onChange={e => setV({ ...v, sector: e.target.value })}
          className="w-full min-h-[48px] bg-surface-2 border border-border rounded-xl px-3 text-base text-text-primary mb-5">
          {SECTORS.map(s => <option key={s} value={s}>{s === 'All' ? 'All sectors' : s}</option>)}
        </select>
        {themes.length > 0 && (
          <>
            <label htmlFor="c-theme" className="block text-sm font-medium text-text-secondary mb-2">Product</label>
            <select id="c-theme" value={v.theme} onChange={e => setV({ ...v, theme: e.target.value })}
              className="w-full min-h-[48px] bg-surface-2 border border-border rounded-xl px-3 text-base text-text-primary mb-5">
              <option value="">All products</option>
              {themes.map(t => <option key={t.slug} value={t.slug}>{t.name}</option>)}
            </select>
          </>
        )}
        <div className="flex gap-2 mt-1">
          <button type="button" onClick={() => onApply({ sort: 'count', sector: 'All', theme: '' })} className="flex-1 min-h-[48px] rounded-xl border border-border text-sm font-medium text-text-secondary">Clear</button>
          <button type="button" onClick={() => onApply(v)} className="flex-1 min-h-[48px] rounded-xl btn-primary text-sm font-semibold">Show stocks</button>
        </div>
      </div>
    </div>
  );
}

function StockRow({ c, best }) {
  const up = Number(c.bullish_count) || 0;
  const down = Number(c.bearish_count) || 0;
  const total = up + down;
  const pct = total ? Math.round((100 * up) / total) : null;
  return (
    <Link to={`/asset/${c.ticker}`} className="block py-3.5 border-b border-border hover:bg-surface-2/60 transition-colors">
      <div className="flex items-center gap-3">
        <TickerLogo ticker={c.ticker} logoUrl={c.logo_url} size={28} className="shrink-0" />
        <div className="flex-1 min-w-0">
          <div className="text-[15px] text-text-primary truncate">
            <span className="font-semibold">{c.ticker}</span>
            {c.company_name ? <span className="text-text-secondary"> · {c.company_name}</span> : null}
          </div>
        </div>
        <span className="text-[13px] text-muted shrink-0">{(c.total_predictions || total).toLocaleString()} calls</span>
      </div>
      {pct != null && (
        <>
          <div className="mt-2 flex h-1.5 rounded-full overflow-hidden bg-negative/70" aria-hidden="true">
            <div className="bg-positive" style={{ width: `${wp(pct)}%` }} />
          </div>
          <div className="mt-1 flex justify-between text-[12px]">
            <span className="text-positive">↑ {wp(pct)}% say up</span>
            <span className="text-negative">↓ {100 - pct}% say down</span>
          </div>
        </>
      )}
      {best && (best.verdict === 'up' || best.verdict === 'down') && (
        <div className="mt-1.5 text-[13px] text-text-secondary">
          Best experts: <Direction dir={best.verdict} />, {best.verdict === 'up' ? best.up : best.down} of {best.total}
        </div>
      )}
      {best && best.verdict === 'split' && (
        <div className="mt-1.5 text-[13px] text-text-secondary">Best experts are split: ↑ {best.up} / ↓ {best.down}</div>
      )}
      {c.top_caller && (
        <div className="mt-1 text-[12px] text-muted truncate">Most right here: {c.top_caller}{c.top_caller_accuracy ? ` (${Math.round(c.top_caller_accuracy)}%)` : ''}</div>
      )}
    </Link>
  );
}

// Rows for stocks the best experts cover but the all-analysts list lacks.
function bestOnlyRow(b) {
  const ev = b.everyone || {};
  return { ticker: b.ticker, company_name: b.company_name, bullish_count: ev.up || 0, bearish_count: ev.down || 0, total_predictions: ev.total || b.total };
}

export default function ConsensusSimple() {
  useSEO({
    title: 'Consensus: what analysts say about every stock | Eidolum',
    description: 'Up or down? What the analysts we track, and the best of them, say about every stock.',
    url: 'https://www.eidolum.com/consensus',
  });
  const [sp, setSp] = useSearchParams();
  const tab = sp.get('tab') || 'all';
  const f = { sort: sp.get('sort') || 'count', sector: sp.get('sector') || 'All', theme: sp.get('theme') || '' };
  const [data, setData] = useState(null);
  const [best, setBest] = useState(null);
  const [themes, setThemes] = useState([]);
  const [q, setQ] = useState('');
  const [open, setOpen] = useState(false);
  const [limit, setLimit] = useState(60);

  useEffect(() => {
    getThemes().then(t => setThemes(Array.isArray(t) ? t : [])).catch(() => setThemes([]));
    getSimpleStocks().then(r => setBest(r?.stocks || [])).catch(() => setBest([]));
  }, []);

  useEffect(() => {
    setData(null);
    const params = {};
    if (f.sector !== 'All') params.sector = f.sector;
    if (f.theme) params.theme = f.theme;
    if (f.sort !== 'count') params.sort = f.sort;
    getAllConsensus(params).then(r => setData(Array.isArray(r) ? r : [])).catch(() => setData([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [f.sector, f.theme, f.sort]);

  function write(nextTab, nf) {
    const n = {};
    if (nextTab !== 'all') n.tab = nextTab;
    if (nf.sort !== 'count') n.sort = nf.sort;
    if (nf.sector !== 'All') n.sector = nf.sector;
    if (nf.theme) n.theme = nf.theme;
    setSp(n, { replace: true });
    setLimit(60);
  }

  const bestBy = useMemo(() => Object.fromEntries((best || []).map(b => [b.ticker, b])), [best]);

  let rows = data || [];
  if (tab === 'best') {
    const agree = (best || []).filter(b => b.verdict === 'up' || b.verdict === 'down');
    const byT = Object.fromEntries(rows.map(c => [c.ticker, c]));
    rows = agree.map(b => byT[b.ticker] || bestOnlyRow(b));
  } else if (tab === 'divided') {
    rows = rows.filter(c => c.bullish_percentage >= 40 && c.bullish_percentage <= 60);
  } else if (tab === 'strong') {
    rows = rows.filter(c => c.bullish_percentage >= 80 || c.bullish_percentage <= 20);
  }
  if (q.trim()) {
    const s = q.trim().toLowerCase();
    rows = rows.filter(c => c.ticker.toLowerCase().includes(s) || (c.company_name || '').toLowerCase().includes(s));
  }
  const loading = data === null || (tab === 'best' && best === null);
  const activeCount = (f.sort !== 'count') + (f.sector !== 'All') + (f.theme ? 1 : 0);

  return (
    <div>
      <div className="max-w-2xl lg:max-w-5xl mx-auto px-4 sm:px-6 pt-6 sm:pt-10 pb-10">
        <div className="flex items-start justify-between gap-3">
          <h1 className="headline-serif text-3xl sm:text-4xl text-text-primary leading-tight">Consensus</h1>
          <button type="button" onClick={() => setOpen(true)}
            className="inline-flex items-center gap-1.5 min-h-[44px] px-4 rounded-full border border-border bg-surface text-sm font-medium text-text-primary shrink-0">
            <SlidersHorizontal className="w-4 h-4" /> Filter{activeCount ? ` (${activeCount})` : ''}
          </button>
        </div>

        <div className="mt-4 relative lg:max-w-md">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted" />
          <input type="search" value={q} onChange={e => setQ(e.target.value)} placeholder="Find a stock"
            className="w-full min-h-[48px] pl-9 pr-3 bg-surface border border-border rounded-xl text-base text-text-primary placeholder:text-muted focus:outline-none focus:border-accent/50" />
        </div>

        <div role="tablist" className="flex gap-1 p-1 rounded-full bg-surface-2 border border-border mt-4 w-fit max-w-full overflow-x-auto">
          {TABS.map(t => (
            <button key={t.key} role="tab" aria-selected={tab === t.key} type="button" onClick={() => write(t.key, f)}
              className={`px-4 min-h-[40px] rounded-full text-sm font-medium whitespace-nowrap transition-colors ${tab === t.key ? 'bg-surface text-text-primary shadow-sm' : 'text-text-secondary'}`}>
              {t.label}
            </button>
          ))}
        </div>
        <p className="mt-3 text-[13px] text-text-secondary">{TAB_NOTE[tab]}</p>
        {activeCount > 0 && (
          <p className="text-sm text-accent mt-1">
            Showing: {[f.sort !== 'count' ? SORTS.find(s => s.key === f.sort)?.label : null, f.sector !== 'All' ? f.sector : null, f.theme ? (themes.find(t => t.slug === f.theme)?.name || f.theme) : null].filter(Boolean).join(' · ')}
          </p>
        )}

        {loading ? (
          <div className="py-16 flex justify-center"><LoadingSpinner /></div>
        ) : rows.length === 0 ? (
          <p className="py-12 text-[15px] text-text-secondary">{q ? `Nothing on "${q}" yet.` : 'No stocks here right now. Try a wider filter.'}</p>
        ) : (
          <>
            <div className="mt-3 border-t border-border lg:grid lg:grid-cols-2 lg:gap-x-12">
              {rows.slice(0, limit).map(c => <StockRow key={c.ticker} c={c} best={bestBy[c.ticker]} />)}
            </div>
            {rows.length > limit && (
              <button type="button" onClick={() => setLimit(limit + 60)}
                className="mt-5 min-h-[44px] px-6 rounded-xl border border-border bg-surface-2 text-sm font-medium text-text-secondary">
                Show more stocks ({rows.length - limit} left)
              </button>
            )}
          </>
        )}
        <p className="mt-6 text-xs text-muted">A stock needs at least 5 calls to show here.</p>
      </div>
      {open && <FilterSheet value={f} themes={themes} onApply={nf => { write(tab, nf); setOpen(false); }} onClose={() => setOpen(false)} />}
      <Footer />
    </div>
  );
}
