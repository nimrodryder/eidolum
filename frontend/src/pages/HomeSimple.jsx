import { wp } from '../constants/plainWords';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getLeaderboard, getSimpleTopPicks, getActivityRecentCalls, getHomepageData, getGlobalStats } from '../api';
import useSEO from '../hooks/useSEO';
import Footer from '../components/Footer';
import UniversalSearch from '../components/UniversalSearch';
import LoadingSpinner from '../components/LoadingSpinner';
import { Direction, ExpertAvatar, expertHref, money, signedPct, sourceLabel, timeAgo, plainReturns } from '../components/simple/SimpleBits';

// Simple-mode home: one question per section.
//   1. What stock do you want to check?   (search)
//   2. What do the best experts agree on right now?
//   3. Who are the best experts?
//   4. What calls just came in, and from where?   (old Activity feed)
//   5. Where do analysts disagree?                (old "Most Divided")
//   6. How much do we track, and how?             (old counter + how it works)
// The definitions (alpha ranking, open calls, 2-expert agreement) live in
// backend/routers/simple_views.py.

function PickRow({ p }) {
  const target = money(p.avg_target);
  return (
    <Link to={`/asset/${p.ticker}`} className="flex items-center gap-3 py-3.5 border-b border-border last:border-b-0 hover:bg-surface-2/60 transition-colors min-h-[64px]">
      <div className="flex-1 min-w-0">
        <div className="text-[15px] font-semibold text-text-primary">{p.ticker}</div>
        <div className="text-[13px] text-text-secondary truncate">{p.company_name || ''}</div>
      </div>
      <div className="text-right shrink-0">
        <div className="text-[15px]"><Direction dir={p.verdict} />{target ? <span className="text-text-secondary"> to {target}</span> : null}</div>
        <div className="text-[13px] text-text-secondary">{p.agree} of {p.total} top experts</div>
      </div>
    </Link>
  );
}

function ExpertRow({ f, rank }) {
  return (
    <Link to={expertHref(f)} className="flex items-center gap-3 py-3 border-b border-border last:border-b-0 hover:bg-surface-2/60 transition-colors min-h-[60px]">
      <span className="w-5 text-right text-sm text-muted tabular-nums shrink-0">{rank}</span>
      <ExpertAvatar expert={f} />
      <div className="flex-1 min-w-0 text-[15px] font-semibold text-text-primary truncate">{f.name}</div>
      {f.ranked_by === 'alpha' && (() => {
        const p = plainReturns(f.avg_stock_return_13w, f.avg_sp500_return_13w);
        if (!p) return <div className={`text-lg font-semibold tabular-nums shrink-0 ${(f.alpha ?? 0) >= 0 ? 'text-positive' : 'text-negative'}`}>{signedPct(f.alpha)}</div>;
        return (
          <div className="text-right shrink-0">
            <div className={`text-lg font-semibold tabular-nums ${p.stock >= p.sp ? 'text-positive' : 'text-negative'}`}>{signedPct(p.stock)}</div>
            <div className="text-[12px] text-text-secondary tabular-nums">S&amp;P 500 {signedPct(p.sp)}</div>
          </div>
        );
      })()}
    </Link>
  );
}


function LatestRow({ p }) {
  return (
    <Link to={`/prediction/${p.id}`} className="flex items-center gap-3 py-3 border-b border-border last:border-b-0 hover:bg-surface-2/60 transition-colors min-h-[60px]">
      <div className="flex-1 min-w-0">
        <div className="text-[15px] text-text-primary truncate">
          <span className="font-semibold">{p.forecaster_name}</span>
          <span className="text-text-secondary"> on </span>
          <span className="font-semibold">{p.ticker}</span>
        </div>
        <div className="text-[13px] text-text-secondary truncate">{sourceLabel(p)} · {timeAgo(p.created_at || p.prediction_date)}</div>
      </div>
      <div className="text-right text-[15px] shrink-0">
        <Direction dir={p.direction} />
        {money(p.target_price) ? <div className="text-[13px] text-text-secondary">to {money(p.target_price)}</div> : null}
      </div>
    </Link>
  );
}

