import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ExternalLink, Play } from 'lucide-react';
import { getForecaster, getForecasterSectors, getForecasterImpliedPortfolio } from '../../api';
import { sourceLabel } from './SimpleBits';

// The parts of the old expert page, restyled for simple mode (2026-12):
// every call with where it was said (video, post, report), where the expert
// is good (sectors), up vs down calls, and what they say they own.

const PAGE = 20;

const FILTERS = [
  { key: 'all', label: 'All' },
  { key: 'pending', label: 'Open' },
  { key: 'correct', label: 'Right' },
  { key: 'incorrect', label: 'Wrong' },
];

function fmtDate(d) {
  if (!d) return '';
  const dt = new Date(d);
  return Number.isNaN(dt.getTime()) ? '' : dt.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

function Dir({ dir }) {
  if (dir === 'bullish') return <span className="text-positive font-semibold whitespace-nowrap">↑ Up</span>;
  if (dir === 'bearish') return <span className="text-negative font-semibold whitespace-nowrap">↓ Down</span>;
  return <span className="text-text-secondary font-semibold whitespace-nowrap">→ Hold</span>;
}

function Outcome({ p }) {
  const o = p.outcome;
  const ret = p.actual_return != null && o !== 'pending'
    ? <span className="text-text-secondary"> · {p.actual_return >= 0 ? '+' : '−'}{Math.abs(Number(p.actual_return)).toFixed(0).replace(/^-0$/, "0")}%</span>
    : null;
  if (o === 'hit' || o === 'correct') return <span className="text-positive font-semibold whitespace-nowrap">✓ Right{ret}</span>;
  if (o === 'miss' || o === 'incorrect') return <span className="text-negative font-semibold whitespace-nowrap">✗ Wrong{ret}</span>;
  if (o === 'near') return <span className="text-text-secondary font-semibold whitespace-nowrap">≈ Close{ret}</span>;
  return <span className="text-muted whitespace-nowrap">Open</span>;
}

// Where the call was said, with a link to it when we have one.
export function SourceLine({ p }) {
  const label = sourceLabel(p);
  const quote = p.source_verbatim_quote || p.exact_quote;
  const isVideo = (p.source_type || '').toLowerCase() === 'youtube' || /youtube\.com|youtu\.be/.test(p.source_url || '');
  const href = p.timestamp_url || p.source_url || p.archive_url;
  const linkText = isVideo
    ? (p.timestamp_display ? `Watch at ${p.timestamp_display}` : 'Watch the video')
    : label === 'X' ? 'See the post' : 'See the source';
  return (
    <div className="mt-1.5 text-[13px] text-text-secondary">
      {quote && <p className="italic text-text-primary line-clamp-2 mb-1">“{quote}”</p>}
      <span>{label}</span>
      {href && (
        <>
          <span> · </span>
          <a href={href} target="_blank" rel="noopener noreferrer" onClick={e => e.stopPropagation()}
            className="inline-flex items-center gap-1 text-accent font-medium">
            {isVideo ? <Play className="w-3 h-3" /> : <ExternalLink className="w-3 h-3" />}{linkText}
          </a>
        </>
      )}
    </div>
  );
}

function CallItem({ p }) {
  return (
    <li className="py-3.5 border-b border-border last:border-b-0">
      <div className="flex items-start justify-between gap-3">
        <Link to={`/prediction/${p.id}`} className="min-w-0">
          <div className="text-[15px] text-text-primary">
            <span className="font-semibold">{p.ticker}</span>
            {p.company_name ? <span className="text-text-secondary"> · {p.company_name}</span> : null}
          </div>
          <div className="text-[13px] text-muted">{fmtDate(p.prediction_date)}</div>
        </Link>
        <div className="text-right text-sm shrink-0">
          <div><Dir dir={p.direction} />{p.target_price ? <span className="text-text-secondary"> to ${Number(p.target_price).toLocaleString()}</span> : null}</div>
          <div className="text-xs mt-0.5"><Outcome p={p} /></div>
        </div>
      </div>
      <SourceLine p={p} />
    </li>
  );
}

export function EveryCall({ expertId, first, total }) {
  const [filter, setFilter] = useState('all');
  const [items, setItems] = useState(null);
  const [page, setPage] = useState(1);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    setItems(null); setPage(1);
    const params = { limit: PAGE, page: 1, ...(filter !== 'all' ? { filter } : {}) };
    getForecaster(expertId, params)
      .then(d => { if (!alive) return; const list = d.predictions || []; setItems(list); setMore(list.length === PAGE); })
      .catch(() => { if (alive) { setItems([]); setMore(false); } });
    return () => { alive = false; };
  }, [expertId, filter]);

  function loadMore() {
    setBusy(true);
    const next = page + 1;
    getForecaster(expertId, { limit: PAGE, page: next, ...(filter !== 'all' ? { filter } : {}) })
      .then(d => { const list = d.predictions || []; setItems(prev => [...(prev || []), ...list]); setPage(next); setMore(list.length === PAGE); })
      .catch(() => setMore(false))
      .finally(() => setBusy(false));
  }

  return (
    <section className="mt-10">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-[17px] font-semibold text-text-primary">Every call {first} made</h2>
        {total > 0 && <span className="text-[13px] text-muted">{total.toLocaleString()} calls tracked</span>}
      </div>
      <p className="mt-1 text-[13px] text-text-secondary">Each call with the day it was made and where {first} said it.</p>
      <div className="flex gap-2 mt-3 overflow-x-auto">
        {FILTERS.map(f => (
          <button key={f.key} type="button" onClick={() => setFilter(f.key)}
            className={`px-4 min-h-[40px] rounded-full text-sm font-medium border shrink-0 transition-colors ${filter === f.key ? 'bg-accent/15 text-accent border-accent/40' : 'bg-surface-2 text-text-secondary border-border'}`}>
            {f.label}
          </button>
        ))}
      </div>
      <ul className="mt-3 border-t border-border">
        {items === null
          ? <li className="py-8 text-center text-sm text-muted">Loading calls...</li>
          : items.length === 0
            ? <li className="py-6 text-sm text-muted">No calls here.</li>
            : items.map(p => <CallItem key={p.id} p={p} />)}
      </ul>
      {more && (
        <button type="button" onClick={loadMore} disabled={busy}
          className="mt-4 w-full sm:w-auto min-h-[44px] px-6 rounded-xl border border-border bg-surface-2 text-sm font-medium text-text-secondary disabled:opacity-50">
          {busy ? 'Loading...' : 'Show more calls'}
        </button>
      )}
    </section>
  );
}

