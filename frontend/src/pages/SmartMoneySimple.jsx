import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { SlidersHorizontal, X } from 'lucide-react';
import { getSmartMoney } from '../api';
import { SECTOR_OPTIONS } from '../constants/sectors';
import useSEO from '../hooks/useSEO';
import Footer from '../components/Footer';
import LoadingSpinner from '../components/LoadingSpinner';
import TickerLogo from '../components/TickerLogo';
import { money } from '../components/simple/SimpleBits';

// Simple-mode Top Calls (2026-12): the old Top Calls page in plain words.
// Stocks the most accurate analysts are betting on right now, up or down,
// with the same sector / minimum-analysts / sort controls behind one
// Filter button. The old page stays at ?details=1.

const MIN_OPTIONS = [2, 3, 5];
const SORTS = [
  { key: 'analysts_count', label: 'Most analysts' },
  { key: 'upside', label: 'Biggest expected move' },
  { key: 'sector', label: 'By sector' },
];
const PAGE = 25;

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

function FilterSheet({ value, onApply, onClose }) {
  const [v, setV] = useState(value);
  return (
    <div className="fixed inset-0 z-[70] bg-bg/80 backdrop-blur-sm flex items-end sm:items-center justify-center" onClick={onClose}>
      <div role="dialog" aria-label="Filter top calls"
        className="w-full sm:max-w-md bg-surface border border-border rounded-t-2xl sm:rounded-2xl p-5 pb-[calc(20px+env(safe-area-inset-bottom,0px))]"
        onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-semibold">Filter</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="w-11 h-11 flex items-center justify-center text-muted"><X className="w-5 h-5" /></button>
        </div>
        <div className="text-sm font-medium text-text-secondary mb-2">At least this many top analysts</div>
        <Pills options={MIN_OPTIONS.map(n => ({ key: n, label: `${n} or more` }))} value={v.min} onChange={x => setV({ ...v, min: x })} />
        <div className="text-sm font-medium text-text-secondary mb-2">Sort by</div>
        <Pills options={SORTS} value={v.sort} onChange={x => setV({ ...v, sort: x })} />
        <label htmlFor="tc-sector" className="block text-sm font-medium text-text-secondary mb-2">Sector</label>
        <select id="tc-sector" value={v.sector} onChange={e => setV({ ...v, sector: e.target.value })}
          className="w-full min-h-[48px] bg-surface-2 border border-border rounded-xl px-3 text-base text-text-primary mb-6">
          <option value="All">All sectors</option>
          {SECTOR_OPTIONS.map(s => <option key={s} value={s}>{s}</option>)}
        </select>
        <div className="flex gap-2">
          <button type="button" onClick={() => onApply({ min: 2, sort: 'analysts_count', sector: 'All' })} className="flex-1 min-h-[48px] rounded-xl border border-border text-sm font-medium text-text-secondary">Clear</button>
          <button type="button" onClick={() => onApply(v)} className="flex-1 min-h-[48px] rounded-xl btn-primary text-sm font-semibold">Show calls</button>
        </div>
      </div>
    </div>
  );
}

function Row({ item, up }) {
  const names = item.analysts || [];
  const move = item.upside_pct;
  return (
    <li className="py-4 border-b border-border last:border-b-0">
      <Link to={`/asset/${item.ticker}`} className="flex items-center gap-3">
        <TickerLogo ticker={item.ticker} logoUrl={item.logo_url} size={32} className="shrink-0" />
        <div className="flex-1 min-w-0">
          <div className="text-[15px] text-text-primary truncate">
            <span className="font-semibold">{item.ticker}</span>
            {item.company_name ? <span className="text-text-secondary"> · {item.company_name}</span> : null}
          </div>
          <div className="text-[13px] text-text-secondary truncate">
            {money(item.current_price) ? `Now ${money(item.current_price)}` : ''}
            {money(item.avg_target) ? `${money(item.current_price) ? ' · ' : ''}average target ${money(item.avg_target)}` : ''}
          </div>
        </div>
        <div className="text-right shrink-0">
          <div className={`text-lg font-semibold ${up ? 'text-positive' : 'text-negative'}`}>{up ? '↑' : '↓'} {item.analyst_count}</div>
          {move != null && <div className="text-[12px] text-text-secondary">{move >= 0 ? '+' : '−'}{Math.abs(move)}% expected</div>}
        </div>
      </Link>
      {names.length > 0 && (
        <div className="mt-2 text-[13px] text-text-secondary">
          {names.slice(0, 3).map((a, i) => (
            <span key={a.id}>
              {i > 0 ? ', ' : ''}
              <Link to={`/forecaster/${a.id}`} className="text-text-primary font-medium">{a.name}</Link>
              <span className="text-muted"> ({Math.round(a.accuracy)}% right)</span>
            </span>
          ))}
          {names.length > 3 ? <span> and {names.length - 3} more</span> : null}
        </div>
      )}
    </li>
  );
}

