// Addresses and small helpers shared by every page.

/** The public address. Canonical links and share links always use it. */
export const SITE = "https://www.eidolum.com";

/**
 * The old site, for pages that are not rebuilt yet (login, compare, the full
 * expert tools...). Until the switch-over it is the same public address, so
 * these links are plain same-site links. After the switch-over it becomes the
 * old project's own address (OLD_SITE_ORIGIN) and only "full tools" links use it.
 */
export const OLD_SITE = (process.env.OLD_SITE_ORIGIN ?? SITE).replace(/\/$/, "");

export function expertHref(e: { id: number; slug?: string | null }) {
  return `/forecaster/${e.id}`;
}

export function stockHref(ticker: string) {
  return `/asset/${encodeURIComponent(ticker.toUpperCase())}`;
}

export function jsonLd(data: object) {
  // Escape "<" so a name can never close the script tag.
  return { __html: JSON.stringify(data).replace(/</g, "\\u003c") };
}

/**
 * The plug-in's address: what people paste into Claude (Customize > Connectors >
 * Add custom connector). Its own always-on service (mcp/HOSTING.md), so it does
 * not move when the website does. Shown on /claude. Same value as
 * PUBLIC_MCP_URL in mcp/src/eidolum_mcp/hosting.py.
 */
export const MCP_URL = "https://mcp.eidolum.com/mcp";

/** The API's public address, for files a reader downloads (seal proofs, group lists). */
export const PUBLIC_API = "https://api.eidolum.com/api";
