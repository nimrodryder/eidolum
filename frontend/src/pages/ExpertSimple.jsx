import { wp } from '../constants/plainWords';
import { useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { getForecaster, getForecasterBySlug, getForecasterTrackRecord } from '../api';
import useSEO from '../hooks/useSEO';
import FollowButton from '../components/FollowButton';
import Footer from '../components/Footer';
import LoadingSpinner from '../components/LoadingSpinner';
import { sourceLabel, plainReturns } from '../components/simple/SimpleBits';
import { EveryCall, WhereGood, SaysTheyOwn } from '../components/simple/ExpertHistory';

// Simple-mode expert page: one sentence with one number, what they say now,
// the expert-vs-S&P line, where they are right most, and every call with
// where it was said (video, post, report). Charts and tables of the old
// page stay one tap away (?details=1).

const fmtPct = (v) => `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(0).replace(/^-0$/, "0")}%`;
const fmtUsd = (v) => `${v >= 0 ? '+' : '−'}$${Math.abs(Math.round(v)).toLocaleString()}`;
const firstName = (name) => (name || '').split(/\s+/)[0] || 'this expert';

function fmtDate(d) {
  if (!d) return '';
  const dt = new Date(d);
  if (Number.isNaN(dt.getTime())) return '';
  return dt.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

// Honesty check: in a rising market, "always say up" is right most of the
// time. Show whether this expert did better than that on the same stocks.
// A 3-point margin counts as better; less is "about the same".
function AlwaysUpCheck({ track, first }) {
  if (!track || track.direction_right_pct == null || track.always_up_pct == null) return null;
  const mine = Math.round(track.direction_right_pct);
  const base = Math.round(track.always_up_pct);
  const diff = track.direction_right_pct - track.always_up_pct;
  const verdict = diff >= 3
    ? { mark: '✓', text: 'Better than always saying up', cls: 'text-positive' }
    : diff <= -3
      ? { mark: '✗', text: 'Worse than always saying up', cls: 'text-negative' }
      : { mark: '≈', text: 'About the same as always saying up', cls: 'text-text-secondary' };
  return (
    <div className="mb-4 px-1">
      <div className={`text-[15px] font-semibold ${verdict.cls}`}>{verdict.mark} {verdict.text}</div>
      <p className="text-sm text-text-secondary mt-0.5">
        {first} called the direction right {wp(mine)}% of the time. Someone who always said {'↑'} Up on the same stocks would be right {wp(base)}%.
      </p>
    </div>
  );
}

function Direction({ dir }) {
  if (dir === 'bullish') return <span className="text-positive font-semibold whitespace-nowrap">{'↑'} Up</span>;
  if (dir === 'bearish') return <span className="text-negative font-semibold whitespace-nowrap">{'↓'} Down</span>;
  return <span className="text-text-secondary font-semibold whitespace-nowrap">{'→'} Flat</span>;
}

function Result({ outcome }) {
  if (outcome === 'hit' || outcome === 'correct') return <span className="text-positive font-semibold whitespace-nowrap">{'✓'} Right</span>;
  if (outcome === 'miss' || outcome === 'incorrect') return <span className="text-negative font-semibold whitespace-nowrap">{'✗'} Wrong</span>;
  if (outcome === 'near') return <span className="text-text-secondary font-semibold whitespace-nowrap">{'≈'} Close</span>;
  return <span className="text-muted whitespace-nowrap">Open</span>;
}

// Two lines: $100 on each of the expert's picks vs $100 in the S&P 500 on
// the same days. Drawn at real pixel size so labels never stretch.
function VsMarketChart({ series }) {
  const ref = useRef(null);
  const [w, setW] = useState(0);
  useEffect(() => {
    if (!ref.current) return undefined;
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  const h = 180;
  const pad = { l: 4, r: 4, t: 10, b: 22 };
  let paths = null;
  if (w > 0 && series.length > 1) {
    const vals = series.flatMap(p => [p.expert, p.market]).concat(0);
    const lo = Math.min(...vals);
    const hi = Math.max(...vals);
    const span = hi - lo || 1;
    const x = (i) => pad.l + (i / (series.length - 1)) * (w - pad.l - pad.r);
    const y = (v) => pad.t + (1 - (v - lo) / span) * (h - pad.t - pad.b);
    const line = (k) => series.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p[k]).toFixed(1)}`).join('');
    paths = (
      <>
        <line x1={pad.l} x2={w - pad.r} y1={y(0)} y2={y(0)} stroke="currentColor" className="text-border" strokeDasharray="3 4" />
        <path d={line('market')} fill="none" stroke="currentColor" className="text-muted" strokeWidth="2" />
        <path d={line('expert')} fill="none" stroke="currentColor" className="text-accent" strokeWidth="2.5" />
        <text x={pad.l} y={h - 6} className="fill-current text-muted" fontSize="11">{fmtDate(series[0].date)}</text>
        <text x={w - pad.r} y={h - 6} textAnchor="end" className="fill-current text-muted" fontSize="11">{fmtDate(series[series.length - 1].date)}</text>
      </>
    );
  }
  return (
    <div ref={ref} className="w-full" style={{ height: h }}>
      {w > 0 && <svg width={w} height={h} role="img" aria-label="Expert's picks compared with the S&P 500 over time">{paths}</svg>}
    </div>
  );
}

function CallRow({ p, past }) {
  return (
    <Link to={`/prediction/${p.id}`} className="flex items-center justify-between gap-3 py-3 border-b border-border last:border-b-0 min-h-[52px] hover:bg-surface-2/60 transition-colors">
      <div className="min-w-0">
        <div className="text-[15px] font-semibold text-text-primary">{p.ticker}</div>
        <div className="text-xs text-muted truncate">{fmtDate(p.prediction_date)} · {sourceLabel(p)}{p.company_name ? ` · ${p.company_name}` : ''}</div>
      </div>
      <div className="text-right text-sm shrink-0">
        <div><Direction dir={p.direction} />{p.target_price ? <span className="text-text-secondary"> to ${Number(p.target_price).toLocaleString()}</span> : null}</div>
        {past && <div className="text-xs mt-0.5"><Result outcome={p.outcome} /></div>}
      </div>
    </Link>
  );
}

export default function ExpertSimple() {
  const { id, slug } = useParams();
  const [data, setData] = useState(null);
  const [track, setTrack] = useState(null);
  const [error, setError] = useState(false);

  useSEO({
    title: data ? `${data.name}: is this expert worth listening to? | Eidolum` : 'Expert | Eidolum',
    description: data ? `Every call ${data.name} made, checked against real prices.` : undefined,
  });

  useEffect(() => {
    let alive = true;
    setData(null); setTrack(null); setError(false);
    const load = slug
      ? getForecasterBySlug(slug, { filter: 'pending', limit: 5 })
      : getForecaster(id, { filter: 'pending', limit: 5 });
    load.then(d => {
      if (!alive) return;
      setData(d);
      getForecasterTrackRecord(d.id).then(t => { if (alive) setTrack(t); }).catch(() => { if (alive) setTrack({ available: false }); });
    }).catch(() => { if (alive) setError(true); });
    return () => { alive = false; };
  }, [id, slug]);

  if (error) {
    return (
      <div className="max-w-2xl mx-auto px-4 py-16 text-center">
        <p className="text-text-secondary mb-4">We couldn't find this expert.</p>
        <Link to="/leaderboard" className="text-accent font-medium">See the best experts</Link>
      </div>
    );
  }
  if (!data) return <div className="flex justify-center py-24"><LoadingSpinner size="lg" /></div>;

  const name = data.name;
  const first = firstName(name);
  const right = Number(data.correct_predictions) || 0;
  const checked = Number(data.total_predictions) || 0;
  const open = (data.predictions || []).filter(p => p.outcome === 'pending');
  const detailsHref = `${slug ? `/analyst/${slug}` : `/forecaster/${data.id}`}?details=1`;
  const ranked = track?.ranked && track.beat_market_pct != null;
  const beat = ranked ? track.beat_market_pct : null;
  const plain = ranked ? plainReturns(track.stock_return_pct, track.sp500_return_pct) : null;
  const showChart = track?.series?.length >= 3;

  return (
    <div>
      <div className="max-w-2xl lg:max-w-5xl mx-auto px-4 sm:px-6 pt-4 sm:pt-8 pb-10">
        <Link to="/leaderboard" className="inline-flex items-center gap-1 text-sm text-muted min-h-[44px] mb-2">
          <ArrowLeft className="w-4 h-4" /> Best experts
        </Link>

        <div className="flex items-center gap-3 mb-5">
          {data.profile_image_url
            ? <img src={data.profile_image_url} alt="" className="w-14 h-14 rounded-full object-cover bg-surface-2 shrink-0" />
            : <div className="w-14 h-14 rounded-full bg-accent/15 text-accent flex items-center justify-center text-lg font-bold shrink-0" aria-hidden="true">{(name || '?').split(/\s+/).slice(0, 2).map(w => w[0]).join('').toUpperCase()}</div>}
          <div className="min-w-0 flex-1">
            <h1 className="text-2xl font-bold text-text-primary leading-tight truncate">{name}</h1>
            <div className="text-sm text-text-secondary truncate">
              {data.firm || (data.platform === 'youtube' ? 'YouTube' : data.platform === 'x' ? 'X' : 'Analyst')}
              {data.subscriber_count > 0 ? ` · ${Number(data.subscriber_count).toLocaleString()} followers` : ''}
            </div>
          </div>
        </div>
        {(data.bio || data.channel_url || data.firm_url || data.first_prediction_date) && (
          <div className="-mt-2 mb-5 text-sm text-text-secondary">
            {data.bio && <p className="line-clamp-3 mb-1">{data.bio}</p>}
            <div className="flex flex-wrap gap-x-4">
              {data.first_prediction_date && <span>Tracked since {new Date(data.first_prediction_date).getFullYear()}</span>}
              {(data.channel_url || data.firm_url) && (
                <a href={data.channel_url || data.firm_url} target="_blank" rel="noopener noreferrer" className="text-accent font-medium">
                  {data.platform === 'youtube' ? 'YouTube channel' : data.platform === 'x' ? 'Profile on X' : 'Website'}
                </a>
              )}
            </div>
          </div>
        )}

        {/* Desktop: two columns (verdict + open calls | chart + sectors), then every call. Phone: one. */}
        <div className="lg:grid lg:grid-cols-2 lg:gap-12 lg:items-start">
        <div>
        {/* The one sentence + the one number */}
        {track === null ? (
          <div className="rounded-2xl bg-surface border border-border p-5 mb-4 h-[140px] animate-pulse" />
        ) : plain ? (
          <div className="rounded-2xl p-5 mb-4 bg-surface border border-border">
            <p className="text-[15px] text-text-primary leading-snug">
              Stocks {first} said would rise, 3 months later:
            </p>
            <div className={`text-4xl sm:text-5xl font-bold tabular-nums leading-tight my-1 ${plain.stock >= plain.sp ? 'text-positive' : 'text-negative'}`}>
              {fmtPct(plain.stock)} <span className="text-lg font-semibold">on average</span>
            </div>
            <p className="text-[15px] text-text-primary">The S&amp;P 500: {fmtPct(plain.sp)} in the same 3 months.</p>
            <p className="text-sm text-text-secondary mt-1">
              {checked > 0 ? `Right ${right} of ${checked} calls. ` : ''}Based on {track.recent_calls} picks from the last 2 years.
            </p>
          </div>
        ) : ranked ? (
          <div className="rounded-2xl p-5 mb-4 bg-surface border border-border">
            <p className="text-[15px] text-text-primary leading-snug">
              If you bought every stock {first} picked, you {beat >= 0 ? 'beat' : 'trailed'} the S&amp;P 500 by
            </p>
            <div className={`text-4xl sm:text-5xl font-bold tabular-nums leading-tight my-1 ${beat >= 0 ? 'text-positive' : 'text-negative'}`}>
              {fmtPct(beat)} <span className="text-lg font-semibold">per pick</span>
            </div>
            <p className="text-sm text-text-secondary">
              {checked > 0 ? `Right ${right} of ${checked} calls. ` : ''}Measured 3 months after each of {track.recent_calls} picks from the last 2 years.
            </p>
          </div>
        ) : (
          <div className="rounded-2xl p-5 mb-4 border border-border bg-surface-2">
            <div className="text-lg font-semibold text-text-primary">Not enough checked calls yet</div>
            <p className="text-sm text-text-secondary mt-1">
              {track?.available
                ? `${first} has ${track.recent_calls} checked stock pick${track.recent_calls === 1 ? '' : 's'} from the last 2 years. We need ${track.min_calls} before giving a score, so treat these calls as unproven.`
                : `We need at least 10 checked stock picks before giving ${first} a score, so treat these calls as unproven.`}
              {checked > 0 ? ` So far: right ${right} of ${checked}.` : ''}
            </p>
          </div>
        )}

        <AlwaysUpCheck track={track} first={first} />

        <div className="mb-8 flex flex-wrap items-center gap-x-3 gap-y-1">
          <FollowButton forecaster={data} />
          <span className="text-xs text-muted">Get an email when {first} makes a new call or a call gets checked.</span>
        </div>

        {/* What they say now */}
        <h2 className="text-sm font-semibold text-text-secondary mb-1">What {first} says now</h2>
        <div className="border-t border-border mb-8">
          {open.length ? open.map(p => <CallRow key={p.id} p={p} />)
            : <p className="py-5 text-sm text-muted">No open calls right now.</p>}
        </div>

        </div>
        <div>
        {/* Expert vs the market */}
        {showChart && (
          <>
            <h2 className="text-sm font-semibold text-text-secondary mb-1">{first} vs the S&amp;P 500</h2>
            <div className="border-t border-border pt-3 mb-8">
              <p className="text-[15px] text-text-primary mb-3">
                $100 on each of {track.total_picks} picks: <span className={`font-semibold tabular-nums ${track.profit_expert >= 0 ? 'text-positive' : 'text-negative'}`}>{fmtUsd(track.profit_expert)}</span>.
                {' '}Same in the S&amp;P 500: <span className={`font-semibold tabular-nums ${track.profit_market >= 0 ? 'text-positive' : 'text-negative'}`}>{fmtUsd(track.profit_market)}</span>.
              </p>
              <VsMarketChart series={track.series} />
              <div className="flex gap-4 text-xs text-text-secondary mt-2">
                <span className="inline-flex items-center gap-1.5"><span className="w-4 h-[3px] rounded bg-accent" /> {first}'s picks</span>
                <span className="inline-flex items-center gap-1.5"><span className="w-4 h-[2px] rounded bg-muted" /> S&amp;P 500</span>
              </div>
            </div>
          </>
        )}

        <WhereGood expertId={data.id} first={first} />

        </div>
        </div>

        <div className="lg:grid lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] lg:gap-12 lg:items-start">
          <EveryCall expertId={data.id} first={first} total={Number(data.total_all_predictions) || 0} />
          <SaysTheyOwn expertId={data.id} first={first} />
        </div>


        <div className="mt-10 flex flex-wrap gap-x-5 gap-y-2 text-sm">
          <Link to={detailsHref} className="text-accent font-medium">Charts and full tables</Link>
          <Link to="/how-it-works" className="text-text-secondary">How we check calls</Link>
        </div>
      </div>
      <Footer />
    </div>
  );
}
