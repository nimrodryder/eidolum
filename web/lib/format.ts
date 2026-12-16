// Number and date formatting. Nimrod's rule: percentages exact but whole numbers.

const nf = new Intl.NumberFormat("en-US");

export const n = (v: number | null | undefined) => (v == null ? "" : nf.format(v));

/** Whole-number percent. sign=true adds "+" to positives. Tiny moves read "<1%". */
/**
 * The plain 13-week moves behind "vs the S&P 500" (API 2026-12-16): how much
 * the stocks moved, and the S&P 500 over the same days. Shown instead of the
 * gap, which readers found unclear. Null when an older API sent neither.
 */
export function plainReturns(stock?: number | null, sp?: number | null): { stock: number; sp: number } | null {
  return stock == null || sp == null || Number.isNaN(stock) || Number.isNaN(sp) ? null : { stock, sp };
}

export function pct(v: number | null | undefined, sign = false): string {
  if (v == null || Number.isNaN(v)) return "";
  const r = Math.round(v);
  if (r === 0 && v !== 0) return `${v > 0 && sign ? "+" : v < 0 ? "-" : ""}<1%`;
  return `${sign && r > 0 ? "+" : ""}${r}%`;
}

/** Round DOWN to a friendly step so a claim is never bigger than the real number. */
export function roundDown(v: number): number {
  const step = v >= 100_000 ? 10_000 : v >= 10_000 ? 1_000 : 100;
  return Math.floor(v / step) * step;
}

const dayFmt = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
const shortFmt = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

/** "Dec 9, 2025". API dates are calendar days in UTC; never shift them. */
export function day(iso: string | null | undefined): string {
  if (!iso) return "";
  const t = Date.parse(iso.length <= 10 ? `${iso}T00:00:00Z` : iso);
  return Number.isFinite(t) ? dayFmt.format(t) : "";
}

export function shortDay(iso: string | null | undefined): string {
  if (!iso) return "";
  const t = Date.parse(iso.length <= 10 ? `${iso}T00:00:00Z` : iso);
  return Number.isFinite(t) ? shortFmt.format(t) : "";
}

export function year(iso: string | null | undefined): string {
  return iso ? iso.slice(0, 4) : "";
}

/** "3 hours ago", "2 days ago". `now` is passed in so pages stay cacheable. */
export function ago(iso: string | null | undefined, now: number): string {
  if (!iso) return "";
  const t = Date.parse(iso.endsWith("Z") || iso.includes("+") ? iso : `${iso}Z`);
  if (!Number.isFinite(t)) return "";
  const mins = Math.max(0, Math.round((now - t) / 60_000));
  if (mins < 60) return mins <= 1 ? "just now" : `${mins} minutes ago`;
  const hours = Math.round(mins / 60);
  if (hours < 36) return hours === 1 ? "1 hour ago" : `${hours} hours ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "1 day ago" : `${days} days ago`;
}

export function plural(count: number, one: string, many = `${one}s`) {
  return `${n(count)} ${count === 1 ? one : many}`;
}

/** Company names as people say them: "Cheesecake Factory (The)" -> "The Cheesecake Factory". */
export function company(name: string | null | undefined): string {
  if (!name) return "";
  const m = /^(.*)\s+\(The\)$/i.exec(name.trim());
  return m ? `The ${m[1]}` : name.trim();
}
