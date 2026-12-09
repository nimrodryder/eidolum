import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AlertTriangle, Mail, Check } from 'lucide-react';
import Footer from '../components/Footer';
import useSEO from '../hooks/useSEO';
import { getInvestorScorecard, investorSubscribe, investorUnsubscribe } from '../api';

// Public live scorecard for the weekly investor email. Shows every published
// portfolio, winners and losers, against the S&P 500 over the same dates.
// Real numbers only: until the first portfolio is published it says so
// instead of showing simulated results as if they were live.

const fmtPct = v => (v == null ? '–' : `${v > 0 ? '+' : ''}${v.toFixed(0).replace(/^-0$/, "0")}%`);
const tone = v => (v == null ? 'text-muted' : v >= 0 ? 'text-positive' : 'text-negative');
const fmtDate = iso => {
  if (!iso) return '–';
  const d = new Date(`${iso}T00:00:00Z`);
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' });
};

function SubscribeBox() {
  const [email, setEmail] = useState('');
  const [state, setState] = useState('idle'); // idle | busy | done | error
  const [message, setMessage] = useState('');

  const submit = e => {
    e.preventDefault();
    if (!email.trim() || state === 'busy') return;
    setState('busy');
    investorSubscribe(email.trim())
      .then(() => setState('done'))
      .catch(err => {
        setMessage(err?.response?.data?.detail || 'Something went wrong. Please try again.');
        setState('error');
      });
  };

  if (state === 'done') {
    return (
      <div className="card py-4 flex items-center gap-2 text-sm">
        <Check className="w-4 h-4 text-positive shrink-0" />
        You are on the list. The email goes out once a week.
      </div>
    );
  }
  return (
    <form id="weekly-email" onSubmit={submit} className="card py-4 scroll-mt-24">
      <div className="flex items-center gap-2 mb-2">
        <Mail className="w-4 h-4 text-accent" />
        <h2 className="font-semibold text-sm">Get the weekly email</h2>
      </div>
      <p className="text-sm text-text-secondary mb-3">
        Which stocks the top-ranked analysts back right now, how earlier lists did, and what analysts said this week. Free. One email a week. Not investment advice.
      </p>
      <div className="flex flex-col sm:flex-row gap-2">
        <input
          type="email" required value={email} onChange={e => setEmail(e.target.value)}
          placeholder="you@example.com" aria-label="Email address"
          className="flex-1 min-w-0 bg-surface border border-border rounded-lg px-3 py-2 text-sm"
        />
        <button type="submit" disabled={state === 'busy'}
          className="bg-accent text-black font-semibold rounded-lg px-4 py-2 text-sm disabled:opacity-50">
          {state === 'busy' ? 'Adding…' : 'Sign up'}
        </button>
      </div>
      {state === 'error' && <div className="text-xs text-negative mt-2">{message}</div>}
    </form>
  );
}

function PickRow({ pick }) {
  return (
    <div className="flex items-center justify-between gap-3 py-2 border-b border-border last:border-b-0">
      <div className="min-w-0">
        <Link to={`/asset/${pick.ticker}`} className="font-mono font-semibold text-sm hover:text-accent">
          {pick.ticker}
        </Link>
        <div className="text-xs text-muted truncate">
          {(pick.weight * 100).toFixed(0).replace(/^-0$/, "0")}% · {pick.sector || 'Other'}
        </div>
      </div>
      <div className="text-right shrink-0">
        <div className={`text-sm font-semibold tabular-nums ${tone(pick.return_pct)}`}>{fmtPct(pick.return_pct)}</div>
        <div className="text-[11px] text-muted">
          {pick.entry_price ? `listed at $${Number(pick.entry_price).toFixed(2)}` : 'not counted yet'}
          {pick.stale_price ? ' · price not updated' : ''}
        </div>
      </div>
    </div>
  );
}

