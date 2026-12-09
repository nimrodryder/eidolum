import { useState } from 'react';
import { getSourceLabel } from '../SourceBadge';

// Small shared pieces for the simple-mode pages (home, stock).

export function signedPct(v) {
  const n = Number(v) || 0;
  return `${n >= 0 ? '+' : '−'}${Math.abs(n).toFixed(0).replace(/^-0$/, "0")}%`;
}

export function money(v) {
  const n = Number(v);
  if (!Number.isFinite(n) || n <= 0) return null;
  return n >= 100 || Number.isInteger(n) ?`$${Math.round(n).toLocaleString()}` : `$${n.toFixed(2)}`;
}

function initials(name) {
  return (name || '?').split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase();
}

export function ExpertAvatar({ expert, size = 'w-10 h-10' }) {
  const [broken, setBroken] = useState(false);
  if (expert?.profile_image_url && !broken) {
    return <img src={expert.profile_image_url} alt="" onError={() => setBroken(true)} className={`${size} rounded-full object-cover shrink-0 bg-surface-2`} />;
  }
  return (
    <div className={`${size} rounded-full bg-accent/15 text-accent flex items-center justify-center text-sm font-bold shrink-0`} aria-hidden="true">
      {initials(expert?.name)}
    </div>
  );
}

export function expertHref(e) {
  return e?.slug ? `/analyst/${e.slug}` : `/forecaster/${e?.id}`;
}

// Direction always carries an arrow and a word, never color alone.
export function Direction({ dir, className = '' }) {
  const up = dir === 'up' || dir === 'bullish';
  return (
    <span className={`${up ? 'text-positive' : 'text-negative'} font-semibold ${className}`}>
      {up ? '↑ Up' : '↓ Down'}
    </span>
  );
}

// Where a call came from, in one word: YouTube, X, Wall St, Insider...
export function sourceLabel(p) {
  const t = (p?.source_type || '').toLowerCase();
  if (t === 'youtube') return 'YouTube';
  if (t === 'x' || t === 'twitter') return 'X';
  return getSourceLabel(p?.verified_by);
}

export function timeAgo(iso) {
  if (!iso) return '';
  const ms = Date.now() - new Date(iso).getTime();
  if (!Number.isFinite(ms)) return '';
  const h = Math.floor(ms / 3600000);
  if (h < 1) return 'just now';
  if (h < 24) return `${h}h ago`;
  const d = Math.floor(h / 24);
  if (d < 30) return `${d}d ago`;
  return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}
