export const SITE = "https://www.eidolum.com";
export const SNAPSHOT_DATE = "2026-12-14";

// Pages the new app does not have yet still live on the old site.
export const old = (path: string) => `${SITE}${path}`;

export function fmtDate(iso: string) {
  const d = new Date(iso + (iso.length === 10 ? "T00:00:00Z" : ""));
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
}

export function pct(v: number, sign = false) {
  const r = Math.round(v);
  return `${sign && r > 0 ? "+" : ""}${r}%`;
}

export function jsonLd(data: object) {
  return { __html: JSON.stringify(data).replace(/</g, "\\u003c") };
}
