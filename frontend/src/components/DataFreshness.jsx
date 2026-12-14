import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { RefreshCw } from 'lucide-react';
import { getSiteFreshness } from '../api';
import { formatDate } from '../utils/formatDate';

// "Results last checked 2h ago · 811 calls checked in the last 7 days ·
// Newest calls: Wall St Dec 11, YouTube Dec 12, X Dec 11".
//
// Every value comes from GET /api/activity/scored-summary. Anything missing
// is left out (no placeholder dates). A source whose newest call is more than
// two weeks old is shown in the warning colour so a collection gap is
// visible instead of looking like a quiet month.

const SOURCES = [
  ['wallst', 'Wall St'],
  ['youtube', 'YouTube'],
  ['x', 'X'],
];
const STALE_DAYS = 14;

// "Dec 11". Dates are calendar days in UTC; don't shift them by the viewer's zone.
function shortDay(isoDate) {
  const t = Date.parse(`${isoDate}T00:00:00Z`);
  if (!Number.isFinite(t)) return null;
  return new Date(t).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
}

function daysAgo(isoDate) {
  const t = Date.parse(`${isoDate}T00:00:00Z`);
  return Number.isFinite(t) ? (Date.now() - t) / 86400000 : null;
}

// compact: only "Results last checked ..." (one short line for phone headers).
export default function DataFreshness({ align = 'center', compact = false, className = '' }) {
  const [d, setD] = useState(null);

  useEffect(() => {
    let alive = true;
    getSiteFreshness().then(v => { if (alive) setD(v); }).catch(() => {});
    return () => { alive = false; };
  }, []);

  if (!d) return null;

  const checked = d.last_checked_at ? formatDate(d.last_checked_at, { relative: true }) : null;
  const scored = d.scored?.scored;
  const newest = SOURCES
    .map(([key, label]) => {
      const date = d.freshness?.[key]?.latest_call_date;
      const text = date && shortDay(date);
      if (!text) return null;
      const age = daysAgo(date);
      return { key, label, text, stale: age != null && age > STALE_DAYS };
    })
    .filter(Boolean);

  if (!checked && (compact || (!scored && newest.length === 0))) return null;

  const justify = align === 'left' ? 'justify-start text-left' : 'justify-center text-center';

  return (
    <div className={`flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted ${justify} ${className}`}>
      {checked && (
        <span className="inline-flex items-center gap-1">
          <RefreshCw className="w-3 h-3" aria-hidden="true" />
          Results last checked {checked}
        </span>
      )}
      {!compact && scored > 0 && (
        <span>{scored.toLocaleString('en-US')} calls checked in the last 7 days</span>
      )}
      {!compact && newest.length > 0 && (
        <span>
          Newest calls:{' '}
          {newest.map((s, i) => (
            <span key={s.key} className={s.stale ? 'text-warning' : ''}>
              {i > 0 && ', '}{s.label} {s.text}
            </span>
          ))}
        </span>
      )}
      <Link to="/how-it-works" className="text-text-secondary hover:text-accent underline-offset-2 hover:underline">
        How we check
      </Link>
    </div>
  );
}
