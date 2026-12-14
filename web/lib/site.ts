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
