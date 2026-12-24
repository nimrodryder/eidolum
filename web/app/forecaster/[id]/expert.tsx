// The expert page body, shared by /forecaster/[id] and its later pages of calls.
import Link from "next/link";
import { SplitBar } from "@/components/SplitBar";
import { notFound } from "next/navigation";
import { CallList, CallRow } from "@/components/CallRow";
import { MIN_RECORD } from "@/components/ExpertRow";
import { FollowEmail } from "@/components/FollowEmail";
import { HowChecked } from "@/components/HowChecked";
import { Source } from "@/components/Marks";
import { Note, Section } from "@/components/Section";
import { Stat, StatGrid } from "@/components/Stat";
import { Tally } from "@/components/Tally";
import { TrackChart } from "@/components/TrackChart";
import { RecordTag, recordOf } from "@/components/RecordTag";
import { AccuracyLine } from "@/components/AccuracyLine";
import {
  CALLS_PER_PAGE,
  type CallFilter,
  type Forecaster,
  getBoard,
  getForecaster,
  getForecasterSectors,
  getRecordLabels,
  getTrackRecord,
} from "@/lib/api";
import type { SealTag } from "@/lib/api";
import { day, n, pct, plainReturns, year } from "@/lib/format";
import { OLD_SITE, SITE, jsonLd } from "@/lib/site";
import { SaveForecaster } from "@/components/SaveForecaster";
import { RecentForm } from "@/components/RecentForm";
import { StockPick } from "@/components/StockPick";
import { industryCallsHref, industryHref } from "@/lib/industries";
import { isOn } from "@/lib/switches";
import { WORDS } from "@/lib/words";

export function parseId(raw: string): number {
  if (!/^\d{1,9}$/.test(raw)) notFound();
  return Number(raw);
}

export async function loadExpert(id: number, page: number, show?: CallFilter) {
  const f = await getForecaster(id, page, show);
  if (!f || !f.name) notFound();
  return f;
}

export function expertTitle(f: Forecaster) {
  return `${f.name}: stock calls and track record`;
}

export function expertDescription(f: Forecaster) {
  const checked = f.prediction_counts?.evaluated ?? f.total_predictions ?? 0;
  const right = f.prediction_counts?.hits ?? f.correct_predictions ?? 0;
  return `The public record of ${f.name}'s stock calls: ${n(right)} right on ${n(checked)} checked calls, each with its date, what the stock did next, and a link to where it was said.`;
}

const SHOW_LABEL: Record<CallFilter, string> = {
  right: "Right calls",
  close: "Close calls",
  wrong: "Wrong calls",
  waiting: "Calls waiting to be checked",
};
const SHOW_OUTCOMES: Record<CallFilter, string[]> = {
  right: ["hit", "correct"],
  close: ["near"],
  wrong: ["miss", "incorrect"],
  waiting: ["pending"],
};

