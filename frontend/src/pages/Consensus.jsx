import { wp } from '../constants/plainWords';
import { useEffect, useState } from 'react';
import { SIMPLE_MODE } from '../config/uiSwitches';
import LoadingSpinner from '../components/LoadingSpinner';
import { Link, useSearchParams } from 'react-router-dom';
import { TrendingUp, ChevronDown, Search, AlertTriangle, CheckCircle } from 'lucide-react';
import ConsensusBar from '../components/ConsensusBar';
import TickerLogo from '../components/TickerLogo';
import TickerLink from '../components/TickerLink';
import Footer from '../components/Footer';
import PageHeader from '../components/PageHeader';
import { getAllConsensus, getThemes, getSectors } from '../api';
import { pluralize } from '../utils/pluralize';
import useSEO from '../hooks/useSEO';
import { usePublicFlag } from '../hooks/usePublicFlag';

const SECTORS = [
  'All Sectors', 'Technology', 'Healthcare', 'Financial Services', 'Energy',
  'Consumer Cyclical', 'Consumer Defensive', 'Industrials', 'Communication Services',
  'Real Estate', 'Utilities', 'Basic Materials', 'Crypto',
];

const SORTS = [
  { key: 'count', label: SIMPLE_MODE ? 'Most calls' : 'Most Predictions' },
  { key: 'bullish', label: SIMPLE_MODE ? 'Most say up' : 'Most Bullish' },
  { key: 'bearish', label: SIMPLE_MODE ? 'Most say down' : 'Most Bearish' },
  { key: 'divided', label: SIMPLE_MODE ? 'Most split' : 'Most Divided' },
];

const TABS = [
  { key: 'all', label: SIMPLE_MODE ? 'All stocks' : 'All Tickers', icon: TrendingUp },
  { key: 'divided', label: SIMPLE_MODE ? 'Split' : 'Most Divided', icon: AlertTriangle },
  { key: 'strong', label: SIMPLE_MODE ? 'Agree' : 'Strongest Consensus', icon: CheckCircle },
];

