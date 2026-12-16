import { wp } from '../constants/plainWords';
import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { getSimpleTicker, getTickerDetail } from '../api';
import StockChart from '../components/StockChart';
import StockPrice from '../components/StockPrice';
import TickerLogo from '../components/TickerLogo';
import TickerDiscussionSection from '../components/TickerDiscussionSection';
import { SourceLine } from '../components/simple/ExpertHistory';
import useSEO from '../hooks/useSEO';
import Footer from '../components/Footer';
import LoadingSpinner from '../components/LoadingSpinner';
import { Direction, ExpertAvatar, expertHref, money, signedPct, plainReturns } from '../components/simple/SimpleBits';

// Simple-mode stock page: one sentence ("Top experts say ↑ Up, 7 of 9"),
// then who says what, best expert first. Under it, everything the old stock
// page had, in plain words: what all analysts say, the price chart with the
// calls on it, every open call with where it was said, how right analysts
// have been on this stock, recently checked calls, and the discussion.
// Best-expert definitions live in backend/routers/simple_views.py.

function fmtDate(d) {
  if (!d) return '';
  const dt = new Date(d);
  if (Number.isNaN(dt.getTime())) return '';
  return dt.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

export function Verdict({ data }) {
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
          {(() => {
            const p = plainReturns(c.expert.avg_stock_return_13w, c.expert.avg_sp500_return_13w);
            if (p) return `Their picks ${signedPct(p.stock)}, S&P ${signedPct(p.sp)}`;
            return c.expert.alpha != null ? `${signedPct(c.expert.alpha)} vs S&P` : '';
          })()}{c.date ? ` · ${fmtDate(c.date)}` : ''}
        </div>
      </div>
      <div className="text-right shrink-0 text-[15px]">
        <Direction dir={c.direction} />{target ? <span className="text-text-secondary"> to {target}</span> : null}
      </div>
    </Link>
  );
}


function EveryoneLine({ cc }) {
  const up = Number(cc?.bullish_count) || 0;
  const down = Number(cc?.bearish_count) || 0;
  if (up + down === 0) return null;
  const pct = Math.round((100 * up) / (up + down));
  return (
    <div className="mt-4 px-1">
      <div className="flex justify-between text-[13px]">
        <span className="text-text-secondary">All analysts with an open call: <span className="font-semibold text-text-primary">{up + down}</span></span>
      </div>
      <div className="mt-1.5 flex h-1.5 rounded-full overflow-hidden bg-negative/70" aria-hidden="true">
        <div className="bg-positive" style={{ width: `${wp(pct)}%` }} />
      </div>
      <div className="mt-1 flex justify-between text-[12px]">
        <span className="text-positive">↑ {wp(pct)}% say up</span>
        <span className="text-negative">↓ {100 - pct}% say down</span>
      </div>
    </div>
  );
}

function AnyCall({ p }) {
  const f = p.forecaster || {};
  const target = money(p.target_price);
  const o = p.outcome;
  return (
    <li className="py-3.5 border-b border-border last:border-b-0">
      <div className="flex items-start justify-between gap-3">
        <Link to={f.id ? `/forecaster/${f.id}` : `/prediction/${p.id}`} className="min-w-0">
          <div className="text-[15px] font-semibold text-text-primary truncate">{f.name}</div>
          <div className="text-[13px] text-muted truncate">{f.firm ? `${f.firm} · ` : ''}{fmtDate(p.prediction_date)}</div>
        </Link>
        <div className="text-right text-[15px] shrink-0">
          <Direction dir={p.direction} />{target ? <span className="text-text-secondary"> to {target}</span> : null}
          {o && o !== 'pending' ? (
            <div className="text-xs mt-0.5">
              {o === 'hit' || o === 'correct' ? <span className="text-positive font-semibold">✓ Right</span>
                : o === 'near' ? <span className="text-text-secondary font-semibold">≈ Close</span>
                : <span className="text-negative font-semibold">✗ Wrong</span>}
              {p.actual_return != null && <span className="text-text-secondary"> · {signedPct(p.actual_return)}</span>}
            </div>
          ) : p.days_remaining != null ? (
            <div className="text-xs mt-0.5 text-muted">{p.days_remaining} days left</div>
          ) : null}
        </div>
      </div>
      <SourceLine p={p} />
    </li>
  );
}

