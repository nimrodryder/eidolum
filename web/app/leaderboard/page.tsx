import type { Metadata } from "next";
import Link from "next/link";
import { ExpertList, MIN_RECORD, type RowMetric } from "@/components/ExpertRow";
import { Source } from "@/components/Marks";
import { HowChecked } from "@/components/HowChecked";
import { SearchBox } from "@/components/SearchBox";
import { WORDS } from "@/lib/words";
import { Note, Section } from "@/components/Section";
import { type BoardQuery, getBoard, getTimeframes } from "@/lib/api";
import { n } from "@/lib/format";
import { SITE, expertHref, jsonLd } from "@/lib/site";
import { isOn } from "@/lib/switches";

// Same address and the same ?options as the old list, so links from the
// plug-in and from emails (for example ?sector=Real+Estate) keep working.

export const metadata: Metadata = {
  title: "Forecasters: whose stock calls beat the S&P 500",
  description:
    "Wall Street analysts, YouTubers and X accounts on one record: how much their stock calls beat the S&P 500, and how many were right, close or wrong.",
  alternates: { canonical: "/leaderboard" },
};

const INDUSTRIES = [
  "Technology", "Healthcare", "Financial Services", "Consumer Cyclical", "Consumer Defensive", "Energy",
  "Industrials", "Communication Services", "Real Estate", "Utilities", "Basic Materials", "Crypto",
];
const SOURCES: [string, string][] = [
  ["all", "Everyone"],
  ["wallst", "Wall St analysts"],
  ["youtube", "YouTube"],
  ["x", "X"],
];
const METRICS: [RowMetric, string][] = [
  ["alpha", "Beat the S&P 500"],
  ["hit_rate", "Right most often (close counts half)"],
  ["avg_return", "Biggest average stock move after their calls"],
];
const TIMEFRAMES: [string, string][] = [
  ["all", "Any length"],
  ["short", "Up to 3 months"],
  ["medium", "3 months to a year"],
  ["long", "A year or more"],
];
// 10 is still read from old links, but a ranked list needs 30 (Nimrod, 2026-12-11).
const MIN_CALLS = [10, 30, 50, 100];
const MIN_CALL_OPTIONS = MIN_CALLS.filter((m) => m >= MIN_RECORD);
const VIEWS: [string, string][] = [
  ["best", "Best record"],
  ["week", "This week"],
  ["recent", "Just checked"],
];

type SP = Record<string, string | string[] | undefined>;
const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v) ?? "";

