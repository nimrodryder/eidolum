// The link that shows a call in the person's own words: the video at the right
// second, the post on X, or the article. Same rules as the old site
// (frontend/src/utils/proofLink.js): no link rather than a link that proves nothing.
import type { Call } from "./api";

const YT = /(^|\.)(youtube\.com|youtu\.be)$/i;
const X = /(^|\.)(x\.com|twitter\.com)$/i;
const REDDIT = /(^|\.)reddit\.com$/i;
const BLUESKY = /(^|\.)bsky\.app$/i;
const GENERIC_PATHS = [/\/stock-articles\/.*analyst-ratings/i, /\/(forecast|price-target|analyst-ratings|ratings)\/?$/i];

export function clock(seconds: number | null | undefined): string | null {
  if (seconds == null) return null;
  const n = Math.floor(Number(seconds));
  if (!Number.isFinite(n) || n < 0) return null;
  const h = Math.floor(n / 3600);
  const m = Math.floor((n % 3600) / 60);
  const s = String(n % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

function withSeconds(url: string, seconds: number) {
  const cleaned = url.replace(/([?&])t=\d+s?(&|$)/, (_m, a, b) => (b ? a : ""));
  return `${cleaned}${cleaned.includes("?") ? "&" : "?"}t=${Math.floor(seconds)}s`;
}

export function proofLink(p: Pick<Call, "source_url" | "url_quality" | "source_timestamp_seconds" | "video_timestamp_sec">) {
  const url = p.source_url ?? "";
  if (!/^https?:\/\//i.test(url)) return null;
  let u: URL;
  try {
    u = new URL(url);
  } catch {
    return null;
  }
  const host = u.hostname;
  if (YT.test(host)) {
    const m = url.match(/[?&]t=(\d+)s?(?:&|$)/);
    const ts = p.source_timestamp_seconds ?? p.video_timestamp_sec ?? (m ? Number(m[1]) : null);
    const c = clock(ts);
    return { href: ts != null ? withSeconds(url, ts) : url, label: c ? `Watch at ${c}` : "Watch video" };
  }
  if (X.test(host)) return /\/status\/\d+/.test(url) ? { href: url, label: "See post on X" } : null;
  if (REDDIT.test(host)) return /\/comments\//.test(url) ? { href: url, label: "See post" } : null;
  if (BLUESKY.test(host)) return /\/post\//.test(url) ? { href: url, label: "See post" } : null;
  if (p.url_quality && p.url_quality !== "real_article") return null;
  if (u.pathname === "/" || GENERIC_PATHS.some((re) => re.test(u.pathname))) return null;
  return { href: url, label: "Read article" };
}
