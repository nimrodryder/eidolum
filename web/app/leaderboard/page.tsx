import type { Metadata } from "next";
import Link from "next/link";
import { ExpertList, MIN_RECORD, type RowMetric } from "@/components/ExpertRow";
import { Source } from "@/components/Marks";
import { HowChecked } from "@/components/HowChecked";
import { PendingNote } from "@/components/PendingNote";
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
  ["alpha", "Beat the S&P 500 most"],
  ["hit_rate", "Right most often (close counts half)"],
  ["avg_return", "Average move their way, per call"],
];
const SORTS: [RowMetric, string][] = [
  ["alpha", "Beat S&P"],
  ["hit_rate", "% right"],
  ["avg_return", "Average move"],
];
const TIMEFRAMES: [string, string][] = [
  ["all", "Any length"],
  ["short", "Up to 3 months"],
  ["medium", "3 months to a year"],
  ["long", "A year or more"],
];
// 10 is still read from old links, but a ranked list needs 30 (Nimrod, 2026-12-11).
const SHORT_SOURCE: Record<string, string> = { all: "All", wallst: "Wall St", youtube: "YouTube", x: "X" };
const MIN_CALLS = [10, 30, 50, 100];
const MIN_CALL_OPTIONS = MIN_CALLS.filter((m) => m >= MIN_RECORD);
const VIEWS: [string, string][] = [
  ["best", "Overall"],
  ["week", "This week"],
  ["recent", "30 days"],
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
  // "Just checked" says highest first, so make sure it is.
  if (view === "recent") ranked.sort((a, b) => (b.accuracy_rate ?? 0) - (a.accuracy_rate ?? 0));
  const thin = rows.filter((e) => checkedOf(e) < MIN_RECORD).sort((a, b) => a.name.localeCompare(b.name));
  const rankedBy = rows[0]?.ranked_by === "alpha" ? "alpha" : "accuracy";
  const shownMetric: RowMetric = metric === "alpha" && rankedBy !== "alpha" ? "hit_rate" : metric;
  const filters = [sector, source !== "all", timeframe !== "all", minCalls > MIN_RECORD].filter(Boolean).length;
  // The filters in force, in words, so they show even when the panel is folded on a phone.
  const label = (list: [string, string][], v: string) => list.find(([k]) => k === v)?.[1] ?? v;
  const active = [
    source !== "all" ? label(SOURCES, source) : "",
    sector,
    timeframe !== "all" ? label(TIMEFRAMES, timeframe) : "",
    minCalls > MIN_RECORD ? `at least ${minCalls} checked calls` : "",
  ].filter(Boolean);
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
          Analysts, YouTubers and X accounts, checked by one rule.
          <span className="hidden sm:inline"> A title or a subscriber count gets no head start.</span>
        </p>
        {/* Phones have the Search tab; here the box would push the list off the first screen. */}
        <div className="mt-5 hidden sm:block">
          <SearchBox />
        </div>

        <nav aria-label="Views" className="mt-6 flex gap-0 overflow-x-auto border-b border-line sm:gap-2">
          {VIEWS.filter(([k]) => k === "best" || isOn("boardExtraViews")).map(([k, label]) => (
            <Link
              key={k}
              href={k === "week" ? "/leaderboard?tab=week" : keep({ tab: k === "best" ? "" : k })}
              aria-current={view === k ? "page" : undefined}
              className={`-mb-px flex min-h-tap shrink-0 items-center whitespace-nowrap border-b-4 px-2 text-body font-semibold sm:px-3 ${
                view === k ? "border-ink text-ink" : "border-transparent text-muted hover:text-ink"
              }`}
            >
              {label}
            </Link>
          ))}
        </nav>

        {view !== "week" && (
          <form // keyed on the choices in force, so after "Clear filters" the selects show the defaults again
            key={`${view}-${sector}-${source}-${metric}-${timeframe}-${minCalls}-${direction}`} action="/leaderboard" className="mt-4">
            {view === "recent" && <input type="hidden" name="tab" value="recent" />}
            {source !== "all" && <input type="hidden" name="source" value={source} />}
            {metric !== "alpha" && <input type="hidden" name="metric" value={metric} />}
            {/* "Who" is the choice most people want, so it is always in view. */}
            <nav aria-label="Who" className="flex flex-wrap gap-2">
              {SOURCES.map(([k]) => [k, SHORT_SOURCE[k] ?? k] as [string, string]).map(([k, l]) => (
                <Link
                  key={k}
                  href={keep({ source: k === "all" ? "" : k, ...(view === "recent" ? { tab: "recent" } : {}) })}
                  aria-current={source === k ? "page" : undefined}
                  className={`inline-flex min-h-tap min-w-tap items-center justify-center rounded-control border-2 px-3 text-small font-semibold ${
                    source === k ? "border-ink bg-ink text-page" : "border-line text-ink hover:border-ink"
                  }`}
                >
                  {l}
                </Link>
              ))}
            </nav>
            {/* How the list is sorted, always in view (as list pages like TipRanks and Tradestie do). */}
            {view === "best" && (
              <nav aria-label="Sort by" className="mt-2 flex flex-wrap items-center gap-x-1">
                <span className="mr-1 text-small text-muted">Sort by</span>
                {SORTS.map(([k, l]) => (
                  <Link
                    key={k}
                    href={keep({ metric: k === "alpha" ? "" : k })}
                    aria-current={metric === k ? "page" : undefined}
                    className={`inline-flex min-h-tap items-center px-2 text-small font-semibold underline-offset-4 ${
                      metric === k ? "text-ink underline decoration-2" : "text-muted hover:text-ink hover:underline"
                    }`}
                  >
                    {l}
                  </Link>
                ))}
              </nav>
            )}
            <details className="filters group mt-2">
              <summary className="flex min-h-tap cursor-pointer list-none items-center gap-2 text-body font-semibold text-ink [&::-webkit-details-marker]:hidden">
                More filters{filters - (source !== "all" ? 1 : 0) > 0 ? ` (${filters - (source !== "all" ? 1 : 0)})` : ""}{" "}
                <span aria-hidden="true" className="group-open:rotate-180">▾</span>
              </summary>
              <div className="grid gap-3 pt-2 sm:grid-cols-3">
                <Select name="sector" label="Industry" value={sector} options={[["", "All industries"], ...INDUSTRIES.map((s) => [s, s] as [string, string])]} />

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
              <PendingNote />
            </details>
            {active.length > 0 && (
              <p className="mt-2 text-small text-ink">
                Showing: {active.join(", ")}.{" "}
                <Link href={view === "recent" ? "/leaderboard?tab=recent" : metric !== "alpha" ? `/leaderboard?metric=${metric}` : "/leaderboard"} className="inline-flex min-h-tap items-center font-semibold underline underline-offset-4 hover:decoration-2">
                  Clear filters
                </Link>
              </p>
            )}
          </form>
        )}
        {view === "week" && <p className="mt-4 max-w-note text-small text-muted">This week lists everyone, with no filters.</p>}
      </section>

      {view === "week" ? (
        <WeekView week={board.week} />
      ) : (
        <section className="mt-6" aria-label="Forecasters">
          {rows[0]?.min_calls_note && <Note>{rows[0].min_calls_note}</Note>}
          {rows.length > 0 ? (
            <>
              <div className="mt-4">
                <ExpertList
                  rows={ranked}
                  metric={view === "recent" ? "hit_rate" : shownMetric}
                  head={`${n(ranked.length)} ranked`}
                  note={
                    view === "recent"
                      ? "Only calls checked in the last 30 days."
                      : view === "best" && shownMetric === "alpha"
                        ? "More calls weigh more, so +35% on a few calls can rank below +29% on many."
                        : undefined
                  }
                  basis={view === "recent" ? " in 30 days" : ""}
                />
              </div>
              <div className="mt-6">
                <HowChecked
                  lead={
                    view === "recent"
                      ? `This list: only calls checked in the last 30 days, and how often each person was right on them (${WORDS.closeHalf}). Highest first.`
                      : metric === "alpha" && rankedBy === "alpha"
                        ? `This list: the average move of the stocks each forecaster said would ${direction === "bearish" ? "fall" : "rise"}, 13 weeks after each call, next to the S&P 500 in the same weeks, last 2 years. Whoever beat the S&P 500 by the most is first; longer records count for more.`
                        : metric === "alpha"
                          ? `This list: too few checked calls here to compare with the S&P 500, so it is sorted by how often each forecaster was right (${WORDS.closeHalf}).`
                          : metric === "hit_rate"
                            ? `This list: sorted by how often each forecaster was right (${WORDS.closeHalf}).`
                            : "This list: sorted by how far, on average, the stock moved the way each forecaster said, from the call to the check day. A move against them counts as minus."
                  }
                />
              </div>
              {thin.length > 0 && (
                <div className="mt-8">
                  <h2 className="text-title font-extrabold text-ink">{WORDS.fewCalls}</h2>
                  <p className="mb-3 mt-1 max-w-note text-small text-muted">
                    Fewer than {MIN_RECORD} checked calls{view === "recent" ? " in the last 30 days" : ""}, so not ranked. Listed by name.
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
  // Highest share right first, as the heading says, whatever order the server sent.
  // Close counts half here too once the server sends the close count (backend change of 2026-12-15).
  const share = (f: import("@/lib/api").WeekRow) =>
    f.total_predictions ? ((f.hits ?? f.correct_predictions ?? 0) + 0.5 * (f.nears ?? 0)) / f.total_predictions : 0;
  const scored = [...(week?.scored_this_week ?? [])].sort((a, b) => share(b) - share(a) || (b.total_predictions ?? 0) - (a.total_predictions ?? 0));
  const fresh = week?.new_calls_this_week ?? [];
  const closeHalf = scored.some((f) => f.nears != null);
  return (
    <>
      <Section id="week-results" title="Results this week" sub={`Calls whose time ran out this week, for people with 5 or more of them. Highest % right first (${closeHalf ? WORDS.closeHalf : "here a close call counts as not right"}). A week is too short to rank anyone, so there are no places here. Starts again on Monday.`}>
        {scored.length === 0 ? (
          <p className="text-body text-muted">No calls were checked yet this week. Short calls (up to 2 weeks) get checked first.</p>
        ) : (
          <ul className="divide-y divide-line border-b border-line">
            {scored.map((f) => (
              <WeekLine
                key={`${f.source ?? "a"}_${f.id}`}
                f={f}
                detail={
                  f.nears != null
                    ? `${n(f.hits ?? f.correct_predictions ?? 0)} right, ${n(f.nears)} close, ${n(f.misses ?? 0)} wrong of ${n(f.total_predictions ?? 0)}`
                    : `${n(f.correct_predictions ?? 0)} of ${n(f.total_predictions ?? 0)} right`
                }
              >
                <span className="num text-number font-extrabold text-ink">{Math.round(share(f) * 100)}%</span>
              </WeekLine>
            ))}
          </ul>
        )}
      </Section>
      <HowChecked />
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

function WeekLine({ f, detail, children }: { f: import("@/lib/api").WeekRow; detail?: string; children: React.ReactNode }) {
  // Community players have profiles on the old site; experts have pages here.
  const href = f.source === "player" ? `/profile/${f.handle}` : `/forecaster/${f.id}`;
  return (
    <li>
      <a href={href} className="flex min-h-tap items-center gap-4 py-3 hover:bg-wash sm:px-2">
        <span className="min-w-0 flex-1">
          <span className="block truncate text-body font-extrabold text-ink underline underline-offset-4">{f.name}</span>
          <span className="block truncate text-small text-muted">
            <Source platform={f.platform} />
          </span>
          {detail && <span className="num block text-small text-muted">{detail}</span>}
          {f.source === "player" && <span className="block text-small text-muted">Profile on the older site</span>}
        </span>
        <span className="shrink-0 text-right">{children}</span>
      </a>
    </li>
  );
}
