import { pw, GOOD_PCT } from '../constants/plainWords';
import React, { useEffect, useState, useRef } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { ChevronDown, Filter, Trophy, Flame, Clock } from 'lucide-react';
import useSEO from '../hooks/useSEO';
import LoadingSpinner from '../components/LoadingSpinner';
import Footer from '../components/Footer';
import PageHeader from '../components/PageHeader';
import DataFreshness from '../components/DataFreshness';
import MiniPieChart from '../components/MiniPieChart';
import InfoTip from '../components/InfoTip';
import PlatformBadge from '../components/PlatformBadge';
import { getSourceBadgeKey } from '../utils/getSourceBadgeKey';
import { useFeatures } from '../context/FeatureContext';
import RankBadge from '../components/RankBadge';
import StreakBadge from '../components/StreakBadge';
import LeaderboardCard from '../components/LeaderboardCard';
import { plainReturns } from '../components/simple/SimpleBits';
import FollowButton from '../components/FollowButton';
import SectionHeader from '../components/SectionHeader';
import { getLeaderboard, getAvailableTimeframes } from '../api';
import RecordTag from '../components/RecordTag';
import { HIDE_COMMUNITY, SIMPLE_MODE } from '../config/uiSwitches';

// Ship #13B Bug 13: all 11 Morningstar sectors. Real Estate /
// Utilities / Basic Materials were missing before so there was no way
// to filter the leaderboard down to forecasters strong in those
// sectors even though the backend indexed them. "Crypto" stays as a
// display bucket outside the Morningstar 11 because we still track
// crypto-only calls.
const SECTORS = ['All', 'Technology', 'Healthcare', 'Financial Services', 'Consumer Cyclical', 'Consumer Defensive', 'Energy', 'Industrials', 'Communication Services', 'Real Estate', 'Utilities', 'Basic Materials', 'Crypto'];
const DIRECTIONS = ['All', 'bullish', 'bearish', 'neutral'];

const SHORT_SECTOR = {
  'Technology': 'Tech', 'Financial Services': 'Finance',
  'Communication Services': 'Comms', 'Consumer Cyclical': 'Consumer',
  'Consumer Defensive': 'Consumer Def.', 'Basic Materials': 'Materials',
  'Commercial Services & Supplies': 'Commercial Svcs',
  'Diversified Consumer Services': 'Consumer Svcs',
};

// The 3-month return is averaged over calls to rise (or to fall) whose 3
// months are up. That count can be larger than the checked calls next to it:
// a 1-year call is measured at 3 months long before it is checked.
function alphaCallsLabel(f) {
  return `${f.alpha_calls} ${f.alpha_direction === 'bearish' ? 'calls to fall' : 'calls to rise'}`;
}

// DORMANT badge hidden — many "dormant" forecasters publish constantly
// but our classifier can't extract predictions from their content style
// (TA, personal-finance commentary). The badge implied inactivity when
// the real story is content-type mismatch. is_dormant data and the
// "Show dormant" filter toggle still work — only the visual is hidden.
function DormantBadge() {
  return null;
}

function SectorBadge({ sector, accuracy, count, onClick }) {
  const color = accuracy >= 60 ? '#00c896' : accuracy >= 30 ? '#e5a100' : '#ef4444';
  const label = SHORT_SECTOR[sector] || sector;
  const correct = count > 0 ? Math.round(accuracy * count / 100) : 0;
  // Long sector labels (e.g. "MOTOR VEHICLES & PASSENGER CAR BODIES") used to
  // overflow into the Watch column. Split the pill into a truncating label
  // span and an always-visible ratio span so the N/M number is never cut off.
  return (
    <span
      className={`inline-flex items-center gap-1 max-w-full overflow-hidden px-2 py-0.5 rounded text-[11px] font-mono font-medium ${onClick ? 'cursor-pointer hover:brightness-125 transition-all' : ''}`}
      style={{ backgroundColor: `${color}15`, color, border: `1px solid ${color}30` }}
      title={`${sector}: ${correct}/${count}${onClick ? ' — click to filter' : ''}`}
      onClick={onClick ? (e) => { e.preventDefault(); e.stopPropagation(); onClick(sector); } : undefined}>
      <span className="truncate min-w-0">{label}:</span>
      <span className="flex-shrink-0">{correct}/{count}</span>
    </span>
  );
}

const TABS = [
  // Simple mode (2026-12): same three tabs, plain names.
  { key: 'alltime', label: SIMPLE_MODE ? 'Best' : 'Top Ranked', mobileLabel: SIMPLE_MODE ? 'Best' : 'Top', icon: Trophy },
  { key: 'week', label: SIMPLE_MODE ? 'This week' : 'New Calls', mobileLabel: SIMPLE_MODE ? 'This week' : 'New', icon: Flame },
  { key: 'recent', label: SIMPLE_MODE ? 'Just checked' : 'Recently Scored', mobileLabel: SIMPLE_MODE ? 'Checked' : 'Recent', icon: Clock },
];

const METRICS = [
  // `label` is the full desktop column-header label; `pillLabel` is the short
  // form used by the mobile segmented selector (the desktop dropdown still
  // renders `label`, so "Alpha vs S&P 500" stays intact there).
  // Order = dropdown order. Alpha is first because it is the default ranking.
  { key: 'alpha', label: SIMPLE_MODE ? 'Their stocks, 3 months later' : 'Alpha vs S&P 500', shortLabel: SIMPLE_MODE ? 'their stocks, 3 months later' : 'alpha vs S&P 500', pillLabel: SIMPLE_MODE ? 'Stocks rose' : 'Alpha' },
  { key: 'hit_rate', label: SIMPLE_MODE ? 'How often right' : 'Hit Rate', shortLabel: SIMPLE_MODE ? 'how often right' : 'hit rate', pillLabel: SIMPLE_MODE ? 'Right' : 'Hit Rate' },
  { key: 'avg_return', label: SIMPLE_MODE ? 'Average gain per call' : 'Avg Return', shortLabel: SIMPLE_MODE ? 'average gain per call' : 'avg return', pillLabel: SIMPLE_MODE ? 'Gain per call' : 'Avg Return' },
];

