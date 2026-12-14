// The link a visitor can open to see a call in the forecaster's own words:
// the video at the right second, the post on X, or the article.
//
// Returns { href, label, kind } or null. null means we have no link that
// shows this exact call (no URL, or only a generic ratings page), and the
// caller should show nothing rather than a link that proves nothing.
//
// Labels never name a data vendor: articles read "Read article".

const YT = /(^|\.)(youtube\.com|youtu\.be)$/i;
const X = /(^|\.)(x\.com|twitter\.com)$/i;
const REDDIT = /(^|\.)reddit\.com$/i;
const BLUESKY = /(^|\.)bsky\.app$/i;

// Pages that list many ratings rather than show this call. The backend marks
// most of these url_quality='generic'; this catches the ones served without
// that field.
const GENERIC_PATHS = [
  /\/stock-articles\/.*analyst-ratings/i,
  // e.g. /stocks/NASDAQ/NVDA/forecast/ : every rating on the stock, not this one.
  /\/(forecast|price-target|analyst-ratings|ratings)\/?$/i,
];

function hostOf(url) {
  try { return new URL(url).hostname; } catch { return null; }
}

export function formatClock(seconds) {
  if (seconds == null) return null;
  const n = Math.floor(Number(seconds));
  if (!Number.isFinite(n) || n < 0) return null;
  const h = Math.floor(n / 3600);
  const m = Math.floor((n % 3600) / 60);
  const s = n % 60;
  return h > 0
    ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
    : `${m}:${String(s).padStart(2, '0')}`;
}

// Seconds already in a YouTube URL (t=95 or t=95s), or null.
function urlSeconds(url) {
  const m = url.match(/[?&]t=(\d+)s?(?:&|$)/);
  return m ? Number(m[1]) : null;
}

function withSeconds(url, seconds) {
  const n = Math.floor(Number(seconds));
  if (!Number.isFinite(n) || n < 0) return url;
  const cleaned = url.replace(/([?&])t=\d+s?(&|$)/, (_m, a, b) => (b ? a : ''));
  const sep = cleaned.includes('?') ? '&' : '?';
  return `${cleaned}${sep}t=${n}s`;
}

export function getProofLink(p) {
  const url = (p && p.source_url) || '';
  if (!/^https?:\/\//i.test(url)) return null;
  const host = hostOf(url);
  if (!host) return null;

  if (YT.test(host)) {
    const ts = p.source_timestamp_seconds ?? p.video_timestamp_sec ?? urlSeconds(url);
    const clock = formatClock(ts);
    return {
      href: ts != null ? withSeconds(url, ts) : url,
      label: clock ? `Watch at ${clock}` : 'Watch video',
      kind: 'youtube',
    };
  }
  if (X.test(host)) {
    return /\/status\/\d+/.test(url) ? { href: url, label: 'See post on X', kind: 'x' } : null;
  }
  if (REDDIT.test(host)) {
    return /\/comments\//.test(url) ? { href: url, label: 'See post', kind: 'reddit' } : null;
  }
  if (BLUESKY.test(host)) {
    return /\/post\//.test(url) ? { href: url, label: 'See post', kind: 'bluesky' } : null;
  }

  if (p.url_quality && p.url_quality !== 'real_article') return null;
  let path = '';
  try { path = new URL(url).pathname; } catch { return null; }
  if (path === '/' || path === '' || GENERIC_PATHS.some(re => re.test(path))) return null;
  return { href: url, label: 'Read article', kind: 'article' };
}