export async function ExpertPage({
  f,
  page,
  show,
}: {
  f: Forecaster;
  page: number;
  show?: CallFilter;
}) {
  const first = page === 1 && !show;
  // Newest first by the day the call was made (the API can mix waiting calls in after older checked ones).
  // A filtered list is also filtered here, in case the server ignores the filter.
  const calls = [...(f.predictions ?? [])]
    .filter((c) => !show || SHOW_OUTCOMES[show].includes(c.outcome ?? ""))
    .sort(
      (a, b) =>
        Date.parse(b.prediction_date ?? "") -
          Date.parse(a.prediction_date ?? "") || 0,
    );
  const [track, sectors, labels, board] = await Promise.all([
    getTrackRecord(f.id).catch(() => null),
    getForecasterSectors(f.id).catch(() => null),
    getRecordLabels(calls.map((c) => c.id)).catch(
      () => ({}) as Record<string, SealTag>,
    ),
    // The forecasters list, to show where this person stands on it (same query as its default view).
    first ? getBoard({ min_predictions: MIN_RECORD }).catch(() => null) : null,
  ]);
  const pc = f.prediction_counts ?? {};
  const checked = pc.evaluated ?? f.total_predictions ?? 0;
  const right = pc.hits ?? f.correct_predictions ?? 0;
  const close = pc.nears ?? 0;
  const waiting = pc.pending ?? 0;
  const ranked = Boolean(track?.ranked && track.beat_market_pct != null);
  // Their place on the forecasters list and the number it is sorted by, so the
  // figure next to their name there is the figure here.
  const listed = (board?.rows ?? []).filter((r) => (r.scored_count ?? r.total_predictions ?? 0) >= MIN_RECORD);
  const place = listed.findIndex((r) => r.id === f.id);
  const listRow = place >= 0 ? listed[place] : null;
  const lead = listRow?.alpha_score ?? null;
  // The plain moves (their stocks, the S&P 500 in the same weeks): shown instead of the weighted lead.
  // The list row carries the same figures (same calls), so it stands in when the track record lacks them.
  const plain =
    (track?.ranked ? plainReturns(track.stock_return_pct, track.sp500_return_pct) : null) ??
    (listRow ? plainReturns(listRow.avg_stock_return_13w, listRow.avg_sp500_return_13w) : null);
  const plainCalls = track?.ranked && track.stock_return_pct != null ? (track.recent_calls ?? 0) : (listRow?.alpha_calls ?? track?.recent_calls ?? 0);
  // The plain yardstick, next to the big numbers so nobody stops at the flattering ones.
  const yd =
    track?.direction_calls && track.direction_calls >= 10 ? track : null;
  const yardstick =
    yd && yd.direction_right_pct != null && yd.always_up_pct != null
      ? {
          calls: yd.direction_calls ?? 0,
          theirs: yd.direction_right_pct,
          alwaysUp: yd.always_up_pct,
          verdict:
            yd.direction_right_pct > yd.always_up_pct + 2
              ? "Their calls added something beyond a rising market."
              : yd.direction_right_pct < yd.always_up_pct - 2
                ? "Simply saying up would have done better."
                : "About as well as simply saying up.",
        }
      : null;
  const beat = ranked ? (track?.beat_market_pct ?? null) : null;
  const few = checked < MIN_RECORD;
  const wrong = pc.misses ?? Math.max(0, checked - right - close);
  const allCalls = f.total_all_predictions ?? checked + waiting;
  const pages = Math.max(1, Math.ceil(allCalls / CALLS_PER_PAGE));
  // A filtered list (right / wrong / waiting) pages the same way, using the record's own counts.
  const showCount = show === "right" ? right : show === "close" ? close : show === "wrong" ? wrong : show === "waiting" ? waiting : 0;
  const showPages = Math.max(1, Math.ceil(showCount / CALLS_PER_PAGE));
  const strengths = (sectors?.sector_strengths ?? [])
    .filter((s) => s.count > 0)
    .slice(0, 8);
  const split = sectors?.prediction_counts;

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={jsonLd({
          "@context": "https://schema.org",
          "@type": "ProfilePage",
          url: `${SITE}/forecaster/${f.id}`,
          mainEntity: {
            "@type":
              f.platform === "institutional" && !f.firm
                ? "Organization"
                : "Person",
            name: f.name,
            ...(f.firm
              ? { worksFor: { "@type": "Organization", name: f.firm } }
              : {}),
            ...(f.channel_url ? { sameAs: [f.channel_url] } : {}),
          },
        })}
      />

      <header className="pt-8 sm:pt-12 lg:pt-16">
        <p className="text-body text-muted">
          <Source platform={f.platform} />
          {f.firm ? `, ${f.firm}` : ""}
        </p>
        <h1 className="mt-1 max-w-list text-display font-extrabold text-ink sm:text-display-wide">
          {f.name}
        </h1>
        <RecordTag block={f.whole_record} withWhy className="mt-2 block max-w-text text-body" />
        {checked > 0 ? (
          <>
            {/* The record as register fields: the same four columns as every list row. */}
            {/* Set large: the record is the picture of this page. The words Right and
                Wrong carry their result colour; the figures stay ink. */}
            <Tally
              className="mt-6 border-t-2 border-ink pt-3 lg:gap-x-8 lg:pt-4"
              items={[
                { label: "Right", value: right, tone: "text-result-right" },
                { label: "Close", value: close },
                { label: "Wrong", value: wrong, tone: "text-result-wrong" },
                { label: "Checked", value: checked, tone: "text-muted" },
              ]}
            />
            {isOn("splitBars") && (
              <SplitBar
                className="mt-3"
                parts={[
                  { label: "Right", value: right, tone: "right" },
                  { label: "Close", value: close, tone: "close" },
                  { label: "Wrong", value: wrong, tone: "wrong" },
                ]}
              />
            )}
            {/* The record verdict under the name already says "fewer than 30 checked calls". */}
            {few && !recordOf(f.whole_record) && <p className="mt-1 text-small text-ink">{WORDS.fewCalls}.</p>}
          </>
        ) : (
          <p className="num mt-4 max-w-text text-lead text-ink">
            Every call is still running, so nothing is checked. {WORDS.fewCalls}.
          </p>
        )}
        <p className="mt-2 text-small text-muted">
          {f.first_prediction_date && (
            <>Calls since {year(f.first_prediction_date)}</>
          )}
          {split && (split.bullish || split.bearish) ? (
            <>
              {f.first_prediction_date ? ": " : "Calls: "}
              {n(split.bullish ?? 0)} up, {n(split.bearish ?? 0)} down
              {split.neutral ? <>, {n(split.neutral)} hold</> : null}
            </>
          ) : null}
          {f.first_prediction_date || split ? ". " : null}
          {f.last_prediction_at && (
            <>Newest: {day(f.last_prediction_at)}. </>
          )}
          {f.channel_url && /^https?:\/\//.test(f.channel_url) && (
            <a
              href={f.channel_url}
              rel="nofollow noopener"
              target="_blank"
              className="font-semibold text-ink underline underline-offset-4 hover:decoration-2"
            >
              {linkWord(f.channel_url)}
              <span className="sr-only"> (opens in a new tab)</span>
            </a>
          )}
        </p>

        {first && <RecentForm calls={calls} />}

        {(isOn("savedList") || isOn("compare")) && (
          <div className="mt-4 flex flex-wrap items-start gap-x-5">
            {isOn("savedList") && <SaveForecaster id={f.id} name={f.name} record={`${n(right)} right, ${n(close)} close, ${n(wrong)} wrong of ${n(checked)} checked`} />}
            {isOn("compare") && (
              <Link href={`/compare?a=${f.id}`} className="inline-flex min-h-tap items-center text-body font-semibold text-ink underline underline-offset-4 hover:decoration-2">
                Compare with someone
              </Link>
            )}
          </div>
        )}

        {/* Later and filtered pages keep the header short: the list is what you came for. */}
        {first ? (
          <>
        <StatGrid>
          {plain ? (
            <Stat
              value={pct(plain.stock, true)}
              label="Their stocks, 3 months later"
              note={
                <>
                  S&amp;P 500 {pct(plain.sp, true)} in the same weeks. Average of {n(plainCalls)} up calls, last 2 years
                  {listRow ? `; number ${place + 1} of ${listed.length} on the list` : ""}.
                </>
              }
            />
          ) : lead != null && listRow ? (
            <Stat
              value={pct(lead, true)}
              label="Weighted lead over the S&P 500"
              note={
                <>
                  Number {place + 1} of {listed.length} on the list. {pct(listRow.alpha ?? beat, true)} average over the S&P 500 on{" "}
                  {n(listRow.alpha_calls ?? track?.recent_calls ?? 0)} up calls; more calls weigh more.
                </>
              }
            />
          ) : (
            <Stat
              value={beat == null ? <span className="text-body font-semibold text-muted">Not shown yet</span> : pct(beat, true)}
              label="Average lead per up call over the S&P 500"
              note={ranked ? `Each up call against the S&P 500, 13 weeks after the call, last 2 years, on ${n(track?.recent_calls ?? 0)} up calls.` : leadMissing(track)}
            />
          )}
          <Stat
            value={
              checked && f.accuracy_rate != null ? pct(f.accuracy_rate) : "–"
            }
            label="Right, close counts half"
            note={`(${n(right)} right + half of ${n(close)} close) ÷ ${n(checked)} checked`}
          />
          <Stat
            value={n(waiting)}
            label="Waiting"
            note="Time not up yet."
          />
        </StatGrid>
        {yardstick && (
          <div className="mt-4 max-w-text">
            <p className="text-body font-semibold text-ink">Better than always saying up?</p>
            <p className="num mt-1 max-w-text text-body text-ink">
              On {n(yardstick.calls)} calls that said up or down, the stock went their way {pct(yardstick.theirs)} of the time.
              Always saying up on the same stocks and days: {pct(yardstick.alwaysUp)}. {yardstick.verdict}
            </p>
          </div>
        )}
            <HowChecked />
          </>
        ) : (
          <p className="mt-3 text-body">
            <Link href={`/forecaster/${f.id}`} className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
              Their full record and how it is worked out
            </Link>
          </p>
        )}
      </header>

      <Section
        id="calls"
        title={
          show
            ? `${SHOW_LABEL[show]}${page > 1 ? `, page ${page} of ${showPages}` : ""}`
            : page === 1
              ? "Every call"
              : `Every call, page ${page} of ${pages}`
        }
        sub={isOn("callFilters") ? undefined : `${n(show ? showCount : allCalls)} in total, newest first.`}
      >
        {isOn("callFilters") && (
          <nav
            aria-label="Show calls"
            className="mb-2 flex flex-wrap border-b border-line"
          >
            {(
              [
                ["", "All", allCalls],
                ["right", "Right", right],
                ["close", "Close", close],
                ["wrong", "Wrong", wrong],
                ["waiting", "Waiting", waiting],
              ] as [CallFilter | "", string, number][]
            ).map(([k, label, count]) => (
              <a
                key={k || "all"}
                href={
                  k
                    ? `/forecaster/${f.id}/calls/${k}#calls`
                    : `/forecaster/${f.id}#calls`
                }
                aria-current={(show ?? "") === k ? "page" : undefined}
                className={`-mb-px flex min-h-tap shrink-0 items-center whitespace-nowrap border-b-4 px-2 text-body font-semibold sm:px-3 ${
                  (show ?? "") === k
                    ? "border-ink text-ink"
                    : "border-transparent text-muted hover:text-ink"
                }`}
              >
                {label}
                <span className="num ml-1.5 font-normal">{n(count)}</span>
              </a>
            ))}
          </nav>
        )}
        {calls.length === 0 ? (
          <p className="text-body text-muted">
            {show
              ? `No ${SHOW_LABEL[show].toLowerCase()} on the record yet.`
              : "No calls on this page."}
          </p>
        ) : (
          <CallList>
            {calls.map((c) => (
              <CallRow key={c.id} c={c} lock={labels[String(c.id)]} />
            ))}
          </CallList>
        )}
        <nav aria-label="Pages of calls" className="mt-4 flex flex-wrap gap-3">
          {page > 1 && (
            <a
              href={
                show
                  ? page === 2
                    ? `/forecaster/${f.id}/calls/${show}#calls`
                    : `/forecaster/${f.id}/calls/${show}/${page - 1}#calls`
                  : page === 2
                    ? `/forecaster/${f.id}#calls`
                    : `/forecaster/${f.id}/calls/${page - 1}#calls`
              }
              className="inline-flex min-h-tap items-center rounded-control border-2 border-ink px-4 font-semibold text-ink hover:bg-wash"
            >
              Newer calls
            </a>
          )}
          {page < (show ? showPages : pages) && (
            <a
              href={show ? `/forecaster/${f.id}/calls/${show}/${page + 1}#calls` : `/forecaster/${f.id}/calls/${page + 1}#calls`}
              className="inline-flex min-h-tap items-center rounded-control border-2 border-ink px-4 font-semibold text-ink hover:bg-wash"
            >
              Older calls
            </a>
          )}
        </nav>
      </Section>

      {first && (
        <>
          {isOn("expertAccuracyLine") && (f.accuracy_over_time?.length ?? 0) > 2 && (
            <Section id="over-time" title="How their % right changed" sub={`After each checked call, from their 10th on (${WORDS.closeHalf}).`}>
              <AccuracyLine points={f.accuracy_over_time ?? []} name={f.name} />
            </Section>
          )}

          {isOn("expertChart") && track?.series && track.series.length > 1 && (
            <Section
              id="vs-sp"
              title="Their up calls against the S&P 500"
              sub="$100 on each of their up calls, held 13 weeks, added up over time. The dashed line is $100 in the S&P 500 over the same days."
            >
              <TrackChart
                series={track.series}
                label={`${f.name}'s up calls compared with the S&P 500`}
              />
            </Section>
          )}

          {isOn("stockCalls") && (
            <Section id="by-stock" title="Their calls on one stock">
              <StockPick id={f.id} name={f.name} tickers={[...new Set(calls.map((c) => c.ticker))].slice(0, 6)} />
            </Section>
          )}

          {isOn("expertDirections") && split && (split.bullish || split.bearish) ? (
            <Section id="directions" title="Up or down" sub="What they said on every call on the record, checked or not.">
              <Tally
                size="title"
                className="max-w-text pt-2"
                items={[
                  { label: "Calls", value: split.all ?? (split.bullish ?? 0) + (split.bearish ?? 0) + (split.neutral ?? 0) },
                  { label: "Said up", value: split.bullish ?? 0 },
                  { label: "Said down", value: split.bearish ?? 0 },
                  { label: "Hold", value: split.neutral ?? 0 },
                ]}
              />
              {isOn("splitBars") && (
                <SplitBar
                  className="mt-3 max-w-text"
                  parts={[
                    { label: "Said up", value: split.bullish ?? 0, tone: "up" },
                    { label: "Said down", value: split.bearish ?? 0, tone: "down" },
                    { label: "Hold", value: split.neutral ?? 0, tone: "rest" },
                  ]}
                />
              )}
            </Section>
          ) : null}

          {strengths.length > 0 && (
            <Section
              id="industries"
              title="By industry"
              sub={`How often their checked calls were right in each industry (${WORDS.closeHalf}).`}
            >
              <ul className="max-w-text divide-y divide-line border-b border-line">
                {strengths.map((s) => (
                  <li
                    key={s.sector}
                    className="flex flex-wrap items-center justify-between gap-x-4 py-3"
                  >
                    <span className="flex flex-wrap items-baseline gap-x-4">
                      {isOn("industryCalls") ? (
                        <Link
                          href={industryCallsHref(f.id, s.sector)}
                          className="min-h-tap content-center text-body font-semibold text-ink underline underline-offset-4 hover:decoration-2"
                        >
                          {s.sector}
                          <span className="sr-only">: {f.name}&rsquo;s calls in this industry</span>
                        </Link>
                      ) : null}
                      <a
                        href={industryHref(s.sector)}
                        className={
                          isOn("industryCalls")
                            ? "min-h-tap content-center text-small text-muted underline underline-offset-4 hover:text-ink"
                            : "min-h-tap content-center text-body font-semibold text-ink underline-offset-4 hover:underline"
                        }
                      >
                        {isOn("industryCalls") ? <>Everyone in {s.sector}</> : s.sector}
                      </a>
                    </span>
                    <span className="num text-body">
                      {s.count < MIN_RECORD ? (
                        <span className="text-small text-muted">
                          {n(s.count)} checked calls, too few to judge
                        </span>
                      ) : (
                        <>
                          <span className="font-extrabold text-ink">
                            {pct(s.accuracy)} right
                          </span>{" "}
                          <span className="text-small text-muted">
                            on {n(s.count)} checked calls
                          </span>
                        </>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </Section>
          )}


          {isOn("expertFollowEmail") && (
            <Section id="follow" title={`Get ${f.name}'s new calls by email`}>
              <FollowEmail id={f.id} name={f.name} />
            </Section>
          )}

        </>
      )}

      <Section id="more" title="More about this record">
        <p className="max-w-text text-body text-ink">
          Monthly report cards for {f.name} are still on{" "}
          <a
            href={`${OLD_SITE}/forecaster/${f.id}`}
            className="font-semibold underline underline-offset-4 hover:decoration-2"
          >
            the older page<span className="sr-only"> for {f.name}</span>
          </a>
          .
        </p>
      </Section>
    </>
  );
}

/** What their own link is, in words: a bank's link is its website, not a "channel". */
function linkWord(url: string): string {
  let host = "";
  try {
    host = new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "Their page";
  }
  if (/(^|\.)(youtube\.com|youtu\.be)$/.test(host)) return "Their channel";
  if (/(^|\.)(x\.com|twitter\.com)$/.test(host)) return "Their X account";
  if (/(^|\.)sec\.gov$/.test(host)) return "Their SEC filings";
  if (/(^|\.)stocktwits\.com$/.test(host)) return "Their StockTwits page";
  return "Their website";
}

/** Why the average lead is not shown, with the counts it rests on. */
function leadMissing(track: { recent_calls?: number; min_calls?: number; total_picks?: number } | null | undefined): string {
  const recent = track?.recent_calls ?? 0;
  const min = track?.min_calls ?? 10;
  const older = (track?.total_picks ?? 0) - recent;
  if (recent === 0) {
    return older > 0
      ? `None of their up calls from the last 2 years has its 3-month result yet (${n(older)} older ones do). Shown from ${n(min)}.`
      : "None of their up calls has its 3-month result yet.";
  }
  return `Only ${n(recent)} of their up calls from the last 2 years ${recent === 1 ? "has" : "have"} a 3-month result. Shown from ${n(min)}.`;
}
