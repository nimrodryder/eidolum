// The only place in the site that talks to the Eidolum API server.
// Pages never call fetch() themselves: they call a function from ./index.ts,
// which calls apiGet() here. That keeps one list of everything the site reads,
// one cache policy, and one spot to fix when the server changes.

export const API_ORIGIN = process.env.EIDOLUM_API_ORIGIN?.replace(/\/$/, "") ?? "https://api.eidolum.com";

/** How long a saved answer is served before it is refreshed in the background (seconds). */
export const FRESH = {
  /** Lists and counts that the server itself recomputes every few minutes. */
  minutes: 300,
  /** Per-expert and per-stock pages. */
  page: 900,
  /** Things that barely change (list of industries, time periods). */
  slow: 3600,
} as const;

export class ApiError extends Error {
  constructor(
    public status: number,
    public path: string,
  ) {
    super(`API ${status} for ${path}`);
  }
}

type Query = Record<string, string | number | boolean | undefined | null>;

export function apiUrl(path: string, query?: Query): string {
  const url = new URL(`/api${path}`, API_ORIGIN);
  for (const [k, v] of Object.entries(query ?? {})) {
    if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
  }
  return url.toString();
}

/**
 * GET a public API endpoint, cached for `revalidate` seconds.
 * If the server is down while a saved copy exists, Next.js keeps serving that copy.
 * Returns null on 404 so pages can show their "not found" page.
 */
export async function apiGet<T>(
  path: string,
  { query, revalidate = FRESH.minutes, timeoutMs = 10_000 }: { query?: Query; revalidate?: number; timeoutMs?: number } = {},
): Promise<T | null> {
  // While the site is being built, a server hiccup must not fail the whole build:
  // the page is built without that block and refreshed a few minutes later.
  // At run time an error is thrown instead, so the last good copy stays up.
  if (process.env.NEXT_PHASE === "phase-production-build") {
    return fetchJson<T>(path, query, revalidate, timeoutMs).catch((err) => {
      console.warn(`[api] build-time fetch failed for ${path}: ${err}`);
      return null;
    });
  }
  return fetchJson<T>(path, query, revalidate, timeoutMs);
}

async function fetchJson<T>(path: string, query: Query | undefined, revalidate: number, timeoutMs: number): Promise<T | null> {
  const res = await fetch(apiUrl(path, query), {
    headers: { accept: "application/json", "user-agent": "eidolum-web" },
    next: { revalidate, tags: [path.split("/")[1] ?? "api"] },
    signal: AbortSignal.timeout(timeoutMs),
  });
  if (res.status === 404) return null;
  if (!res.ok) throw new ApiError(res.status, path);
  return (await res.json()) as T;
}
