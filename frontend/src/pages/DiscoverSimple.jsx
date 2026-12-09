import { wp } from '../constants/plainWords';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getTrendingTickers, getSectors, getThemes, getExpiringPredictions, getLeaderboard, getHomepageData } from '../api';
import useSEO from '../hooks/useSEO';
import Footer from '../components/Footer';
import LoadingSpinner from '../components/LoadingSpinner';
import TickerLogo from '../components/TickerLogo';
import UniversalSearch from '../components/UniversalSearch';
import { Direction } from '../components/simple/SimpleBits';
import { formatSectorName } from '../utils/formatSectorName';

// Simple-mode Discover (2026-12): the old Discover page in plain words.
// Same sections (most talked about, where analysts disagree, ending this
// week, sectors, products, rising stars) plus links to every other
// explore page the old site had, so none of them is a dead end.

const MORE = [
  { to: '/heatmap', label: 'Heat map', note: 'Every sector at a glance' },
  { to: '/sectors', label: 'All sectors', note: 'Who is right in each sector' },
  { to: '/themes', label: 'Products', note: 'Phones, AI chips, EVs...' },
  { to: '/earnings', label: 'Earnings', note: 'Calls around earnings days' },
  { to: '/controversial', label: 'Most argued', note: 'Calls people disagree on most' },
  { to: '/contrarian', label: 'Against the crowd', note: 'When experts went the other way' },
  { to: '/power-rankings', label: 'Power rankings', note: 'Who is hot right now' },
  { to: '/inverse-portfolio', label: 'Do the opposite', note: 'What if you bet against the worst' },
  { to: '/predictions', label: 'All calls', note: 'Every call we track' },
  { to: '/analysts', label: 'All analysts', note: 'Wall St analysts A to Z' },
  { to: '/leaderboard/report-cards', label: 'Report cards', note: 'Monthly grades' },
];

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