export default function Consensus() {
  const heroEnabled = usePublicFlag('homepage_hero');
  useSEO({
    title: 'Stock Consensus — Bull vs Bear Analyst Ratings | Eidolum',
    description: 'Bull, bear, and hold consensus for every stock, scored against reality. 5,700+ analysts, YouTubers and X accounts tracked. See what they say about any ticker.',
    url: 'https://www.eidolum.com/consensus',
    jsonLd: {
      '@context': 'https://schema.org',
      '@type': 'CollectionPage',
      name: 'Stock Consensus — Bull vs Bear Analyst Ratings',
      description: 'Bull, bear, and hold consensus for every stock, scored against reality.',
      url: 'https://eidolum.com/consensus',
    },
  });

  const [searchParams, setSearchParams] = useSearchParams();
  const [data, setData] = useState([]);
  const [loading, setLoading] = useState(true);
  // Seed the sector filter from ?sector=… so click-throughs from the
  // Discover "Top by Sector" cards land on the right filter. Validate
  // against the known list to ignore garbage values (e.g. ?sector=foo).
  const [sector, setSector] = useState(() => {
    const fromUrl = searchParams.get('sector');
    return fromUrl && SECTORS.includes(fromUrl) ? fromUrl : 'All Sectors';
  });
  // Product-theme filter (?theme=<slug>). The slug list comes from
  // /api/themes (empty while ENABLE_PRODUCT_THEMES is off, which also
  // hides the dropdown). URL value is validated once the list loads.
  const [themes, setThemes] = useState([]);
  const [theme, setTheme] = useState(() => searchParams.get('theme') || '');
  const [sort, setSort] = useState('count');
  const [search, setSearch] = useState('');
  const [tab, setTab] = useState('all');

  useEffect(() => {
    getThemes()
      .then(t => setThemes(Array.isArray(t) ? t : []))
      .catch(() => setThemes([]));
  }, []);

  // Sector explainers for the dynamic header. Non-blocking: until the
  // list loads the header shows just the sector name (no placeholder).
  const [sectorsList, setSectorsList] = useState([]);
  useEffect(() => {
    getSectors()
      .then(s => setSectorsList(Array.isArray(s) ? s : []))
      .catch(() => setSectorsList([]));
  }, []);

  // Drop a garbage/disabled ?theme= once the real slug list is known.
  useEffect(() => {
    if (theme && themes.length > 0 && !themes.some(t => t.slug === theme)) {
      setTheme('');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [themes]);

  // Keep the URL in sync when the user changes the dropdown — makes
  // the filtered view linkable, refresh-stable, and back-button-aware.
  // `replace: true` avoids polluting browser history with every change.
  useEffect(() => {
    const next = new URLSearchParams(searchParams);
    if (sector === 'All Sectors') next.delete('sector');
    else next.set('sector', sector);
    if (!theme) next.delete('theme');
    else next.set('theme', theme);
    if (next.toString() !== searchParams.toString()) {
      setSearchParams(next, { replace: true });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sector, theme]);

  useEffect(() => {
    setLoading(true);
    const params = {};
    if (sector !== 'All Sectors') params.sector = sector;
    if (theme) params.theme = theme;
    if (sort !== 'count') params.sort = sort;
    getAllConsensus(params).then(setData).catch(() => setData([])).finally(() => setLoading(false));
  }, [sector, theme, sort]);

  // Filter by search + tab
  let display = data;
  if (search.trim()) {
    const q = search.toLowerCase();
    display = display.filter(c => c.ticker.toLowerCase().includes(q) || (c.company_name && c.company_name.toLowerCase().includes(q)));
  }
  if (tab === 'divided') {
    display = display.filter(c => c.bullish_percentage >= 40 && c.bullish_percentage <= 60);
  } else if (tab === 'strong') {
    display = display.filter(c => c.bullish_percentage >= 80 || c.bullish_percentage <= 20);
  }

  // Dynamic header: an active Product filter retitles the page to the
  // theme name + its explainer; else an active Sector does the same;
  // else the generic Verdict header. Product wins over Sector when both
  // are selected (more specific — the data is ANDed either way).
  // No-fake-data: a missing description just omits the subtitle.
  const activeTheme = theme ? themes.find(t => t.slug === theme) : null;
  const activeSectorName = !activeTheme && sector !== 'All Sectors' ? sector : null;
  const activeSectorDesc = activeSectorName
    ? (sectorsList.find(s => s.sector === activeSectorName)?.description || '')
    : '';

  return (
    <div>
      <PageHeader
        eyebrow={activeTheme ? 'Product' : activeSectorName ? 'Sector' : undefined}
        title={activeTheme
          ? activeTheme.name
          : activeSectorName
            ? activeSectorName
            : (SIMPLE_MODE ? 'What analysts say' : heroEnabled ? 'The Verdict' : 'Consensus')}
        subtitle={activeTheme
          ? (activeTheme.description || undefined)
          : activeSectorName
            ? (activeSectorDesc || undefined)
            : (heroEnabled
                ? 'Up, down or hold: what analysts say about every stock.'
                : 'What Wall Street thinks about every stock.')}
        watermark={heroEnabled}
      />
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pb-6 sm:pb-10">

        {/* Filter row */}
        <div className="flex flex-wrap items-center gap-2 mb-4 min-w-0">
          {/* Search */}
          <div className="relative w-full sm:w-auto sm:flex-1 sm:max-w-[200px]">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted" />
            <input type="text" value={search} onChange={e => setSearch(e.target.value)}
              placeholder="Search a stock..."
              className="w-full pl-9 pr-3 py-2 bg-surface border border-border rounded-lg text-text-primary placeholder:text-muted focus:outline-none focus:border-accent/50 text-sm font-mono" />
          </div>

          {/* Sector dropdown */}
          <div className="relative">
            <select value={sector} onChange={e => setSector(e.target.value)}
              className="appearance-none bg-surface border border-border rounded-lg px-3 py-2 pr-8 text-sm text-text-primary focus:outline-none focus:border-accent/50 cursor-pointer">
              {SECTORS.map(s => <option key={s} value={s}>{s === 'All Sectors' ? 'All industries' : s}</option>)}
            </select>
            <ChevronDown className="absolute right-2 top-1/2 -translate-y-1/2 w-4 h-4 text-muted pointer-events-none" />
          </div>

          {/* Product dropdown — only when themes exist (flag on + seeded) */}
          {themes.length > 0 && (
            <div className="relative">
              <select value={theme} onChange={e => setTheme(e.target.value)}
                className="appearance-none bg-surface border border-border rounded-lg px-3 py-2 pr-8 text-sm text-text-primary focus:outline-none focus:border-accent/50 cursor-pointer">
                <option value="">All Products</option>
                {themes.map(t => <option key={t.slug} value={t.slug}>{t.name}</option>)}
              </select>
              <ChevronDown className="absolute right-2 top-1/2 -translate-y-1/2 w-4 h-4 text-muted pointer-events-none" />
            </div>
          )}

          {/* Sort dropdown */}
          <div className="relative">
            <select value={sort} onChange={e => setSort(e.target.value)}
              className="appearance-none bg-surface border border-border rounded-lg px-3 py-2 pr-8 text-sm text-text-primary focus:outline-none focus:border-accent/50 cursor-pointer">
              {SORTS.map(s => <option key={s.key} value={s.key}>{s.label}</option>)}
            </select>
            <ChevronDown className="absolute right-2 top-1/2 -translate-y-1/2 w-4 h-4 text-muted pointer-events-none" />
          </div>
        </div>

        {/* Tabs */}
        <div className="flex items-center gap-1 mb-6 bg-surface border border-border rounded-xl p-1 w-full sm:w-fit overflow-x-auto pills-scroll">
          {TABS.map(({ key, label, icon: Icon }) => (
            <button key={key} onClick={() => setTab(key)}
              className={`flex items-center gap-1.5 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${
                tab === key
                  ? 'bg-accent/10 text-accent border border-accent/20'
                  : 'text-text-secondary hover:text-text-primary'
              }`}>
              <Icon className="w-3.5 h-3.5" /> {label}
            </button>
          ))}
        </div>

        {/* Tab headers */}
        {tab === 'divided' && display.length > 0 && (
          <p className="text-text-secondary text-sm mb-4">Analysts can't agree on these stocks — split between 40-60% bull/bear.</p>
        )}
        {tab === 'strong' && display.length > 0 && (
          <p className="text-text-secondary text-sm mb-4">Wall Street overwhelmingly agrees on these — 80%+ in one direction.</p>
        )}

        {/* Loading */}
        {loading && (
          <div className="flex items-center justify-center py-16"><LoadingSpinner size="lg" /></div>
        )}

        {/* Empty */}
        {!loading && display.length === 0 && (
          <div className="text-center py-16">
            <p className="text-text-secondary">
              {search
                ? `No answer for "${search}" yet: not enough analysts talked about it.`
                : 'Nothing here. Try a wider filter.'}
            </p>
            <p className="text-muted text-sm mt-1">A stock shows up here once at least 5 analysts made a call on it.</p>
          </div>
        )}

        {/* Grid */}
        {!loading && (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {display.map(c => (
              <Link key={c.ticker} to={`/asset/${c.ticker}`} className="card hover:bg-surface-2 transition-colors">
                <div className="flex items-center justify-between mb-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <TickerLogo ticker={c.ticker} logoUrl={c.logo_url} size={28} className="shrink-0" />
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono text-accent font-bold text-lg shrink-0">{c.ticker}</span>
                        {c.company_name && (
                          <span className="text-text-secondary text-sm truncate" title={c.company_name}>{c.company_name}</span>
                        )}
                      </div>
                      {c.sector && c.sector !== 'Other' && (
                        <span className="text-[9px] font-bold uppercase tracking-wide px-1.5 py-0.5 rounded-full bg-accent/10 text-accent border border-accent/20 inline-block mt-0.5">
                          {c.sector}
                        </span>
                      )}
                    </div>
                  </div>
                  <span className="text-muted text-xs font-mono shrink-0 ml-2">{pluralize(c.total_predictions, 'call')}</span>
                </div>
                <ConsensusBar bullish={c.bullish_count} bearish={c.bearish_count} neutral={c.neutral_count || 0} />
                {c.top_caller && (
                  <div className="mt-2 text-[10px] text-muted truncate">
                    Best record among them: <span className="text-accent">{c.top_caller}</span>
                    <span className="font-mono ml-1">({wp(c.top_caller_accuracy)}%)</span>
                  </div>
                )}
              </Link>
            ))}
          </div>
        )}
      </div>
      <Footer />
    </div>
  );
}