function HowRight({ ticker, d }) {
  const h = d?.historical || {};
  const top = d?.stats?.top_forecaster;
  if (!(h.total_evaluated > 0)) return null;
  return (
    <div>
      <h2 className="text-[17px] font-semibold text-text-primary">How right analysts have been on {ticker}</h2>
      <div className="mt-3 border-t border-border pt-3">
        <p className="text-[15px] text-text-primary">
          <span className="text-2xl font-bold tabular-nums">{Math.round(h.accuracy)}%</span> of the last {h.total_evaluated.toLocaleString()} checked calls came true.
        </p>
        <ul className="mt-2 text-[14px] text-text-secondary space-y-1">
          {h.bullish_total > 0 && <li><span className="text-positive font-semibold">↑ Up calls:</span> right {Math.round(h.bullish_accuracy)}% of {h.bullish_total}</li>}
          {h.bearish_total > 0 && <li><span className="text-negative font-semibold">↓ Down calls:</span> right {Math.round(h.bearish_accuracy)}% of {h.bearish_total}</li>}
          {h.avg_target ? <li>Average target: {money(h.avg_target)}</li> : null}
        </ul>
        {top?.name && (top.predictions || top.ticker_predictions || 0) >= 5 && (
          <p className="mt-3 text-[14px] text-text-secondary">
            Most right on {ticker}: <Link to={`/forecaster/${top.id}`} className="text-accent font-medium">{top.name}</Link>, {Math.round(top.accuracy ?? top.ticker_accuracy ?? 0)}% of {top.predictions || top.ticker_predictions} calls.
          </p>
        )}
      </div>
    </div>
  );
}

export default function StockSimple() {
  const { ticker: raw } = useParams();
  const ticker = (raw || '').toUpperCase();
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const [full, setFull] = useState(null);
  const [showAllOpen, setShowAllOpen] = useState(false);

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
    setFull(null);
    getTickerDetail(ticker).then(d => { if (alive) setFull(d || {}); }).catch(() => { if (alive) setFull({}); });
    return () => { alive = false; };
  }, [ticker]);

  return (
    <div>
      <div className="max-w-2xl lg:max-w-5xl mx-auto px-4 sm:px-6 pt-6 lg:pt-12 pb-16">
        <div className="flex items-center gap-3 flex-wrap">
          <TickerLogo ticker={ticker} logoUrl={full?.logo_url} size={36} />
          <h1 className="text-[28px] font-bold text-text-primary">{ticker}</h1>
          <StockPrice ticker={ticker} size="large" autoRefresh />
        </div>
        {(data?.company_name || full?.company_name) && <div className="text-[15px] text-text-secondary">{data?.company_name || full?.company_name}{full?.sector ? ` · ${full.sector}` : ''}</div>}
        {full?.description && full.description !== full.company_name && (
          <p className="mt-1 text-[13px] text-muted line-clamp-2 max-w-2xl">{full.description}</p>
        )}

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
          {full && <EveryoneLine cc={full.current_consensus} />}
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

        <section className="mt-10">
          <h2 className="text-[17px] font-semibold text-text-primary">Price and calls</h2>
          <div className="mt-3"><StockChart ticker={ticker} /></div>
        </section>

        {full && (
          <div className="lg:grid lg:grid-cols-2 lg:gap-12 lg:items-start">
            <section className="mt-10">
              <h2 className="text-[17px] font-semibold text-text-primary">Every open call on {ticker}</h2>
              <p className="mt-1 text-[13px] text-text-secondary">From all analysts, YouTubers and people on X we track, with where they said it.</p>
              <ul className="mt-3 border-t border-border">
                {(full.pending_predictions || []).length === 0
                  ? <li className="py-6 text-sm text-muted">No open calls right now.</li>
                  : (showAllOpen ? full.pending_predictions : full.pending_predictions.slice(0, 8)).map(p => <AnyCall key={p.id} p={p} />)}
              </ul>
              {!showAllOpen && (full.pending_predictions || []).length > 8 && (
                <button type="button" onClick={() => setShowAllOpen(true)} className="mt-4 min-h-[44px] px-6 rounded-xl border border-border bg-surface-2 text-sm font-medium text-text-secondary">
                  Show all {full.pending_predictions.length} open calls
                </button>
              )}
            </section>
            <section className="mt-10">
              <HowRight ticker={ticker} d={full} />
              {(full.recent_evaluated || []).length > 0 && (
                <div className="mt-8">
                  <h2 className="text-[17px] font-semibold text-text-primary">Recently checked calls</h2>
                  <ul className="mt-3 border-t border-border">
                    {full.recent_evaluated.slice(0, 8).map(p => <AnyCall key={p.id} p={p} />)}
                  </ul>
                </div>
              )}
            </section>
          </div>
        )}

        <section className="mt-10">
          <h2 className="text-[17px] font-semibold text-text-primary">Discussion</h2>
          <div className="mt-3 border-t border-border pt-3"><TickerDiscussionSection ticker={ticker} /></div>
        </section>

        <div className="mt-8 flex flex-wrap gap-x-6">
          <Link to={`/asset/${ticker}?details=1`} className="text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">Full tables</Link>
          <Link to="/how-it-works" className="text-[15px] text-text-secondary min-h-[44px] leading-[44px]">How we check calls</Link>
        </div>
      </div>
      <Footer />
    </div>
  );
}
