import { notFound } from "next/navigation";
import type { NextRequest } from "next/server";
import { apiUrl } from "@/lib/api/client";

// Developer tool, never on the live site: shows the SHAPE of a public API answer
// (field names, types, one short example each) so pages can be written against
// the real server without copying its data around. Off unless this is a preview
// deployment or local development.
const ALLOWED = /^\/(homepage-data|stats\/global|leaderboard(\/available-timeframes)?|sectors|simple\/[a-z-]+(\/[A-Za-z0-9.^-]{1,12})?|forecaster\/\d{1,7}(\/[a-z-]+)?|forecaster\/by-slug\/[a-z0-9-]{1,80}|forecasters\/\d{1,7}\/[a-z-]+|asset\/[A-Za-z0-9.^-]{1,12}\/consensus|ticker\/[A-Za-z0-9.^-]{1,12}\/(chart|price|detail)|tickers\/[A-Za-z0-9.^-]{1,12}\/[a-z-]+|record\/labels|site\/freshness|top-calls-now|search[a-z/-]*|activity\/scored-summary|tickers\/search|forecasters\/all|public\/[a-z-]+|freshness|status)$/;

function shape(v: unknown, depth = 0): unknown {
  if (Array.isArray(v)) return v.length ? [`${v.length} items`, shape(v[0], depth + 1)] : [];
  if (v && typeof v === "object") {
    if (depth > 5) return "{…}";
    return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, shape(x, depth + 1)]));
  }
  if (typeof v === "string") return v.length > 60 ? `${v.slice(0, 60)}…` : v;
  return v;
}

export async function GET(req: NextRequest) {
  const on = process.env.VERCEL_ENV === "preview" || process.env.NODE_ENV === "development";
  const path = req.nextUrl.searchParams.get("path") ?? "";
  if (!on || !ALLOWED.test(path)) notFound();
  const query = Object.fromEntries([...req.nextUrl.searchParams].filter(([k]) => k !== "path" && k !== "raw"));
  const res = await fetch(apiUrl(path, query), { cache: "no-store", signal: AbortSignal.timeout(20_000) });
  const body = await res.json().catch(() => null);
  const raw = req.nextUrl.searchParams.get("raw") === "1";
  return Response.json({ status: res.status, shape: raw ? body : shape(body) });
}