function Period({ period, open }) {
  // A stock that is both one of the three strongest and the best of its
  // sector is shown once, in the first group, with its combined weight.
  const core = period.picks.filter(p => p.bucket === 'core');
  const coreWeight = Object.fromEntries(core.map(p => [p.ticker, p.weight]));
  const strong = period.picks.filter(p => p.bucket === 'satellite')
    .map(p => ({ ...p, weight: p.weight + (coreWeight[p.ticker] || 0) }));
  const strongTickers = new Set(strong.map(p => p.ticker));
  const sectors = core.filter(p => !strongTickers.has(p.ticker));
  return (
    <details open={open} className="card py-4 mb-3">
      <summary className="cursor-pointer list-none">
        <div className="flex items-center justify-between gap-3">
          <div className="min-w-0">
            <div className="font-semibold text-sm">
              {fmtDate(period.start_date || period.effective_date)} to {period.closed ? fmtDate(period.end_date) : 'today'}
            </div>
            <div className="text-xs text-muted">
              {period.closed ? 'Closed list' : period.started ? 'Current list' : 'Published, starts at the next market close'}
            </div>
          </div>
          <div className="text-right shrink-0">
            <div className={`text-base font-bold tabular-nums ${tone(period.portfolio_return_pct)}`}>
              {fmtPct(period.portfolio_return_pct)}
            </div>
            <div className="text-[11px] text-muted">S&amp;P 500 {fmtPct(period.benchmark_return_pct)}</div>
          </div>
        </div>
      </summary>
      <div className="mt-3">
        {period.picks_hidden && (
          <p className="text-sm text-text-secondary leading-relaxed">
            Email subscribers get the current list first. The stocks on this list appear here,
            with every result, once the next list replaces it.
          </p>
        )}
        {strong.length > 0 && (
          <>
            <div className="text-xs uppercase tracking-wider text-muted mb-1">Strongest analyst backing</div>
            {strong.map(p => <PickRow key={`s-${p.ticker}`} pick={p} />)}
          </>
        )}
        {sectors.length > 0 && (
          <>
            <div className="text-xs uppercase tracking-wider text-muted mt-4 mb-1">Most-backed stock in each industry</div>
            {sectors.map(p => <PickRow key={`c-${p.ticker}`} pick={p} />)}
          </>
        )}
      </div>
    </details>
  );
}