// What each ranking means, in plain words. Shown above the list so nobody has
// to guess why the order changed. `rankedBy` comes from the API rows: the
// backend falls back to accuracy when a view has too little price history to
// rank by alpha, and the copy must say what is actually on screen.
// 2026-12-22: most of a "best" list can read "Weak record" (the order is the
// stocks' rise, the tag is the whole record), so the note says why once.
const TAG_NOTE = ' The tag next to a name judges their whole record, so a high place can still read "Weak record".';

function rankingNote(metric, rankedBy, direction) {
  if (SIMPLE_MODE && metric === 'alpha' && rankedBy === 'alpha') {
    const fall = direction === 'bearish';
    return (fall
      ? 'Average move of the stocks each expert said would fall, 3 months after each call, next to the S&P 500 in the same 3 months (last 2 years). '
      : 'How much the stocks each expert said would rise went up, on average, 3 months after each call (last 2 years). ')
      + 'Longer records and a bigger lead over the S&P 500 come first, so a bigger number can sit lower.';
  }
  if (metric === 'alpha') {
    if (rankedBy === 'alpha') {
      const side = direction === 'bearish' ? 'bearish' : 'bullish';
      return `Ranked by alpha: how much each forecaster's ${side} calls beat the S&P 500 over the 13 weeks after the call, on average, across their calls from the last 2 years. Forecasters with only a few calls are ranked more cautiously. Accuracy is shown next to it for reference.`;
    }
    return SIMPLE_MODE
      ? 'Too few checked calls here to compare with the S&P 500, so this list is sorted by how often each expert was right.'
      : 'This view does not have enough price history to rank by alpha yet, so it is ranked by accuracy.';
  }
  if (metric === 'hit_rate') return 'Ranked by accuracy: how often each forecaster\'s calls came true.';
  return null;
}

function getMetricValue(f, metricKey) {
  if (metricKey === 'avg_return') {
    const v = f.avg_return ?? 0;
    return { text: `${v >= 0 ? '+' : ''}${v.toFixed(0).replace(/^-0$/, "0")}%`, positive: v >= 0 };
  }
  if (metricKey === 'alpha') {
    const v = f.alpha ?? 0;
    // Simple mode shows the plain move of their stocks with the S&P 500 under
    // it (2026-12-16: "beat the S&P by X" was unclear). Green = beat the index.
    const p = SIMPLE_MODE ? plainReturns(f.avg_stock_return_13w, f.avg_sp500_return_13w) : null;
    if (p) return { text: `${p.stock >= 0 ? '+' : ''}${p.stock.toFixed(0).replace(/^-0$/, "0")}%`, positive: v >= 0, sub: `S&P 500 ${p.sp >= 0 ? '+' : ''}${p.sp.toFixed(0).replace(/^-0$/, "0")}%` + (f.alpha_calls ? ` · ${alphaCallsLabel(f)}` : '') };
    // alpha_calls = how many calls the average is built from (alpha-ranked rows only).
    return { text: `${v >= 0 ? '+' : ''}${v.toFixed(0).replace(/^-0$/, "0")}%`, positive: v >= 0, sub: f.alpha_calls ? alphaCallsLabel(f) : null };
  }
  // hit_rate
  return { text: `${f.correct_predictions}/${f.total_predictions}`, positive: true };
}

