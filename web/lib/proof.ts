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

/** The 11-character video id in a YouTube address (watch?v=, youtu.be/, /shorts/, /live/, /embed/). */
export function youtubeId(url: string | null | undefined): string | null {
  if (!url) return null;
  let u: URL;
  try {
    u = new URL(url);
  } catch {
    return null;
  }
  if (!YT.test(u.hostname)) return null;
  const id = u.hostname.endsWith("youtu.be")
    ? u.pathname.slice(1)
    : u.searchParams.get("v") ?? u.pathname.match(/^\/(?:shorts|live|embed)\/([^/?#]+)/)?.[1] ?? "";
  return /^[A-Za-z0-9_-]{11}$/.test(id) ? id : null;
}

export type Proof = { href: string; label: string; videoId?: string; start?: number | null };

export function proofLink(p: Pick<Call, "source_url" | "url_quality" | "source_timestamp_seconds" | "video_timestamp_sec">): Proof | null {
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
    const start = ts != null && Number.isFinite(Number(ts)) && Number(ts) >= 0 ? Math.floor(Number(ts)) : null;
    return {
      href: ts != null ? withSeconds(url, ts) : url,
      label: c ? `Watch at ${c}` : "Watch video",
      videoId: youtubeId(url) ?? undefined,
      start,
    } as Proof;
  }
  if (X.test(host)) return /\/status\/\d+/.test(url) ? { href: url, label: "See post on X" } : null;
  if (REDDIT.test(host)) return /\/comments\//.test(url) ? { href: url, label: "See post" } : null;
  if (BLUESKY.test(host)) return /\/post\//.test(url) ? { href: url, label: "See post" } : null;
  if (p.url_quality && p.url_quality !== "real_article") return null;
  if (u.pathname === "/" || GENERIC_PATHS.some((re) => re.test(u.pathname))) return null;
  return { href: url, label: "Read article" };
}