export function WhereGood({ expertId, first }) {
  const [d, setD] = useState(null);
  useEffect(() => {
    let alive = true;
    getForecasterSectors(expertId).then(r => { if (alive) setD(r || {}); }).catch(() => { if (alive) setD({}); });
    return () => { alive = false; };
  }, [expertId]);
  if (!d) return null;
  const sectors = (d.sector_strengths || []).filter(s => (s.scored || 0) > 0).slice(0, 6);
  const c = d.prediction_counts || {};
  const up = c.bullish || 0, down = c.bearish || 0;
  if (!sectors.length && !(up + down)) return null;
  return (
    <section className="mt-10">
      {sectors.length > 0 && (
        <>
          <h2 className="text-[17px] font-semibold text-text-primary">Where {first} is right most</h2>
          <p className="mt-1 text-[13px] text-text-secondary">Share of checked calls that came true, by sector.</p>
          <ul className="mt-3 border-t border-border">
            {sectors.map(s => (
              <li key={s.sector} className="py-3 border-b border-border last:border-b-0">
                <div className="flex justify-between text-[15px]">
                  <span className="text-text-primary">{s.sector}</span>
                  <span className="tabular-nums text-text-primary font-semibold">{Math.round(s.accuracy || 0)}%</span>
                </div>
                <div className="mt-1.5 h-1.5 rounded-full bg-surface-2 overflow-hidden" aria-hidden="true">
                  <div className="h-full bg-accent" style={{ width: `${Math.min(100, Math.max(0, s.accuracy || 0))}%` }} />
                </div>
                <div className="mt-1 text-xs text-muted">{s.scored} checked call{s.scored === 1 ? '' : 's'}</div>
              </li>
            ))}
          </ul>
        </>
      )}
      {up + down > 0 && (
        <p className="mt-5 text-[15px] text-text-secondary">
          {first} said <span className="text-positive font-semibold">↑ up {up.toLocaleString()} times</span> and <span className="text-negative font-semibold">↓ down {down.toLocaleString()} times</span>.
        </p>
      )}
    </section>
  );
}

export function SaysTheyOwn({ expertId, first }) {
  const [d, setD] = useState(null);
  useEffect(() => {
    let alive = true;
    getForecasterImpliedPortfolio(expertId).then(r => { if (alive) setD(r || {}); }).catch(() => { if (alive) setD({}); });
    return () => { alive = false; };
  }, [expertId]);
  const open = (d?.positions || []).filter(p => p.is_open);
  if (!open.length) return null;
  return (
    <section className="mt-10">
      <h2 className="text-[17px] font-semibold text-text-primary">What {first} says they own</h2>
      <p className="mt-1 text-[13px] text-text-secondary">From trades {first} mentioned, like “I bought AMD today”.</p>
      <ul className="mt-3 border-t border-border">
        {open.slice(0, 10).map(p => (
          <li key={p.ticker} className="py-3 border-b border-border last:border-b-0 flex justify-between gap-3">
            <Link to={`/asset/${p.ticker}`} className="text-[15px] font-semibold text-text-primary">{p.ticker}</Link>
            <span className="text-[13px] text-text-secondary text-right">
              {Number(p.net_direction) < 0 ? 'Sold it' : 'Bought it'} · {p.disclosure_count} mention{p.disclosure_count === 1 ? '' : 's'}
              {p.last_disclosed_at ? ` · last ${fmtDate(p.last_disclosed_at)}` : ''}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