export default async function Leaderboard({ searchParams }: PageProps<"/leaderboard">) {
  const sp = (await searchParams) as SP;
  const view = isOn("boardExtraViews") && (one(sp.tab) === "week" || one(sp.tab) === "recent") ? one(sp.tab) : "best";
  const sector = INDUSTRIES.includes(one(sp.sector)) ? one(sp.sector) : "";
  const source = SOURCES.some(([k]) => k === one(sp.source)) ? one(sp.source) : "all";
  const metric = (METRICS.find(([k]) => k === one(sp.metric))?.[0] ?? "alpha") as RowMetric;
  const timeframe = TIMEFRAMES.some(([k]) => k === one(sp.timeframe)) ? one(sp.timeframe) : "all";
  const minCalls = MIN_CALLS.includes(Number(one(sp.min_preds))) ? Number(one(sp.min_preds)) : 30;
  const direction = ["bullish", "bearish", "neutral"].includes(one(sp.direction)) ? one(sp.direction) : "";

  // Same request the old page made (frontend/src/pages/Leaderboard.jsx buildParams).
  const q: BoardQuery = {};
  if (view === "week") q.tab = "week";
  else {
    if (view === "recent") q.sort = "recent";
    else if (metric === "avg_return") q.sort = "avg_return";
    else if (metric === "hit_rate") q.sort = "accuracy";
    if (sector) q.sector = sector;
    if (direction) q.direction = direction;
    if (timeframe !== "all") q.timeframe = timeframe;
    if (source !== "all") q.source = source;
    if (q.sort === "accuracy" ? minCalls !== 30 : view !== "recent") q.min_predictions = minCalls;
  }

  const [board, timeframes] = await Promise.all([getBoard(q), getTimeframes().catch(() => null)]);
  const rows = board.rows;
  // A ranked list only holds people with 30+ checked calls; the rest are listed apart, unranked.
  const checkedOf = (e: (typeof rows)[number]) => e.scored_count ?? e.total_predictions ?? 0;
  const ranked = rows.filter((e) => checkedOf(e) >= MIN_RECORD);
  const thin = rows.filter((e) => checkedOf(e) < MIN_RECORD).sort((a, b) => a.name.localeCompare(b.name));
  const rankedBy = rows[0]?.ranked_by === "alpha" ? "alpha" : "accuracy";
  const shownMetric: RowMetric = metric === "alpha" && rankedBy !== "alpha" ? "hit_rate" : metric;
  const filters = [sector, source !== "all", timeframe !== "all", minCalls > MIN_RECORD, metric !== "alpha"].filter(Boolean).length;
  const keep = (extra: Record<string, string>) => {
    const p = new URLSearchParams();
    if (sector) p.set("sector", sector);
    if (source !== "all") p.set("source", source);
    if (metric !== "alpha") p.set("metric", metric);
    if (timeframe !== "all") p.set("timeframe", timeframe);
    if (minCalls !== 30) p.set("min_preds", String(minCalls));
    for (const [k, v] of Object.entries(extra)) (v ? p.set(k, v) : p.delete(k));
    const s = p.toString();
    return s ? `/leaderboard?${s}` : "/leaderboard";
  };

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={jsonLd({
          "@context": "https://schema.org",
          "@type": "ItemList",
          name: "Forecasters ranked by how much their stock calls beat the S&P 500",
          url: `${SITE}/leaderboard`,
          itemListElement: rows.slice(0, 20).map((e, i) => ({
            "@type": "ListItem",
            position: i + 1,
            url: `${SITE}${expertHref(e)}`,
            name: e.name,
          })),
        })}
      />
      <section className="max-w-list pt-8 sm:pt-12">
        <h1 className="text-display font-extrabold text-ink sm:text-display-wide">Forecasters</h1>
        <p className="mt-3 max-w-text text-lead text-ink">
          Analysts, YouTubers and X accounts, checked by one rule. A title or a subscriber count gets no head start.
        </p>
        <div className="mt-5">
          <SearchBox />
        </div>

        <nav aria-label="Views" className="mt-6 flex gap-2 border-b border-line">
          {VIEWS.filter(([k]) => k === "best" || isOn("boardExtraViews")).map(([k, label]) => (
            <Link
              key={k}
              href={k === "best" ? keep({ tab: "" }) : `/leaderboard?tab=${k}`}
              aria-current={view === k ? "page" : undefined}
              className={`-mb-px flex min-h-tap items-center whitespace-nowrap border-b-4 px-3 text-body font-semibold ${
                view === k ? "border-ink text-ink" : "border-transparent text-muted hover:text-ink"
              }`}
            >
              {label}
            </Link>
          ))}
        </nav>

        {view !== "week" && (
          <form action="/leaderboard" className="mt-4">
            {view === "recent" && <input type="hidden" name="tab" value="recent" />}
            <details className="filters group">
              <summary className="flex min-h-tap cursor-pointer list-none items-center gap-2 text-body font-semibold text-ink sm:hidden [&::-webkit-details-marker]:hidden">
                Filters{filters > 0 ? ` (${filters})` : ""} <span aria-hidden="true" className="group-open:rotate-180">▾</span>
              </summary>
              <div className="grid gap-3 pt-2 sm:grid-cols-3 lg:grid-cols-5">
                <Select name="sector" label="Industry" value={sector} options={[["", "All industries"], ...INDUSTRIES.map((s) => [s, s] as [string, string])]} />
                <Select name="source" label="Who" value={source} options={SOURCES} />
                {view === "best" && <Select name="metric" label="Rank by" value={metric} options={METRICS} />}
                <Select
                  name="timeframe"
                  label="Call length"
                  value={timeframe}
                  options={TIMEFRAMES.filter(([k]) => k === "all" || !timeframes || timeframes[k as "short"] !== false)}
                />
                <Select name="min_preds" label="At least" value={String(Math.max(minCalls, MIN_RECORD))} options={MIN_CALL_OPTIONS.map((m) => [String(m), `${m} checked calls`] as [string, string])} />
              </div>
              <button type="submit" className="mt-3 min-h-tap rounded-control bg-ink px-5 text-body font-semibold text-page">
                Show the list
              </button>
            </details>
          </form>
        )}
      </section>

      {view === "week" ? (
        <WeekView week={board.week} />
      ) : (
        <section className="mt-6 max-w-list" aria-label="Forecasters">
          {rows[0]?.min_calls_note && <Note>{rows[0].min_calls_note}</Note>}
          {rows.length > 0 && view === "best" && (
            <p className="mb-3 max-w-text text-small text-muted">
              {metric === "alpha" && rankedBy === "alpha"
                ? `How much each forecaster's ${direction === "bearish" ? "down" : "up"} calls beat the S&P 500, 13 weeks after the call, over the last 2 years. The order also weighs how many calls each number rests on, so a big number on a few calls ranks below a smaller one on many.`
                : metric === "alpha"
                  ? `Too few checked calls here to compare with the S&P 500, so this list is sorted by how often each forecaster was right (${WORDS.closeHalf}).`
                  : metric === "hit_rate"
                    ? `Sorted by how often each forecaster was right (${WORDS.closeHalf}).`
                    : "Sorted by how much the stock moved, on average, from each call to the day it was checked."}
            </p>
          )}
          {rows.length > 0 && view === "best" && <HowChecked />}
          {rows.length > 0 ? (
            <>
              <ExpertList rows={view === "best" ? ranked : rows} metric={view === "recent" ? "hit_rate" : shownMetric} />
              {view === "best" && thin.length > 0 && (
                <div className="mt-8">
                  <h2 className="text-title font-extrabold text-ink">{WORDS.fewCalls}</h2>
                  <p className="mb-3 mt-1 max-w-text text-small text-muted">
                    Fewer than {MIN_RECORD} checked calls, so not ranked. Listed by name.
                  </p>
                  <ExpertList rows={thin} ranked={false} metric="none" />
                </div>
              )}
            </>
          ) : (
            <p className="border-b border-line py-6 text-body text-muted">
              {board.message ??
                (filters > 0
                  ? "Nobody here has enough checked calls yet. Try fewer filters."
                  : "The list could not load. Our data server did not answer. Try again in a minute.")}
            </p>
          )}
          {filters > 0 && (
            <p className="mt-3">
              <Link href="/leaderboard" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
                Clear filters
              </Link>
            </p>
          )}
        </section>
      )}
    </>
  );
}

