import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { getSimpleTicker } from '../api';
import useSEO from '../hooks/useSEO';
import Footer from '../components/Footer';
import LoadingSpinner from '../components/LoadingSpinner';
import { Direction, ExpertAvatar, expertHref, money, signedPct } from '../components/simple/SimpleBits';

// Simple-mode stock page: one sentence ("Top experts say ↑ Up, 7 of 9"),
// then who says what, best expert first. The full page stays one tap away
// (?details=1). Definitions live in backend/routers/simple_views.py.

function fmtDate(d) {
  if (!d) return '';
  const dt = new Date(d);
  if (Number.isNaN(dt.getTime())) return '';
  return dt.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

function Verdict({ data }) {
  const total = data.up + data.down;
  if (!data.verdict) {
    return (
      <div className="rounded-2xl bg-surface-2 border border-border p-5">
        <div className="text-[17px] font-semibold text-text-secondary">No top expert has a call on {data.ticker} right now</div>
        <p className="mt-1 text-[14px] text-text-secondary">We only count experts whose picks beat the S&amp;P 500, and only calls from the last 6 months.</p>
      </div>
    );
  }
  if (data.verdict === 'split') {
    return (
      <div className="rounded-2xl bg-surface border border-border p-5">
        <div className="text-[15px] text-text-secondary">Top experts are split</div>
        <div className="mt-1 text-[28px] font-bold text-text-primary">
          <span className="text-positive">↑ {data.up}</span>
          <span className="text-muted mx-2">/</span>
          <span className="text-negative">↓ {data.down}</span>
        </div>
        <p className="mt-1 text-[14px] text-text-secondary">No clear answer: neither side has two thirds of the {total} top experts.</p>
      </div>
    );
  }
  const agree = data.verdict === 'up' ? data.up : data.down;
  const target = money(data.avg_target);
  return (
    <div className="rounded-2xl bg-surface border border-border p-5">
      <div className="text-[15px] text-text-secondary">Top experts say</div>
      <div className="mt-1 text-[32px] leading-tight"><Direction dir={data.verdict} /></div>
      <p className="mt-1 text-[15px] text-text-primary">
        {agree} of {total} top experts{target ? <>, average target <span className="font-semibold">{target}</span></> : null}.
      </p>
      <p className="mt-1 text-[13px] text-text-secondary">Calls from the last 6 months by experts whose picks beat the S&amp;P 500.</p>
    </div>
  );
}

function CallRow({ c }) {
  const target = money(c.target_price);
  return (
    <Link to={expertHref(c.expert)} className="flex items-center gap-3 py-3.5 border-b border-border last:border-b-0 hover:bg-surface-2/60 transition-colors min-h-[64px]">
      <ExpertAvatar expert={c.expert} />
      <div className="flex-1 min-w-0">
        <div className="text-[15px] font-semibold text-text-primary truncate">{c.expert.name}</div>
        <div className="text-[13px] text-text-secondary truncate">
          {c.expert.alpha != null ? `${signedPct(c.expert.alpha)} vs S&P` : ''}{c.date ? ` · ${fmtDate(c.date)}` : ''}
        </div>
      </div>
      <div className="text-right shrink-0 text-[15px]">
        <Direction dir={c.direction} />{target ? <span className="text-text-secondary"> to {target}</span> : null}
      </div>
    </Link>
  );
}

export default function StockSimple() {
  const { ticker: raw } = useParams();
  const ticker = (raw || '').toUpperCase();
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);

  useSEO({
    title: `${ticker}: what the best experts say | Eidolum`,
    description: `Do the stock experts who actually beat the market say ${ticker} goes up or down?`,
  });

  useEffect(() => {
    let alive = true;
    setData(null);
    setFailed(false);
    getSimpleTicker(ticker)
      .then(r => { if (alive) setData(r); })
      .catch(() => { if (alive) setFailed(true); });
    return () => { alive = false; };
  }, [ticker]);

  return (
    <div>
      <div className="max-w-2xl lg:max-w-5xl mx-auto px-4 sm:px-6 pt-6 lg:pt-12 pb-16">
        <h1 className="text-[28px] font-bold text-text-primary">{ticker}</h1>
        {data?.company_name && <div className="text-[15px] text-text-secondary">{data.company_name}</div>}

        {/* Desktop: verdict beside the list. Phone: stacked. */}
        <div className="lg:grid lg:grid-cols-2 lg:gap-12 lg:items-start">
        <div className="mt-5">
          {failed ? (
            <p className="text-[15px] text-text-secondary">Couldn&apos;t load this stock. Try again in a minute.</p>
          ) : !data ? (
            <div className="py-10 flex justify-center"><LoadingSpinner /></div>
          ) : (
            <Verdict data={data} />
          )}
        </div>

        {data?.calls?.length > 0 && (
          <section className="mt-8 lg:mt-5">
            <h2 className="text-[17px] font-semibold text-text-primary">Who says what</h2>
            <div className="mt-3 border-t border-border">
              {data.calls.map(c => <CallRow key={c.expert.id} c={c} />)}
            </div>
          </section>
        )}
        </div>

        <div className="mt-8 flex flex-wrap gap-x-6">
          <Link to={`/asset/${ticker}?details=1`} className="text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">Every call and the price chart</Link>
          <Link to="/how-it-works" className="text-[15px] text-text-secondary min-h-[44px] leading-[44px]">How we check calls</Link>
        </div>
      </div>
      <Footer />
    </div>
  );
}
