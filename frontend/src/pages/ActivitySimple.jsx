import { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import {
  getActivityRecentCalls, getActivityScoredCalls, getActivityExpiring,
  getActivityDisclosures, getActivityFriendsCalls,
} from '../api';
import useSEO from '../hooks/useSEO';
import Footer from '../components/Footer';
import LoadingSpinner from '../components/LoadingSpinner';
import DisclosureCard from '../components/DisclosureCard';
import { Direction, money, signedPct, sourceLabel, timeAgo } from '../components/simple/SimpleBits';

// Simple-mode Latest (2026-12): the old Activity feed in plain words.
// Same five feeds (new calls, just checked, ending soon, trades experts
// mentioned, people you follow), same 60s refresh. The old page stays at
// ?details=1.

const TABS = [
  { key: 'all', label: 'All' },
  { key: 'new', label: 'New calls' },
  { key: 'scored', label: 'Just checked' },
  { key: 'expiring', label: 'Ending soon' },
  { key: 'disclosures', label: 'Trades' },
];

const NOTE = {
  all: 'Everything that just happened, newest first.',
  new: 'Stock calls we just started tracking.',
  scored: 'Calls whose time ran out, checked against the real price.',
  expiring: 'Calls that will be checked in the next few days.',
  disclosures: 'Trades experts said they made, like “I bought AMD today”.',
  friends: 'Calls from people you follow.',
};

function Result({ item }) {
  const o = item.outcome;
  if (!o || o === 'pending') {
    if (item.days_remaining != null) return <span className="text-muted">{item.days_remaining === 0 ? 'Checked today' : `${item.days_remaining} days left`}</span>;
    return null;
  }
  const ret = item.actual_return != null ? <span className="text-text-secondary"> · {signedPct(item.actual_return)}</span> : null;
  if (o === 'hit' || o === 'correct') return <span className="text-positive font-semibold">✓ Right{ret}</span>;
  if (o === 'near') return <span className="text-text-secondary font-semibold">≈ Close{ret}</span>;
  return <span className="text-negative font-semibold">✗ Wrong{ret}</span>;
}

function FeedItem({ item }) {
  const who = item.forecaster_name || item.username;
  const whoHref = item.forecaster_id ? `/forecaster/${item.forecaster_id}` : item.user_id ? `/profile/${item.user_id}` : null;
  const when = item.scored_at || item.created_at || item.prediction_date;
  const verb = item.type === 'scored' ? 'checked' : item.type === 'expiring' ? 'ends soon' : 'new call';
  const quote = item.source_verbatim_quote || null;
  return (
    <li className="py-3.5 border-b border-border last:border-b-0">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[15px] text-text-primary truncate">
            {whoHref ? <Link to={whoHref} className="font-semibold">{who}</Link> : <span className="font-semibold">{who}</span>}
            <span className="text-text-secondary"> on </span>
            <Link to={`/asset/${item.ticker}`} className="font-semibold">{item.ticker}</Link>
            {item.company_name ? <span className="text-text-secondary"> · {item.company_name}</span> : null}
          </div>
          <div className="text-[13px] text-muted truncate">
            {item.username && !item.forecaster_name ? 'Community' : sourceLabel(item)} · {verb} · {timeAgo(when)}
          </div>
        </div>
        <Link to={`/prediction/${item.id}`} className="text-right text-[15px] shrink-0">
          <Direction dir={item.direction} />{money(item.target_price) ? <span className="text-text-secondary"> to {money(item.target_price)}</span> : null}
          <div className="text-xs mt-0.5"><Result item={item} /></div>
        </Link>
      </div>
      {quote && <p className="mt-1.5 text-[13px] italic text-text-primary line-clamp-2">“{quote}”</p>}
    </li>
  );
}

export default function ActivitySimple() {
  useSEO({ title: 'Latest calls | Eidolum', description: 'New stock calls, calls just checked against real prices, and calls ending soon.' });
  const { isAuthenticated } = useAuth();
  const [sp, setSp] = useSearchParams();
  const tab = sp.get('tab') || 'all';
  const [feeds, setFeeds] = useState(null);

  const load = useCallback(() => {
    const calls = [
      getActivityRecentCalls().catch(() => []),
      getActivityScoredCalls().catch(() => []),
      getActivityExpiring().catch(() => []),
      getActivityDisclosures(50).catch(() => ({ disclosures: [] })),
      isAuthenticated ? getActivityFriendsCalls().catch(() => []) : Promise.resolve([]),
    ];
    Promise.all(calls).then(([n, s, e, d, f]) => {
      const arr = (x) => (Array.isArray(x) ? x : []);
      setFeeds({
        new: arr(n).map(x => ({ ...x, type: 'prediction' })),
        scored: arr(s).map(x => ({ ...x, type: 'scored' })),
        expiring: arr(e).map(x => ({ ...x, type: 'expiring' })),
        disclosures: arr(d?.disclosures).map(x => ({ ...x, type: 'disclosure' })),
        friends: arr(f).map(x => ({ ...x, type: 'friend' })),
      });
    });
  }, [isAuthenticated]);

  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, [load]);

  const tabs = isAuthenticated ? [...TABS, { key: 'friends', label: 'Following' }] : TABS;
  let items = [];
  if (feeds) {
    if (tab === 'all') {
      items = [
        ...feeds.new.map(x => ({ ...x, _ts: x.created_at || x.prediction_date })),
        ...feeds.scored.map(x => ({ ...x, _ts: x.scored_at || x.evaluation_date })),
        ...feeds.expiring.slice(0, 5).map(x => ({ ...x, _ts: x.prediction_date })),
        ...feeds.friends.map(x => ({ ...x, _ts: x.created_at })),
        ...feeds.disclosures.slice(0, 10).map(x => ({ ...x, _ts: x.disclosed_at })),
      ].sort((a, b) => new Date(b._ts || 0) - new Date(a._ts || 0));
    } else {
      items = feeds[tab] || [];
    }
  }

  return (
    <div>
      <div className="max-w-2xl lg:max-w-3xl mx-auto px-4 sm:px-6 pt-6 sm:pt-10 pb-10">
        <h1 className="headline-serif text-3xl sm:text-4xl text-text-primary leading-tight">Latest</h1>
        <div role="tablist" className="flex gap-1 p-1 rounded-full bg-surface-2 border border-border mt-4 w-fit max-w-full overflow-x-auto">
          {tabs.map(t => (
            <button key={t.key} role="tab" aria-selected={tab === t.key} type="button"
              onClick={() => setSp(t.key === 'all' ? {} : { tab: t.key }, { replace: true })}
              className={`px-4 min-h-[40px] rounded-full text-sm font-medium whitespace-nowrap transition-colors ${tab === t.key ? 'bg-surface text-text-primary shadow-sm' : 'text-text-secondary'}`}>
              {t.label}
            </button>
          ))}
        </div>
        <p className="mt-3 text-[13px] text-text-secondary">{NOTE[tab]}</p>

        {!feeds ? (
          <div className="py-16 flex justify-center"><LoadingSpinner /></div>
        ) : items.length === 0 ? (
          <p className="py-12 text-[15px] text-text-secondary">Nothing here right now. New calls show up as soon as we track them.</p>
        ) : (
          <ul className="mt-3 border-t border-border">
            {items.slice(0, 100).map((it, i) => it.type === 'disclosure'
              ? <li key={`d-${it.id}-${i}`} className="py-3 border-b border-border last:border-b-0"><DisclosureCard disclosure={it} showForecaster /></li>
              : <FeedItem key={`${it.type}-${it.id}-${i}`} item={it} />)}
          </ul>
        )}
      </div>
      <Footer />
    </div>
  );
}