export default function Leaderboard() {
  const [data, setData] = useState([]);
  const navigate = useNavigate();
  // Insiders / Congress source pills are revealed only when the
  // ENABLE_INSIDER_CONGRESS_SOURCES flag is on (default off). The backend
  // source filter hard-gates on the same flag, so the pills are purely the
  // discoverable entry point.
  const features = useFeatures();
  // Ship #13B Bug 14: hydrate filter state from the URL once at mount
  // so a shared link like /leaderboard?sector=Technology&sort=accuracy
  // lands on the right filter state, then write every change back to
  // the URL so copy-link captures the current view.
  const [searchParams, setSearchParams] = useSearchParams();
  // Ship #14 — hover preview of last scored call. Gated on the same
  // hero flag as the other Ship #14 polish so it can ship behind one
  // kill switch.
  const [weekData, setWeekData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState(() => searchParams.get('tab') || 'alltime');
  const [emptyMessage, setEmptyMessage] = useState(null);
  const [sector, setSector] = useState(() => searchParams.get('sector') || 'All');
  const [direction, setDirection] = useState(() => searchParams.get('direction') || 'All');
  // The Eidolum 100 is canonically ranked by ALPHA (13-week return above the
  // S&P 500): the backtest showed past alpha predicts how a forecaster's next
  // calls do, and accuracy does not. Accuracy stays visible as its own column
  // and ?metric=hit_rate still ranks by it. The metric is driven ONLY by the
  // URL (?metric=) so a shared link is reproducible and every device defaults
  // identically — never from per-device localStorage, which made one browser
  // open on hit_rate and another on avg_return (different rankings for the
  // same list). Default: alpha.
  const [metric, setMetric] = useState(() => {
    const m = searchParams.get('metric');
    return METRICS.some(x => x.key === m) ? m : 'alpha';
  });
  const [metricOpen, setMetricOpen] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [expandedId, setExpandedId] = useState(null);
  const metricRef = useRef(null);
  // Hover-to-expand timers for the row breakdown panel.
  //  - hoverTimerRef (200ms): debounces OPEN so scroll-by hovers don't fire.
  //  - leaveTimerRef (150ms): debounces CLOSE so the cursor can cross the
  //    pixel gap between the main row and the breakdown row in the same
  //    React.Fragment without the panel flickering shut.
  // Both timers are shared across rows since only one row can be expanded
  // at a time. The setExpandedId(curr === id ? null : ...) guard inside
  // the leave callback keeps a freshly-hovered different row open even if
  // a previous row's leave timer fires after.
  const loadFailedRef = useRef(false);
  const hoverTimerRef = useRef(null);
  const leaveTimerRef = useRef(null);
  const expandOnHover = (id) => {
    clearTimeout(leaveTimerRef.current);
    clearTimeout(hoverTimerRef.current);
    hoverTimerRef.current = setTimeout(() => setExpandedId(id), 200);
  };
  const cancelExpandTimer = (id) => {
    clearTimeout(hoverTimerRef.current);
    leaveTimerRef.current = setTimeout(() => {
      setExpandedId(curr => (curr === id ? null : curr));
    }, 150);
  };
  const [timeframe, setTimeframe] = useState(() => searchParams.get('timeframe') || 'all');
  const [source, setSource] = useState(() => searchParams.get('source') || 'all');
  const [minPreds, setMinPreds] = useState(() => {
    // 30 is the server's own minimum on filtered accuracy lists (it steps
    // down to 20, then 10, when fewer than 10 names pass), so 30 sends
    // nothing; 10 asks for the short records explicitly. An old or unknown
    // min_preds in the URL falls back to 30 so the select stays in sync.
    const allowed = [10, 30, 50, 100];
    const fromUrl = Number(searchParams.get('min_preds'));
    return allowed.includes(fromUrl) ? fromUrl : 30;
  });
  // Toggle button removed; URL ?dormant=true bookmarks still honored as a read.
  const [showDormant] = useState(() => searchParams.get('dormant') === 'true');
  const [availableTf, setAvailableTf] = useState({ all: true, short: true, medium: true, long: true });

  // Ship #13B Bug 14: write current filter state back to the URL so
  // copy-link always captures the current view. Uses {replace:true}
  // to avoid polluting browser history on every dropdown change.
  useEffect(() => {
    const next = {};
    if (activeTab !== 'alltime') next.tab = activeTab;
    if (sector !== 'All') next.sector = sector;
    if (direction !== 'All') next.direction = direction;
    if (metric !== 'alpha') next.metric = metric;
    if (timeframe !== 'all') next.timeframe = timeframe;
    if (source !== 'all') next.source = source;
    if (minPreds !== 30) next.min_preds = String(minPreds);
    if (showDormant) next.dormant = 'true';
    setSearchParams(next, { replace: true });
  }, [activeTab, sector, direction, metric, timeframe, source, minPreds, showDormant, setSearchParams]);

  useEffect(() => {
    getAvailableTimeframes().then(tf => {
      setAvailableTf(tf);
      // Reset to 'all' if current selection became unavailable
      if (timeframe !== 'all' && !tf[timeframe]) setTimeframe('all');
    }).catch(() => {});
  }, []);

  useSEO({
    title: 'The Eidolum 100 — Analysts Who Beat the Market | Eidolum',
    description: 'Top 100 forecasters ranked by how much their calls beat the S&P 500, with accuracy alongside. Goldman Sachs to Reddit — see who beats the market.',
    url: 'https://www.eidolum.com/leaderboard',
    jsonLd: {
      '@context': 'https://schema.org',
      '@type': 'CollectionPage',
      name: 'The Eidolum 100 — Top Financial Forecasters',
      description: 'Top 100 financial forecasters ranked by how much their calls beat the S&P 500.',
      url: 'https://eidolum.com/leaderboard',
    },
  });

  // Scroll to top on any filter change
  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }, [activeTab, sector, direction, metric, timeframe, source, minPreds, showDormant]);

  function handleTabClick(key) {
    setActiveTab(key);
  }

  function buildParams() {
    const params = {};
    if (activeTab === 'week') { params.tab = 'week'; return params; }

    // Metric-based sort; recent keeps its own sort
    if (activeTab === 'recent') {
      params.sort = 'recent';
    } else {
      // Alpha is the API default (no sort param). Accuracy must be asked for.
      if (metric === 'avg_return') params.sort = 'avg_return';
      else if (metric === 'hit_rate') params.sort = 'accuracy';
    }

    if (sector !== 'All') params.sector = sector;
    if (direction !== 'All') params.direction = direction;
    if (timeframe !== 'all') params.timeframe = timeframe;
    if (source !== 'all') params.source = source;
    // Accuracy lists: 30 is the server's default (with its own step-down), so
    // it is only sent when it differs. The other rankings get the choice as
    // is; 30 there also steps down to 20 / 10 on a thin board.
    if (params.sort === 'accuracy' ? minPreds !== 30 : activeTab !== 'recent') params.min_predictions = minPreds;
    if (showDormant) params.include_dormant = 'true';
    return params;
  }

  useEffect(() => {
    setLoading(true);
    setEmptyMessage(null);
    const params = buildParams();
    getLeaderboard(params)
      .then(result => {
        loadFailedRef.current = false;
        if (activeTab === 'week' && result && !Array.isArray(result)) {
          setWeekData(result);
          setData(result.scored_this_week || []);
          setEmptyMessage(null);
        } else if (result && result.message && result.forecasters) {
          setWeekData(null);
          setData([]);
          setEmptyMessage(result.message);
        } else {
          setWeekData(null);
          const arr = Array.isArray(result) ? result : [];
          setData(arr);
          if (arr.length === 0) {
            const hasFilter = sector !== 'All' || direction !== 'All' || timeframe !== 'all' || source !== 'all' || minPreds !== 30;
            setEmptyMessage(hasFilter
              ? "The market hasn\u2019t graded anyone in this category. Yet. Try broadening your selection."
              : 'The leaderboard is still being written \u2014 the market is scoring calls as we speak.');
          } else {
            setEmptyMessage(null);
          }
        }
      })
      .catch(() => {
        // Usually a 503 "still being built" for a rare filter mix after a
        // restart: the server finishes it in the background within seconds.
        loadFailedRef.current = true;
        setEmptyMessage('Getting this list ready. One moment...');
      })
      .finally(() => setLoading(false));
  }, [activeTab, sector, direction, metric, timeframe, source, minPreds, showDormant]);

  // Auto-retry while the leaderboard is empty. After a failed load (a board
  // the server is still building) try again after 4, 8 and 15 s, then every
  // 30 s; an empty but successful answer keeps the 30 s pace. 2026-12-23: a
  // sector + source mix answered 503 on the first visit and the page waited
  // 30 s, though the board was ready a few seconds later.
  useEffect(() => {
    if (!emptyMessage || loading) return;
    const quick = loadFailedRef.current;
    let n = 0;
    let stopped = false;
    let timer;
    const delay = () => (quick ? ([4000, 8000, 15000][n] ?? 30000) : 30000);
    const tick = () => {
      getLeaderboard(buildParams())
        .then(result => {
          if (stopped || (result && result.message && result.forecasters)) return;
          const arr = Array.isArray(result) ? result : (result?.scored_this_week || []);
          if (arr.length > 0) {
            loadFailedRef.current = false;
            if (activeTab === 'week') setWeekData(result);
            setData(arr);
            setEmptyMessage(null);
          }
        })
        .catch(() => {})
        .finally(() => {
          if (stopped) return;
          n += 1;
          timer = setTimeout(tick, delay());
        });
    };
    timer = setTimeout(tick, delay());
    return () => { stopped = true; clearTimeout(timer); };
  }, [emptyMessage, loading, activeTab, sector, direction, metric, timeframe, source]);

  // Close metric dropdown on outside click
  useEffect(() => {
    function handleClick(e) {
      if (metricRef.current && !metricRef.current.contains(e.target)) setMetricOpen(false);
    }
    document.addEventListener('mousedown', handleClick);
    return () => document.removeEventListener('mousedown', handleClick);
  }, []);

  // What the rows on screen are actually ranked by (see rankingNote).
  const rankedBy = data[0]?.ranked_by === 'alpha' ? 'alpha' : 'accuracy';
  const rankedByAlpha = metric === 'alpha' && (loading || rankedBy === 'alpha');
  // When the API had to fall back to accuracy, the rows carry no S&P number:
  // show how often each expert was right instead of a column of "+0%".
  // Phone filter panel: closed by default so the list starts on the first screen.
  const phoneHidden = filtersOpen ? '' : 'hidden sm:block';
  const activeFilterCount = [sector !== 'All', minPreds !== 30, source !== 'all', timeframe !== 'all'].filter(Boolean).length;
  const shownMetric = metric === 'alpha' && !loading && data.length > 0 && rankedBy !== 'alpha' ? 'hit_rate' : metric;
  const baseNote = activeTab === 'alltime' && !loading && data.length > 0
    ? rankingNote(metric, rankedBy, direction)
    : null;
  const note = baseNote && SIMPLE_MODE ? baseNote + TAG_NOTE : baseNote;

  return (
    <div>
      <style>{`@keyframes leaderboardFadeIn { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: translateY(0); } }`}</style>
      <PageHeader title={SIMPLE_MODE ? 'Experts' : 'The Eidolum 100'} subtitle={SIMPLE_MODE
        ? 'How much the stocks each expert picked went up. Every call checked against real prices.'
        : rankedByAlpha
        ? 'The top 100 financial forecasters, ranked by how much their calls beat the S&P 500.'
        : 'The top 100 financial forecasters, ranked against real market data.'} watermark>
        {/* Phone: one short line so the list stays on the first screen. */}
        <div className="sm:hidden -mt-4 mb-4"><DataFreshness align="left" compact /></div>
        <div className="hidden sm:block -mt-4 mb-6"><DataFreshness align="left" /></div>
      </PageHeader>
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pb-6 sm:pb-10">

        {/* Tabs — horizontal scroll on mobile */}
        <div className="flex items-center gap-1 mb-4 sm:mb-6 bg-surface border border-border rounded-xl p-1 overflow-x-auto pills-scroll w-full sm:w-fit">
          {TABS.map(({ key, label, mobileLabel, icon: Icon }) => (
            <button
              key={key}
              onClick={() => handleTabClick(key)}
              className={`flex items-center gap-1 sm:gap-1.5 px-3 sm:px-4 py-2.5 sm:py-2 rounded-lg text-sm font-medium transition-colors whitespace-nowrap min-h-[44px] shrink-0 ${
                activeTab === key
                  ? 'bg-accent/10 text-accent border border-accent/20'
                  : 'text-text-secondary active:text-text-primary active:bg-surface-2'
              }`}
            >
              <Icon className="w-4 h-4" />
              <span className="sm:hidden">{mobileLabel}</span>
              <span className="hidden sm:inline">{label}</span>
            </button>
          ))}
        </div>

        {/* Filters — wraps to a second line when content exceeds viewport
            instead of horizontally scrolling. The previous overflow-x-auto +
            right-edge fade was clipping "Show dormant" on the right at 1280px. */}
        <div className="mb-4 sm:mb-6">
        <div className="flex flex-wrap items-center gap-2 pb-1">
              <Filter className="w-4 h-4 text-muted shrink-0 hidden sm:block" />

              {/* Phone: one "Filters" button instead of three rows of
                  dropdowns and pills before the first expert (2026-12-14). */}
              {activeTab !== 'week' && (
                <button
                  type="button"
                  onClick={() => setFiltersOpen(o => !o)}
                  aria-expanded={filtersOpen}
                  className="sm:hidden shrink-0 inline-flex items-center gap-1.5 bg-surface border border-border rounded-lg px-3 py-1.5 text-sm text-text-primary"
                >
                  <Filter className="w-4 h-4 text-muted" />
                  Filters{activeFilterCount > 0 ? ` (${activeFilterCount})` : ''}
                  <ChevronDown className={`w-4 h-4 text-muted transition-transform ${filtersOpen ? 'rotate-180' : ''}`} />
                </button>
              )}

              {/* Sector dropdown */}
              {activeTab !== 'week' && (
                <div className={`relative shrink-0 ${phoneHidden}`}>
                  <select
                    value={sector}
                    onChange={(e) => setSector(e.target.value)}
                    className="appearance-none bg-surface border border-border rounded-lg px-3 py-1.5 pr-8 text-sm text-text-primary focus:outline-none focus:border-accent/50 cursor-pointer"
                  >
                    {SECTORS.map((s) => (
                      <option key={s} value={s}>{s === 'All' ? 'All industries' : s}</option>
                    ))}
                  </select>
                  <ChevronDown className="absolute right-2 top-1/2 -translate-y-1/2 w-4 h-4 text-muted pointer-events-none" />
                </div>
              )}

              {/* Min Predictions dropdown */}
              {activeTab !== 'week' && (
                <div className={`relative shrink-0 ${phoneHidden}`}>
                  <select
                    value={minPreds}
                    onChange={(e) => setMinPreds(Number(e.target.value))}
                    className="appearance-none bg-surface border border-border rounded-lg px-3 py-1.5 pr-8 text-sm text-text-primary focus:outline-none focus:border-accent/50 cursor-pointer"
                  >
                    {[10, 30, 50, 100].map(n => (
                      <option key={n} value={n}>{n}+ calls</option>
                    ))}
                  </select>
                  <ChevronDown className="absolute right-2 top-1/2 -translate-y-1/2 w-4 h-4 text-muted pointer-events-none" />
                </div>
              )}

              {/* Metric selector (mobile/tablet only — desktop ≥1024px uses the
                  table's column-header dropdown). Same control/markup/styling
                  as the min-calls dropdown to its left, so the two sit on one
                  row and look identical. Reads/writes the SAME URL-driven
                  `metric` state: Avg Return → ?metric=avg_return, Alpha →
                  ?metric=alpha, Hit Rate → canonical URL (param dropped). */}
              {activeTab !== 'week' && (
                <div className="relative shrink-0 lg:hidden">
                  <select
                    value={metric}
                    onChange={(e) => setMetric(e.target.value)}
                    className="appearance-none bg-surface border border-border rounded-lg px-3 py-1.5 pr-8 text-sm text-text-primary focus:outline-none focus:border-accent/50 cursor-pointer"
                  >
                    {METRICS.map(m => (
                      <option key={m.key} value={m.key}>{m.pillLabel}</option>
                    ))}
                  </select>
                  <ChevronDown className="absolute right-2 top-1/2 -translate-y-1/2 w-4 h-4 text-muted pointer-events-none" />
                </div>
              )}
              {activeTab !== 'week' && (
                <span className="lg:hidden shrink-0 inline-flex items-center -ml-1">
                  <InfoTip term={SIMPLE_MODE && metric === 'alpha' ? 'stocks_rose' : metric} size={14} />
                </span>
              )}

              {/* Source filter */}
              {activeTab !== 'week' && (
                <div className={`flex-wrap gap-1 shrink-0 ${filtersOpen ? 'flex' : 'hidden sm:flex'}`}>
                  {[
                    { key: 'all', label: 'All Sources' },
                    { key: 'wallst', label: 'Wall St', color: '#3b82f6' },
                    { key: 'youtube', label: 'YouTube', color: '#FF0000' },
                    // X brand is black/white; neutral gray stays visible in
                    // both themes (black pill vanishes on dark, white on light).
                    { key: 'x', label: 'X', color: '#8b98a5' },
                    ...(HIDE_COMMUNITY ? [] : [{ key: 'community', label: 'Community', color: '#34d399' }]),
                    // StockTwits intentionally hidden: coverage too sparse to
                    // surface. ?source=stocktwits still works — the backend
                    // filter is untouched, only the pill is hidden.
                    // Insiders / Congress: revealed only behind the
                    // ENABLE_INSIDER_CONGRESS_SOURCES flag (default off).
                    ...(features?.insider_congress_sources ? [
                      { key: 'insider', label: 'Insiders', color: '#7c3aed' },
                      { key: 'congress', label: 'Congress', color: '#6366f1' },
                    ] : []),
                  ].map(s => (
                    <button key={s.key} onClick={() => setSource(s.key)}
                      className={`px-2.5 py-1 rounded text-[11px] font-semibold transition-colors ${
                        source === s.key
                          ? 'border'
                          : 'bg-surface-2 text-muted border border-border'
                      }`}
                      style={source === s.key && s.color
                        ? { backgroundColor: `${s.color}20`, color: s.color, borderColor: `${s.color}50` }
                        : source === s.key
                        ? { backgroundColor: 'rgba(var(--accent-rgb, 212, 168, 67), 0.15)', color: 'var(--accent)', borderColor: 'rgba(var(--accent-rgb, 212, 168, 67), 0.3)' }
                        : undefined}>
                      {s.label}
                    </button>
                  ))}
                </div>
              )}

              {/* Timeframe filter — labelled HORIZON to avoid collision
                  with the "Top Ranked / New Calls / Recently Scored" pills. */}
              {activeTab !== 'week' && (
                <div className={`items-center gap-1 shrink-0 ${filtersOpen ? 'flex' : 'hidden sm:flex'}`}>
                  <span className="text-[10px] uppercase tracking-wider text-muted mr-1 hidden sm:inline-flex items-center gap-1">Time frame <InfoTip term="horizon" size={11} /></span>
                  {[
                    { key: 'all', label: 'All', tip: 'Calls of any length' },
                    { key: 'short', label: 'Short', tip: 'Calls of up to 3 months' },
                    { key: 'medium', label: 'Medium', tip: 'Calls of 3 months to a year' },
                    { key: 'long', label: 'Long', tip: 'Calls of a year or more' },
                  ].filter(tf => tf.key === 'all' || availableTf[tf.key]).map(tf => (
                    <button key={tf.key} onClick={() => setTimeframe(tf.key)} title={tf.tip}
                      className={`px-2.5 py-1 rounded text-[11px] font-semibold transition-colors ${
                        timeframe === tf.key
                          ? 'bg-accent/15 text-accent border border-accent/30'
                          : 'bg-surface-2 text-muted border border-border'
                      }`}>
                      {tf.label}
                    </button>
                  ))}
                </div>
              )}

              {activeTab === 'week' && (
                <span className="text-muted text-xs font-mono ml-1 sm:ml-2 shrink-0">
                  Resets Monday
                </span>
              )}
            </div>
          </div>

            {/* A thin board that went below the chosen minimum says so. */}
            {!loading && activeTab !== 'week' && data[0]?.min_calls_note && (
              <p className="text-xs text-muted px-1 pb-2 leading-relaxed">{data[0].min_calls_note}</p>
            )}

            {/* Loading */}
            {loading ? (
              <div className="flex items-center justify-center py-20">
                <LoadingSpinner size="lg" />
              </div>
            ) : emptyMessage && activeTab !== 'week' ? (
              <div className="card text-center py-12">
                <p className="text-text-secondary text-base">{emptyMessage}</p>
              </div>
            ) : activeTab === 'week' ? (
              <WeekView weekData={weekData} data={data} />
            ) : (
              <>
                {note && (
                  <p className="text-muted text-xs sm:text-[13px] leading-relaxed mb-3 sm:mb-4 max-w-3xl" data-testid="lb-ranking-note">
                    {note}
                  </p>
                )}
                {/* Mobile: card list */}
                <div className="lg:hidden space-y-3" key={metric}>
                  {data.map((f, idx) => (
                    <div key={f.id} style={{ animation: `leaderboardFadeIn 0.3s ease-out ${idx * 0.03}s both` }}>
                      <LeaderboardCard forecaster={f} metric={shownMetric} onSectorClick={setSector} />
                    </div>
                  ))}
                </div>

                {/* Tablet+: table */}
                <div className="hidden lg:block card overflow-hidden p-0">
                  <div className="overflow-x-auto">
                    <table className="w-full">
                      <thead>
                        <tr className="text-left text-muted uppercase border-b border-border" style={{ fontSize: '0.72rem', letterSpacing: '0.06em', fontWeight: 500 }}>
                          <th className="px-3 py-3 w-16">Rank</th>
                          <th className="px-3 py-3"><span className="inline-flex items-center gap-1">{SIMPLE_MODE ? 'Expert' : 'Forecaster'} <InfoTip term="proven_record" size={11} /></span></th>
                          <th className="px-3 py-3 text-right"><span className="inline-flex items-center gap-1">{SIMPLE_MODE ? 'Right' : 'Accuracy'} <InfoTip term="accuracy" size={11} /></span></th>
                          <th className="px-3 py-3 text-center hidden lg:table-cell w-14"><span className="inline-flex items-center gap-1">{SIMPLE_MODE ? 'Up / down' : 'Direction'} <InfoTip term="direction" size={11} /></span></th>
                          <th className="px-3 py-3 text-right">
                            <div className="relative inline-block" ref={metricRef}>
                              <button
                                onClick={(e) => { e.stopPropagation(); setMetricOpen(!metricOpen); }}
                                className="inline-flex items-center gap-1 hover:text-accent transition-colors cursor-pointer text-accent font-semibold"
                              >
                                {METRICS.find(m => m.key === shownMetric)?.label}
                                <ChevronDown className={`w-3 h-3 transition-transform ${metricOpen ? 'rotate-180' : ''}`} />
                              </button>
                              <InfoTip term={metric} size={11} className="ml-1" />
                              {metricOpen && (
                                <div className="absolute right-0 top-full mt-1 bg-surface border border-accent/20 rounded-lg shadow-lg z-50 min-w-[180px] py-1">
                                  {METRICS.map(m => (
                                    <button
                                      key={m.key}
                                      onClick={(e) => { e.stopPropagation(); setMetric(m.key); setMetricOpen(false); }}
                                      className={`block w-full text-left px-3 py-2 text-xs font-normal normal-case tracking-normal ${
                                        metric === m.key ? 'text-accent bg-accent/10' : 'text-text-secondary hover:text-text-primary hover:bg-surface-2'
                                      }`}
                                    >
                                      {m.label}
                                    </button>
                                  ))}
                                </div>
                              )}
                            </div>
                          </th>
                          <th className="px-3 py-3 text-right">{SIMPLE_MODE ? 'Calls' : 'Predictions'}</th>
                          <th className="px-3 py-3 text-center hidden xl:table-cell w-16"><span className="inline-flex items-center gap-1">In a row <InfoTip term="streak" size={11} /></span></th>
                          <th className="px-3 py-3 hidden xl:table-cell w-[180px]">{SIMPLE_MODE ? 'Best at' : 'Top Sector'}</th>
                          <th className="px-2 py-3 text-center hidden lg:table-cell w-14">Follow</th>
                        </tr>
                      </thead>
                      <tbody key={metric}>
                        {data.map((f, idx) => (
                          <React.Fragment key={f.id}>
                          <tr className="border-b border-border/50 transition-colors hover:bg-surface-2/30"
                            onFocus={() => setExpandedId(f.id)}
                            data-testid="lb-row"
                            style={{ animation: `leaderboardFadeIn 0.3s ease-out ${idx * 0.02}s both` }}>
                            <td className="px-3 py-4"><RankBadge rank={f.rank} movement={f.rank_movement} /></td>
                            <td className="px-3 py-3">
                              <div className="flex items-center gap-1.5 flex-wrap">
                                {/* Name + platform badge wrap as ONE unit: the
                                    badge labels the person, not the metric
                                    columns to the right. */}
                                <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
                                  <Link to={f.slug ? `/analyst/${f.slug}` : `/forecaster/${f.id}`} className="font-medium text-[0.93rem] hover:text-accent transition-colors">
                                    {f.name}
                                  </Link>
                                  <PlatformBadge platform={getSourceBadgeKey(f)} />
                                </span>
                                <RecordTag block={f.whole_record} />
                                <DormantBadge visible={f.is_dormant} />
                              </div>
                              {f.firm ? (
                                <div className="text-muted text-xs">{f.firm}</div>
                              ) : (getSourceBadgeKey(f) !== 'institutional' && f.handle && (
                                <div className="text-muted text-xs font-mono">{f.handle}</div>
                              ))}
                            </td>
                            <td className="px-3 py-3 text-right">
                              <div className="flex items-center justify-end gap-1.5">
                                {f.total_predictions > 0 && (
                                  <div className="hidden lg:block flex-shrink-0 cursor-pointer hover:opacity-80"
                                    onMouseEnter={() => expandOnHover(f.id)}
                                    onMouseLeave={() => cancelExpandTimer(f.id)}
                                    onClick={(e) => { e.preventDefault(); e.stopPropagation(); setExpandedId(expandedId === f.id ? null : f.id); }}>
                                    <MiniPieChart
                                      hits={f.hits || 0} nears={f.nears || 0} misses={f.misses || 0}
                                      pending={f.pending_count || 0}
                                      correct={f.correct_predictions || 0}
                                      incorrect={Math.max(0, (f.total_predictions || 0) - (f.correct_predictions || 0))}
                                      size={24}
                                    />
                                  </div>
                                )}
                                <span className={`font-mono tnum font-medium ${f.total_predictions === 0 ? 'text-muted' : f.accuracy_rate >= GOOD_PCT ? 'text-positive' : 'text-negative'}`} style={{ letterSpacing: '-0.01em' }}>
                                  {f.total_predictions === 0 ? '—' : `${f.accuracy_rate.toFixed(0).replace(/^-0$/, "0")}%`}
                                </span>
                              </div>
                            </td>
                            <td className="px-3 py-3 text-center hidden lg:table-cell">
                              {(f.bullish_count > 0 || f.bearish_count > 0 || f.neutral_count > 0) && (
                                <div className="cursor-pointer hover:opacity-80 inline-block"
                                  onMouseEnter={() => expandOnHover(f.id)}
                                  onMouseLeave={() => cancelExpandTimer(f.id)}
                                  onClick={(e) => { e.preventDefault(); e.stopPropagation(); setExpandedId(expandedId === f.id ? null : f.id); }}>
                                  <MiniPieChart
                                    bullish={f.bullish_count || 0} bearish={f.bearish_count || 0}
                                    neutral={f.neutral_count || 0} size={24}
                                  />
                                </div>
                              )}
                            </td>
                            <td className="px-3 py-3 text-right">
                              {(() => {
                                if (f.total_predictions === 0) return <span className="font-mono text-muted">—</span>;
                                const mv = getMetricValue(f, shownMetric);
                                return (
                                  <>
                                    <span className={`font-mono tnum ${shownMetric === 'hit_rate' ? 'text-text-secondary' : mv.positive ? 'text-positive' : 'text-negative'}`}>{mv.text}</span>
                                    {mv.sub && <div className="text-muted text-[10px] font-mono">{mv.sub}</div>}
                                  </>
                                );
                              })()}
                            </td>
                            <td className="px-3 py-3 text-right">
                              <div className="font-mono tnum text-text-secondary text-sm">{f.evaluated_predictions}</div>
                              <div className="text-muted text-[10px] font-mono">{f.total_predictions === f.evaluated_predictions ? 'checked' : `${f.total_predictions} total`}</div>
                            </td>
                            <td className="px-3 py-3 text-center hidden xl:table-cell"><StreakBadge streak={f.streak} /></td>
                            <td className="px-3 py-3 hidden xl:table-cell w-[180px] max-w-[180px] overflow-hidden">
                              {f.sector_strengths?.[0] && (
                                <SectorBadge sector={f.sector_strengths[0].sector} accuracy={f.sector_strengths[0].accuracy} count={f.sector_strengths[0].count} onClick={setSector} />
                              )}
                            </td>
                            <td className="px-2 py-3 text-center hidden lg:table-cell">
                              <FollowButton forecaster={f} compact />
                            </td>
                          </tr>
                          {expandedId === f.id && (() => {
                            const hits = f.hits || f.correct_predictions || 0;
                            const nears = f.nears || 0;
                            const misses = f.misses || Math.max(0, (f.total_predictions || 0) - (f.correct_predictions || 0));
                            const pending = f.pending_count || 0;
                            const oTotal = hits + nears + misses;
                            const bull = f.bullish_count || 0;
                            const bear = f.bearish_count || 0;
                            const neut = f.neutral_count || 0;
                            const dTotal = bull + bear + neut;
                            const pct = (n, t) => t > 0 ? Math.round(n / t * 100) : 0;
                            return (
                              <tr>
                                <td colSpan={10} className="bg-surface-2/30 border-t border-accent/10 py-6 px-6">
                                  <div className="grid grid-cols-2 gap-8 max-w-lg mx-auto">
                                    <div>
                                      <div className="text-[10px] text-muted uppercase tracking-wider mb-3">{pw('Right vs wrong', 'Scoring Breakdown')}</div>
                                      <div className="flex items-start gap-4">
                                        <div
                                          onMouseEnter={() => expandOnHover(f.id)}
                                          onMouseLeave={() => cancelExpandTimer(f.id)}>
                                          <MiniPieChart hits={hits} nears={nears} misses={misses} pending={pending}
                                            correct={f.correct_predictions || 0} incorrect={misses} size={80} showCenter />
                                        </div>
                                        <div className="space-y-1.5 text-[11px]">
                                          {hits > 0 && <div className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-full" style={{backgroundColor:'#34d399'}} />{hits} {pw('right', 'Hits')} ({pct(hits, oTotal)}%)</div>}
                                          {nears > 0 && <div className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-full" style={{backgroundColor:'#fbbf24'}} />{nears} {pw('close', 'Nears')} ({pct(nears, oTotal)}%)</div>}
                                          {misses > 0 && <div className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-full" style={{backgroundColor:'#f87171'}} />{misses} {pw('wrong', 'Misses')} ({pct(misses, oTotal)}%)</div>}
                                          {pending > 0 && <div className="flex items-center gap-1.5 text-muted"><span className="w-2.5 h-2.5 rounded-full" style={{backgroundColor:'#6b7280'}} />{pending} {SIMPLE_MODE ? 'open' : 'Pending'}</div>}
                                        </div>
                                      </div>
                                    </div>
                                    {dTotal > 0 && (
                                      <div>
                                        <div className="text-[10px] text-muted uppercase tracking-wider mb-3">{pw('Up vs down calls', 'Direction Breakdown')}</div>
                                        <div className="flex items-start gap-4">
                                          <div
                                            onMouseEnter={() => expandOnHover(f.id)}
                                            onMouseLeave={() => cancelExpandTimer(f.id)}>
                                            <MiniPieChart bullish={bull} bearish={bear} neutral={neut} size={80} showCenter />
                                          </div>
                                          <div className="space-y-1.5 text-[11px]">
                                            {bull > 0 && <div className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-full" style={{backgroundColor:'#22c55e'}} />{bull} {pw('up', 'Bullish')} ({pct(bull, dTotal)}%)</div>}
                                            {neut > 0 && <div className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-full" style={{backgroundColor:'#F59E0B'}} />{neut} {pw('hold', 'Neutral')} ({pct(neut, dTotal)}%)</div>}
                                            {bear > 0 && <div className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-full" style={{backgroundColor:'#ef4444'}} />{bear} {pw('down', 'Bearish')} ({pct(bear, dTotal)}%)</div>}
                                          </div>
                                        </div>
                                      </div>
                                    )}
                                  </div>
                                </td>
                              </tr>
                            );
                          })()}
                          </React.Fragment>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </>
            )}


      </div>

      <Footer />
    </div>
  );
}


function WeekView({ weekData, data }) {
  const scored = weekData?.scored_this_week || data || [];
  const newCalls = weekData?.new_calls_this_week || [];

  return (
    <div>
      {/* Scored This Week */}
      <div className="mb-8">
        <SectionHeader>Results This Week</SectionHeader>
        {scored.length === 0 ? (
          <div className="card text-center py-8">
            <p className="text-text-secondary mb-1 italic">No calls were checked yet this week.</p>
            <p className="text-muted text-xs">Short calls (up to 2 weeks) get checked first.</p>
          </div>
        ) : (
          <div className="card overflow-hidden p-0">
            <table className="w-full">
              <thead>
                <tr className="text-left text-muted text-xs uppercase tracking-wider border-b border-border">
                  <th className="px-5 py-3 w-12">#</th>
                  <th className="px-5 py-3">Forecaster</th>
                  <th className="px-5 py-3 text-right">This Week</th>
                  <th className="px-5 py-3 text-right hidden sm:table-cell">All-Time</th>
                </tr>
              </thead>
              <tbody>
                {scored.map(f => (
                  <tr key={`${f.source || 'analyst'}_${f.id}`} className="border-b border-border/50 hover:bg-surface-2/30 transition-colors">
                    <td className="px-5 py-3">
                      <span className="font-mono font-bold text-text-secondary">{f.rank}</span>
                    </td>
                    <td className="px-5 py-3">
                      <span className="inline-flex items-center gap-1.5">
                        <Link to={f.source === 'player' ? `/profile/${f.handle}` : `/forecaster/${f.id}`} className="font-medium text-sm hover:text-accent transition-colors">
                          {f.name}
                        </Link>
                        <PlatformBadge platform={getSourceBadgeKey(f)} showLabel />
                      </span>
                    </td>
                    <td className="px-5 py-3 text-right">
                      <span className={`font-mono tnum font-semibold ${f.accuracy_rate >= GOOD_PCT ? 'text-positive' : 'text-negative'}`}>
                        {f.accuracy_rate.toFixed(0)}%
                      </span>
                      <span className="text-muted text-xs ml-1">({f.correct_predictions}/{f.total_predictions})</span>
                    </td>
                    <td className="px-5 py-3 text-right hidden sm:table-cell">
                      <span className="font-mono tnum text-text-secondary text-sm">{(f.alltime_accuracy || 0).toFixed(0)}%</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* New Calls This Week */}
      {newCalls.length > 0 && (
        <div>
          <SectionHeader>New Calls This Week</SectionHeader>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
            {newCalls.map(f => (
              <Link key={`${f.source || 'analyst'}_${f.id}`} to={f.source === 'player' ? `/profile/${f.handle}` : `/forecaster/${f.id}`}
                className="card py-3 flex items-center justify-between hover:border-accent/20 transition-colors">
                <div>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="text-sm font-medium">{f.name}</span>
                    <PlatformBadge platform={getSourceBadgeKey(f)} showLabel />
                  </span>
                  <span className="text-muted text-xs ml-3 font-mono">({(f.alltime_accuracy || 0).toFixed(0)}% acc)</span>
                </div>
                <span className="font-mono text-accent text-sm font-semibold">{f.new_predictions} new</span>
              </Link>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