export default function InvestorScorecard() {
  useSEO({
    title: 'Investor Scorecard: what top-ranked analysts back, tracked in public | Eidolum',
    description: 'Which stocks the best-ranked analysts are bullish on, tracked against the S&P 500. Every list stays on the record, winners and losers. Not investment advice.',
  });
  const [params] = useSearchParams();
  const unsubscribeToken = params.get('unsubscribe');
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const [unsubscribed, setUnsubscribed] = useState(null);

  useEffect(() => {
    getInvestorScorecard().then(setData).catch(() => setFailed(true));
  }, []);

  // The homepage button links to /investor#weekly-email: jump to the sign-up box.
  useEffect(() => {
    if (window.location.hash !== '#weekly-email') return;
    const t = setTimeout(() => {
      document.getElementById('weekly-email')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 300);
    return () => clearTimeout(t);
  }, [data, failed]);

  useEffect(() => {
    if (!unsubscribeToken) return;
    investorUnsubscribe(unsubscribeToken).then(() => setUnsubscribed(true)).catch(() => setUnsubscribed(false));
  }, [unsubscribeToken]);

  const bt = data?.backtest;
  const live = data?.live && data?.inception_date;

  return (
    <div>
      <div className="max-w-3xl mx-auto px-4 sm:px-6 py-10 sm:py-14">
        {unsubscribeToken && (
          <div className="card py-3 mb-6 text-sm">
            {unsubscribed === null && 'Removing you from the list…'}
            {unsubscribed === true && 'You are unsubscribed. You will not get the investor email again.'}
            {unsubscribed === false && 'We could not process this link. Please try again later.'}
          </div>
        )}

        <h1 className="font-bold text-2xl sm:text-3xl mb-3">Investor scorecard</h1>
        <p className="text-text-secondary text-base leading-relaxed mb-6">
          Every four weeks a fixed rule lists the 14 stocks that the analysts with the best record of beating the
          market are most positive about. We report what those analysts said and track every list on this page against
          the S&amp;P 500 over the same dates. Nothing is removed afterwards. This is a report, not investment advice.
        </p>

        {failed && <div className="card py-4 text-sm text-muted mb-6">Could not load the scorecard. Please try again later.</div>}
        {!data && !failed && <div className="card py-4 text-sm text-muted mb-6">Loading…</div>}

        {data && !live && (
          <div className="card py-4 mb-6">
            <div className="font-semibold text-sm mb-1">No live results yet</div>
            <p className="text-sm text-text-secondary">
              The first list has not been published. When it is, its results will appear here from day one.
            </p>
          </div>
        )}

        {data && live && (
          <>
            <div className="grid grid-cols-2 gap-3 mb-2">
              <div className="card py-4">
                <div className="text-xs text-muted">Tracked list since {fmtDate(data.inception_date)}</div>
                <div className={`text-3xl font-bold tabular-nums ${tone(data.portfolio_return_pct)}`}>
                  {fmtPct(data.portfolio_return_pct)}
                </div>
              </div>
              <div className="card py-4">
                <div className="text-xs text-muted">S&amp;P 500, same dates</div>
                <div className={`text-3xl font-bold tabular-nums ${tone(data.benchmark_return_pct)}`}>
                  {fmtPct(data.benchmark_return_pct)}
                </div>
              </div>
            </div>
            <p className="text-xs text-muted mb-6">
              {data.periods_beating_benchmark} of {data.n_periods} lists beat the S&amp;P 500.
              Prices only: dividends, trading costs and taxes are not included. Each stock is counted from the
              first closing price after we published it.
            </p>

            <h2 className="font-bold text-lg mb-3">Every list we published</h2>
            {data.periods.map((p, i) => <Period key={p.run_id} period={p} open={i === 0} />)}
          </>
        )}

        <div className="my-8"><SubscribeBox /></div>

        <h2 className="font-bold text-lg mb-2">How the list is built</h2>
        <p className="text-sm text-text-secondary leading-relaxed mb-6">
          We rank analysts by how much their past buy calls beat the S&amp;P 500 over the following 13 weeks,
          not by how often they were &quot;right&quot;. A stock scores high when well-ranked analysts are bullish on it,
          and it also has to be rising over the last six months. Every four weeks the rule lists the highest-scoring stock
          in each of the 11 sectors (70%) and the three highest overall from different industries (30%).
          No person chooses the stocks.
          See the <Link to="/leaderboard" className="text-accent">leaderboard</Link> for the analyst ranking.
        </p>

        {bt && (
          <div className="rounded-xl border p-4" style={{ borderColor: 'rgba(212,168,67,0.5)' }}>
            <div className="flex items-center gap-2 mb-2">
              <AlertTriangle className="w-4 h-4 text-warning shrink-0" />
              <h2 className="font-semibold text-sm">Not investment advice</h2>
            </div>
            <p className="text-sm text-text-secondary leading-relaxed">
              Eidolum does not give investment advice. This page only reports what analysts said in public and measures
              how their past calls performed. Nothing here is a recommendation to buy, sell or hold any security, and
              nothing here replaces advice that takes your own situation and needs into account. Any decision you make
              is your own.{' '}
              In a simulation over {bt.period} a list built by this rule returned {bt.rule_per_year} a year, against {bt.sp500_per_year} for
              the S&amp;P 500. That is a simulation: the rule was chosen after looking at the same history, trading costs
              and taxes are not included, and at its worst the simulated list fell {bt.worst_drop}. In its first live
              months (June to November 2026) the same rule lost {bt.live_first_months}, while the S&amp;P 500
              lost {bt.live_sp500}. Past results do not predict future results.
            </p>
          </div>
        )}
      </div>
      <Footer />
    </div>
  );
}