export default function SmartMoneySimple() {
  useSEO({
    title: 'Top calls from the most accurate analysts | Eidolum',
    description: 'Which stocks the most accurate analysts say will go up or down right now.',
    url: 'https://www.eidolum.com/smart-money',
  });
  const [sp, setSp] = useSearchParams();
  const side = sp.get('side') === 'down' ? 'down' : 'up';
  const f = { min: Number(sp.get('min')) || 2, sort: sp.get('sort') || 'analysts_count', sector: sp.get('sector') || 'All' };
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(false);
  const [shown, setShown] = useState(PAGE);

  useEffect(() => {
    setData(null); setShown(PAGE);
    const params = { min_analysts: f.min, sort: f.sort };
    if (f.sector !== 'All') params.sector = f.sector;
    getSmartMoney(params).then(d => setData(d || {})).catch(() => setData({}));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [f.min, f.sort, f.sector]);

  function write(nextSide, nf) {
    const n = {};
    if (nextSide === 'down') n.side = 'down';
    if (nf.min !== 2) n.min = String(nf.min);
    if (nf.sort !== 'analysts_count') n.sort = nf.sort;
    if (nf.sector !== 'All') n.sector = nf.sector;
    setSp(n, { replace: true });
  }

  const items = data ? ((side === 'up' ? data.bullish : data.bearish) || []) : [];
  const active = (f.min !== 2) + (f.sort !== 'analysts_count') + (f.sector !== 'All');

  return (
    <div>
      <div className="max-w-2xl lg:max-w-3xl mx-auto px-4 sm:px-6 pt-6 sm:pt-10 pb-10">
        <div className="flex items-start justify-between gap-3">
          <h1 className="headline-serif text-3xl sm:text-4xl text-text-primary leading-tight">Top calls</h1>
          <button type="button" onClick={() => setOpen(true)}
            className="inline-flex items-center gap-1.5 min-h-[44px] px-4 rounded-full border border-border bg-surface text-sm font-medium text-text-primary shrink-0">
            <SlidersHorizontal className="w-4 h-4" /> Filter{active ? ` (${active})` : ''}
          </button>
        </div>
        <p className="mt-2 text-[15px] text-text-secondary">What the most accurate analysts are betting on right now.</p>

        <div role="tablist" className="inline-flex p-1 rounded-full bg-surface-2 border border-border mt-4">
          {[{ k: 'up', l: '↑ Betting up' }, { k: 'down', l: '↓ Betting down' }].map(t => (
            <button key={t.k} role="tab" aria-selected={side === t.k} type="button" onClick={() => write(t.k, f)}
              className={`px-4 min-h-[40px] rounded-full text-sm font-medium transition-colors ${side === t.k ? 'bg-surface text-text-primary shadow-sm' : 'text-text-secondary'}`}>
              {t.l}
            </button>
          ))}
        </div>

        {data === null ? (
          <div className="py-16 flex justify-center"><LoadingSpinner /></div>
        ) : items.length === 0 ? (
          <p className="py-12 text-[15px] text-text-secondary">No stocks match. Try fewer analysts or another sector.</p>
        ) : (
          <>
            <div className="flex justify-end text-xs text-muted mt-5 pb-1">top analysts</div>
            <ul className="border-t border-border">
              {items.slice(0, shown).map(it => <Row key={it.ticker} item={it} up={side === 'up'} />)}
            </ul>
            {items.length > shown && (
              <button type="button" onClick={() => setShown(shown + PAGE)}
                className="mt-5 min-h-[44px] px-6 rounded-xl border border-border bg-surface-2 text-sm font-medium text-text-secondary">
                Show more ({items.length - shown} left)
              </button>
            )}
          </>
        )}
        <p className="mt-6 text-xs text-muted">Only open calls from analysts who were right 60% of the time or more, over 35+ checked calls. Not investment advice.</p>
      </div>
      {open && <FilterSheet value={f} onApply={nf => { write(side, nf); setOpen(false); }} onClose={() => setOpen(false)} />}
      <Footer />
    </div>
  );
}