function DividedRow({ d }) {
  const up = Math.round(d.bull_pct ?? 50);
  return (
    <Link to={`/asset/${d.ticker}`} className="block py-3 border-b border-border last:border-b-0 hover:bg-surface-2/60 transition-colors min-h-[60px]">
      <div className="flex items-baseline justify-between gap-3">
        <div className="min-w-0 truncate">
          <span className="text-[15px] font-semibold text-text-primary">{d.ticker}</span>
          {d.company_name ? <span className="text-[13px] text-text-secondary"> · {d.company_name}</span> : null}
        </div>
        <div className="text-[13px] text-text-secondary shrink-0">{d.total} analysts</div>
      </div>
      <div className="mt-2 flex h-1.5 rounded-full overflow-hidden bg-negative/70" aria-hidden="true">
        <div className="bg-positive" style={{ width: `${wp(up)}%` }} />
      </div>
      <div className="mt-1 flex justify-between text-[12px]">
        <span className="text-positive">{wp(up)}% say up</span>
        <span className="text-negative">{100 - up}% say down</span>
      </div>
    </Link>
  );
}

function Section({ title, note, children, more }) {
  return (
    <section className="mt-10">
      <h2 className="text-[17px] font-semibold text-text-primary">{title}</h2>
      {note && <p className="mt-1 text-[13px] text-text-secondary">{note}</p>}
      <div className="mt-3 border-t border-border">{children}</div>
      {more}
    </section>
  );
}

function fmtCount(n) {
  const v = Number(n);
  if (!Number.isFinite(v) || v <= 0) return null;
  return v >= 10000 ? `${Math.floor(v / 1000).toLocaleString()}k+` : v.toLocaleString();
}

