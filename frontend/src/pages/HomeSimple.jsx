import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getLeaderboard, getSimpleTopPicks } from '../api';
import useSEO from '../hooks/useSEO';
import Footer from '../components/Footer';
import UniversalSearch from '../components/UniversalSearch';
import LoadingSpinner from '../components/LoadingSpinner';
import { Direction, ExpertAvatar, expertHref, money, signedPct } from '../components/simple/SimpleBits';

// Simple-mode home: one question per section.
//   1. What stock do you want to check?   (search)
//   2. What do the best experts agree on right now?
//   3. Who are the best experts?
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
      {f.ranked_by === 'alpha' && (
        <div className={`text-lg font-semibold tabular-nums shrink-0 ${(f.alpha ?? 0) >= 0 ? 'text-positive' : 'text-negative'}`}>{signedPct(f.alpha)}</div>
      )}
    </Link>
  );
}

export default function HomeSimple() {
  useSEO({
    title: 'Eidolum | Which stock experts are actually right?',
    description: 'We check every stock call against real prices, so you know who to listen to.',
  });
  const [picks, setPicks] = useState(null);
  const [experts, setExperts] = useState(null);

  useEffect(() => {
    let alive = true;
    getSimpleTopPicks()
      .then(r => { if (alive) setPicks(r?.picks || []); })
      .catch(() => { if (alive) setPicks([]); });
    getLeaderboard()
      .then(r => { if (alive) setExperts(Array.isArray(r) ? r.slice(0, 5) : []); })
      .catch(() => { if (alive) setExperts([]); });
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
          <p className="mt-1 text-[13px] text-text-secondary">How much their picks beat the S&amp;P 500, 3 months after each call.</p>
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
      </div>
      <Footer />
    </div>
  );
}