export default function DiscoverSimple() {
  useSEO({ title: 'Discover | Eidolum', description: 'Most talked-about stocks, split calls, calls ending this week, sectors and rising experts.' });
  const [d, setD] = useState(null);

  useEffect(() => {
    Promise.all([
      getTrendingTickers().catch(() => []),
      getSectors().catch(() => []),
      getExpiringPredictions().catch(() => []),
      getLeaderboard({ sort: 'accuracy', limit: 100 }).catch(() => []),
      getHomepageData().catch(() => null),
      getThemes().catch(() => []),
    ]).then(([t, s, e, lb, hp, th]) => {
      const arr = (x) => (Array.isArray(x) ? x : []);
      setD({
        trending: arr(t).slice(0, 10),
        sectors: arr(s).filter(x => (x.sector || x.name) !== 'Other').slice(0, 9),
        expiring: arr(e).slice(0, 8),
        stars: arr(lb).filter(f => f.total_predictions <= 20 && f.total_predictions >= 5 && f.accuracy_rate >= 60)
          .sort((a, b) => b.accuracy_rate - a.accuracy_rate).slice(0, 6),
        divided: arr(hp?.most_divided).slice(0, 5),
        themes: arr(th).filter(x => x.prediction_count > 0).slice(0, 9),
      });
    });
  }, []);

  return (
    <div>
      <div className="max-w-2xl lg:max-w-5xl mx-auto px-4 sm:px-6 pt-6 sm:pt-10 pb-10">
        <h1 className="headline-serif text-3xl sm:text-4xl text-text-primary leading-tight">Discover</h1>
        <div className="mt-4 lg:max-w-xl">
          <UniversalSearch className="w-full" inputClassName="text-base min-h-[52px]" />
        </div>

        {!d ? <div className="py-16 flex justify-center"><LoadingSpinner /></div> : (
          <>
            <div className="lg:grid lg:grid-cols-2 lg:gap-12">
              {d.trending.length > 0 && (
                <Section title="Most talked about" note="Stocks with the most calls lately.">
                  {d.trending.map(t => {
                    const total = (t.bullish || 0) + (t.bearish || 0);
                    const pct = total ? Math.round((100 * (t.bullish || 0)) / total) : null;
                    return (
                      <Link key={t.ticker} to={`/asset/${t.ticker}`} className="flex items-center gap-3 py-3 border-b border-border last:border-b-0 hover:bg-surface-2/60 min-h-[56px]">
                        <TickerLogo ticker={t.ticker} logoUrl={t.logo_url} size={24} className="shrink-0" />
                        <div className="flex-1 min-w-0 text-[15px] truncate"><span className="font-semibold text-text-primary">{t.ticker}</span>{t.name ? <span className="text-text-secondary"> · {t.name}</span> : null}</div>
                        <div className="text-right text-[13px] shrink-0">
                          <div className="text-text-secondary">{(t.total || total).toLocaleString()} calls</div>
                          {pct != null && <div className={pct >= 50 ? 'text-positive' : 'text-negative'}>{pct >= 50 ? `↑ ${wp(pct)}% say up` : `↓ ${100 - pct}% say down`}</div>}
                        </div>
                      </Link>
                    );
                  })}
                </Section>
              )}
              <div>
                {d.divided.length > 0 && (
                  <Section title="Where analysts disagree" more={<Link to="/consensus?tab=divided" className="inline-block mt-3 text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">See all split stocks</Link>}>
                    {d.divided.map(t => {
                      const up = Math.round(t.bull_pct ?? 50);
                      return (
                        <Link key={t.ticker} to={`/asset/${t.ticker}`} className="flex items-center justify-between gap-3 py-3 border-b border-border last:border-b-0 hover:bg-surface-2/60 min-h-[52px]">
                          <span className="text-[15px] truncate"><span className="font-semibold text-text-primary">{t.ticker}</span>{t.company_name ? <span className="text-text-secondary"> · {t.company_name}</span> : null}</span>
                          <span className="text-[13px] shrink-0"><span className="text-positive">{wp(up)}% up</span> <span className="text-muted">/</span> <span className="text-negative">{100 - up}% down</span></span>
                        </Link>
                      );
                    })}
                  </Section>
                )}
                {d.expiring.length > 0 && (
                  <Section title="Ending this week" note="Calls that will be checked in the next few days." more={<Link to="/activity?tab=expiring" className="inline-block mt-3 text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">See all</Link>}>
                    {d.expiring.map((p, i) => (
                      <Link key={p.id || i} to={`/prediction/${p.id}`} className="flex items-center justify-between gap-3 py-3 border-b border-border last:border-b-0 hover:bg-surface-2/60 min-h-[52px]">
                        <span className="text-[15px] truncate"><span className="font-semibold text-text-primary">{p.ticker}</span> <Direction dir={p.direction} className="text-[13px]" /><span className="text-text-secondary text-[13px]"> · {p.forecaster_name || p.forecaster?.name}</span></span>
                        <span className="text-[13px] text-muted shrink-0">{p.days_remaining != null ? `${p.days_remaining} days left` : 'Soon'}</span>
                      </Link>
                    ))}
                  </Section>
                )}
              </div>
            </div>

            {d.sectors.length > 0 && (
              <Section title="Sectors" note="Who is right most in each part of the market." more={<Link to="/sectors" className="inline-block mt-3 text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">All sectors</Link>}>
                <div className="grid grid-cols-1 sm:grid-cols-3">
                  {d.sectors.map(s => {
                    const name = s.sector || s.name;
                    const count = s.total_predictions || s.prediction_count || s.count || 0;
                    const top = s.top_forecasters?.[0];
                    return (
                      <Link key={name} to={`/consensus?sector=${encodeURIComponent(name)}`} className="block py-3 pr-4 border-b border-border hover:bg-surface-2/60">
                        <div className="text-[15px] font-semibold text-text-primary">{formatSectorName(name)}</div>
                        <div className="text-[13px] text-text-secondary">{count.toLocaleString()} calls{s.accuracy > 0 ? ` · ${Math.round(s.accuracy)}% right` : ''}</div>
                        {top && <div className="text-[12px] text-muted truncate">Most right: {top.name} ({Math.round(top.accuracy)}%)</div>}
                      </Link>
                    );
                  })}
                </div>
              </Section>
            )}

            <div className="lg:grid lg:grid-cols-2 lg:gap-12">
              {d.themes.length > 0 && (
                <Section title="Products" note="Who is right about phones, AI chips, EVs and more.">
                  {d.themes.map(t => (
                    <Link key={t.slug} to={`/consensus?theme=${encodeURIComponent(t.slug)}`} className="flex justify-between gap-3 py-3 border-b border-border last:border-b-0 hover:bg-surface-2/60">
                      <span className="text-[15px] font-semibold text-text-primary">{t.name}</span>
                      <span className="text-[13px] text-text-secondary">{t.prediction_count.toLocaleString()} calls · {t.ticker_count} stocks</span>
                    </Link>
                  ))}
                </Section>
              )}
              {d.stars.length > 0 && (
                <Section title="Rising stars" note="Right a lot, but with fewer than 20 checked calls so far.">
                  {d.stars.map(f => (
                    <Link key={f.id} to={`/forecaster/${f.id}`} className="flex items-center justify-between gap-3 py-3 border-b border-border last:border-b-0 hover:bg-surface-2/60">
                      <span className="min-w-0"><span className="block text-[15px] font-semibold text-text-primary truncate">{f.name}</span><span className="block text-[13px] text-muted truncate">{f.firm || f.handle || ''}</span></span>
                      <span className="text-right shrink-0"><span className="block text-lg font-semibold text-positive">{Math.round(f.accuracy_rate)}%</span><span className="block text-[12px] text-muted">of {f.total_predictions}</span></span>
                    </Link>
                  ))}
                </Section>
              )}
            </div>

            <Section title="More to explore">
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3">
                {MORE.map(m => (
                  <Link key={m.to} to={m.to} className="block py-3 pr-4 border-b border-border hover:bg-surface-2/60">
                    <div className="text-[15px] font-medium text-accent">{m.label}</div>
                    <div className="text-[13px] text-text-secondary">{m.note}</div>
                  </Link>
                ))}
              </div>
            </Section>
          </>
        )}
      </div>
      <Footer />
    </div>
  );
}