export default function HomeSimple() {
  useSEO({
    title: 'Eidolum | Which stock experts are actually right?',
    description: 'We check every stock call against real prices, so you know who to listen to.',
  });
  const [picks, setPicks] = useState(null);
  const [experts, setExperts] = useState(null);
  const [latest, setLatest] = useState(null);
  const [divided, setDivided] = useState(null);
  const [stats, setStats] = useState(null);

  useEffect(() => {
    let alive = true;
    getSimpleTopPicks()
      .then(r => { if (alive) setPicks(r?.picks || []); })
      .catch(() => { if (alive) setPicks([]); });
    getLeaderboard()
      .then(r => { if (alive) setExperts(Array.isArray(r) ? r.slice(0, 5) : []); })
      .catch(() => { if (alive) setExperts([]); });
    getActivityRecentCalls(6)
      .then(r => { if (alive) setLatest(Array.isArray(r) ? r : (r?.predictions || r?.items || [])); })
      .catch(() => { if (alive) setLatest([]); });
    getHomepageData()
      .then(r => { if (alive) setDivided((r?.most_divided || []).slice(0, 5)); })
      .catch(() => { if (alive) setDivided([]); });
    getGlobalStats()
      .then(r => { if (alive) setStats(r || {}); })
      .catch(() => { if (alive) setStats({}); });
    return () => { alive = false; };
  }, []);

  return (
    <div>
      <div className="max-w-2xl lg:max-w-5xl mx-auto px-4 sm:px-6 pt-8 lg:pt-14 pb-16">
        <h1 className="font-serif text-[32px] lg:text-5xl leading-tight text-text-primary">Which stock experts are actually right?</h1>
        <p className="mt-2 text-[15px] text-text-secondary">We check every call against real prices.</p>

        <div className="mt-6 lg:max-w-2xl">
          <UniversalSearch className="w-full" inputClassName="text-base min-h-[52px]" />
        </div>

        <Link to="/check" className="mt-3 block text-[15px] text-accent font-medium min-h-[44px] leading-[44px]">
          Watching a stock video? Check the person in it
        </Link>

        {/* Desktop: the two lists side by side. Phone: stacked. */}
        <div className="lg:grid lg:grid-cols-2 lg:gap-12">
        <section className="mt-10">
          <h2 className="text-[17px] font-semibold text-text-primary">What the best experts agree on</h2>
          <p className="mt-1 text-[13px] text-text-secondary">Stocks where 2 or more top experts made the same call in the last 6 months.</p>
          <div className="mt-3 border-t border-border">
            {picks === null ? (
              <div className="py-10 flex justify-center"><LoadingSpinner /></div>
            ) : picks.length === 0 ? (
              <p className="py-6 text-[15px] text-text-secondary">No stock has 2 top experts agreeing right now.</p>
            ) : (
              picks.slice(0, 5).map(p => <PickRow key={p.ticker} p={p} />)
            )}
          </div>
        </section>

        <section className="mt-10">
          <h2 className="text-[17px] font-semibold text-text-primary">Best experts</h2>
          <p className="mt-1 text-[13px] text-text-secondary">Average move of the stocks they picked, 3 months after each call, next to the S&amp;P 500 in the same 3 months.</p>
          <div className="mt-3 border-t border-border">
            {experts === null ? (
              <div className="py-10 flex justify-center"><LoadingSpinner /></div>
            ) : (
              experts.map((f, i) => <ExpertRow key={f.id} f={f} rank={i + 1} />)
            )}
          </div>
          <Link to="/leaderboard" className="inline-block mt-4 text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">See all experts</Link>
        </section>
        </div>

        <div className="lg:grid lg:grid-cols-2 lg:gap-12">
          <Section
            title="Latest calls"
            note="New stock calls from analysts, YouTube and X, as we track them."
            more={<Link to="/activity" className="inline-block mt-4 text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">See all latest calls</Link>}
          >
            {latest === null ? (
              <div className="py-10 flex justify-center"><LoadingSpinner /></div>
            ) : latest.length === 0 ? (
              <p className="py-6 text-[15px] text-text-secondary">No new calls in the last few days.</p>
            ) : latest.slice(0, 6).map(p => <LatestRow key={p.id} p={p} />)}
          </Section>

          <Section
            title="Where analysts disagree"
            note="Stocks with the most analysts split between up and down."
            more={<Link to="/consensus" className="inline-block mt-4 text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">See what analysts say on every stock</Link>}
          >
            {divided === null ? (
              <div className="py-10 flex justify-center"><LoadingSpinner /></div>
            ) : divided.length === 0 ? (
              <p className="py-6 text-[15px] text-text-secondary">No split stocks right now.</p>
            ) : divided.map(d => <DividedRow key={d.ticker} d={d} />)}
          </Section>
        </div>

        <section className="mt-14 pt-8 border-t border-border">
          {stats && fmtCount(stats.total_predictions) && (
            <p className="text-[15px] text-text-secondary">
              We have tracked <span className="font-semibold text-text-primary">{fmtCount(stats.total_predictions)}</span> stock calls
              {fmtCount(stats.total_forecasters) ? <> from <span className="font-semibold text-text-primary">{fmtCount(stats.total_forecasters)}</span> experts</> : null}
              {fmtCount(stats.total_scored) ? <>, and checked <span className="font-semibold text-text-primary">{fmtCount(stats.total_scored)}</span> of them against real prices</> : null}.
            </p>
          )}
          <ol className="mt-6 grid gap-5 sm:grid-cols-3">
            <li><div className="text-accent font-semibold">1. Experts make calls</div><div className="text-[13px] text-text-secondary mt-1">Wall St analysts, YouTubers and people on X say a stock will go up or down.</div></li>
            <li><div className="text-accent font-semibold">2. We save every call</div><div className="text-[13px] text-text-secondary mt-1">With the date and where it was said. Nobody can change it later.</div></li>
            <li><div className="text-accent font-semibold">3. Prices decide</div><div className="text-[13px] text-text-secondary mt-1">When the time is up, we check: right or wrong.</div></li>
          </ol>
          <Link to="/how-it-works" className="inline-block mt-4 text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">How we check calls</Link>
        </section>
      </div>
      <Footer />
    </div>
  );
}