function Select({ name, label, value, options }: { name: string; label: string; value: string; options: [string, string][] }) {
  return (
    <label className="block">
      <span className="text-small font-semibold text-ink">{label}</span>
      <select
        name={name}
        defaultValue={value}
        className="mt-1 block h-tap w-full rounded-control border-2 border-ink bg-page px-2 text-body text-ink"
      >
        {options.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
    </label>
  );
}

function WeekView({ week }: { week?: { scored_this_week?: import("@/lib/api").WeekRow[]; new_calls_this_week?: import("@/lib/api").WeekRow[] } }) {
  const scored = week?.scored_this_week ?? [];
  const fresh = week?.new_calls_this_week ?? [];
  return (
    <>
      <Section id="week-results" title="Results this week" sub="Calls whose time ran out this week, and how each person did, highest share right first. Starts again on Monday.">
        {scored.length === 0 ? (
          <p className="text-body text-muted">No calls were checked yet this week. Short calls (up to 2 weeks) get checked first.</p>
        ) : (
          <ol className="divide-y divide-line border-b border-line">
            {scored.map((f, i) => (
              <WeekLine
                key={`${f.source ?? "a"}_${f.id}`}
                f={f}
                rank={f.rank ?? i + 1}
                detail={`${n(f.correct_predictions ?? 0)} of ${n(f.total_predictions ?? 0)} right this week (close calls not counted)`}
              >
                <span className="num text-number font-extrabold text-ink">{Math.round(f.accuracy_rate ?? 0)}%</span>
              </WeekLine>
            ))}
          </ol>
        )}
      </Section>
      {fresh.length > 0 && (
        <Section id="week-new" title="New calls this week">
          <ul className="divide-y divide-line border-b border-line">
            {fresh.map((f) => (
              <WeekLine key={`${f.source ?? "a"}_${f.id}`} f={f}>
                <span className="num text-body font-semibold text-ink">{n(f.new_predictions ?? 0)} new calls</span>
              </WeekLine>
            ))}
          </ul>
        </Section>
      )}
    </>
  );
}

function WeekLine({ f, rank, detail, children }: { f: import("@/lib/api").WeekRow; rank?: number; detail?: string; children: React.ReactNode }) {
  // Community players have profiles on the old site; experts have pages here.
  const href = f.source === "player" ? `/profile/${f.handle}` : `/forecaster/${f.id}`;
  return (
    <li>
      <a href={href} className="flex min-h-tap items-center gap-4 py-3 hover:bg-wash sm:px-2">
        {rank != null && <span className="num w-8 shrink-0 text-small text-muted">{rank}</span>}
        <span className="min-w-0 flex-1">
          <span className="block truncate text-body font-extrabold text-ink">{f.name}</span>
          <span className="block truncate text-small text-muted">
            <Source platform={f.platform} />
          </span>
          {detail && <span className="num block text-small text-muted">{detail}</span>}
        </span>
        <span className="shrink-0 text-right">{children}</span>
      </a>
    </li>
  );
}
