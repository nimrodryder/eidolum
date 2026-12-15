// The expert page body, shared by /forecaster/[id] and its later pages of calls.
import Link from "next/link";
import { notFound } from "next/navigation";
import { CallList, CallRow } from "@/components/CallRow";
import { MIN_RECORD } from "@/components/ExpertRow";
import { FollowEmail } from "@/components/FollowEmail";
import { HowChecked } from "@/components/HowChecked";
import { Source } from "@/components/Marks";
import { Note, Section } from "@/components/Section";
import { Stat, StatGrid } from "@/components/Stat";
import { TrackChart } from "@/components/TrackChart";
import {
  CALLS_PER_PAGE,
  type CallFilter,
  type Forecaster,
  getForecaster,
  getForecasterSectors,
  getRecordLabels,
  getTrackRecord,
} from "@/lib/api";
import { day, n, pct, year } from "@/lib/format";
import { OLD_SITE, SITE, jsonLd } from "@/lib/site";
import { SaveForecaster } from "@/components/SaveForecaster";
import { RecentForm } from "@/components/RecentForm";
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
  wrong: "Wrong calls",
  waiting: "Calls waiting to be checked",
};
const SHOW_OUTCOMES: Record<CallFilter, string[]> = {
  right: ["hit", "correct"],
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
  const [track, sectors, labels] = await Promise.all([
    getTrackRecord(f.id).catch(() => null),
    getForecasterSectors(f.id).catch(() => null),
    getRecordLabels(calls.map((c) => c.id)).catch(
      () => ({}) as Record<string, "locked" | "corrected">,
    ),
  ]);
  const pc = f.prediction_counts ?? {};
  const checked = pc.evaluated ?? f.total_predictions ?? 0;
  const right = pc.hits ?? f.correct_predictions ?? 0;
  const close = pc.nears ?? 0;
  const waiting = pc.pending ?? 0;
  const ranked = Boolean(track?.ranked && track.beat_market_pct != null);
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
  const showCount = show === "right" ? right : show === "wrong" ? wrong : show === "waiting" ? waiting : 0;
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

      <header className="max-w-list pt-8 sm:pt-12">
        <p className="text-body text-muted">
          <Source platform={f.platform} />
          {f.firm ? `, ${f.firm}` : ""}
        </p>
        <h1 className="mt-1 text-display font-extrabold text-ink sm:text-display-wide">
          {f.name}
        </h1>
        <p className="num mt-4 max-w-text text-lead text-ink">
          {checked > 0 ? (
            <>
              <span className="font-extrabold">
                {n(right)} right, {n(close)} close, {n(wrong)} wrong
              </span>{" "}
              on {n(checked)} checked calls.
              {few && <> {WORDS.fewCalls}.</>}
            </>
          ) : (
            <>
              Every call is still running, so nothing is checked.{" "}
              {WORDS.fewCalls}.
            </>
          )}
        </p>
        <p className="mt-2 text-small text-muted">
          {f.first_prediction_date && (
            <>Calls since {year(f.first_prediction_date)}</>
          )}
          {split && (split.bullish || split.bearish) ? (
            <>
              {f.first_prediction_date ? ": " : "Calls: "}
              {n(split.bullish ?? 0)} up, {n(split.bearish ?? 0)} down
              {split.neutral ? <>, {n(split.neutral)} hold (keep the stock as it is)</> : null}
            </>
          ) : null}
          {f.first_prediction_date || split ? ". " : null}
          {f.last_prediction_at && (
            <>Newest call we have: {day(f.last_prediction_at)}. </>
          )}
          {f.channel_url && /^https?:\/\//.test(f.channel_url) && (
            <a
              href={f.channel_url}
              rel="nofollow noopener"
              target="_blank"
              className="font-semibold text-ink underline underline-offset-4 hover:decoration-2"
            >
              Their channel
              <span className="sr-only"> (opens in a new tab)</span>
            </a>
          )}
        </p>

        {first && <RecentForm calls={calls} />}

        {(isOn("savedList") || isOn("compare")) && (
          <div className="mt-4 flex flex-wrap items-start gap-x-5">
            {isOn("savedList") && <SaveForecaster id={f.id} name={f.name} />}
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
          <Stat
            value={beat == null ? "–" : pct(beat, true)}
            label="Average up call vs the S&P 500"
            note={
              ranked
                ? `Each up call against the S&P 500, 13 weeks after the call, last 2 years, on ${n(track?.recent_calls ?? 0)} up calls.`
                : "Not enough checked up calls in the last 2 years yet."
            }
          />
          <Stat
            value={
              checked && f.accuracy_rate != null ? pct(f.accuracy_rate) : "–"
            }
            label="Right"
            note={`On ${n(checked)} checked calls, ${WORDS.closeHalf}.`}
          />
          <Stat
            value={n(waiting)}
            label="Waiting"
            note="Calls whose time is not up yet."
          />
        </StatGrid>
        {yardstick && (
          <div className="mt-4 max-w-text">
            <p className="text-body font-semibold text-ink">Better than always saying up?</p>
            <dl className="num mt-1 text-body text-ink">
              <div className="flex justify-between gap-4">
                <dt>Stock went the way they said</dt>
                <dd className="font-semibold">{pct(yardstick.theirs)}</dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt>Saying &ldquo;up&rdquo; every time</dt>
                <dd className="font-semibold">{pct(yardstick.alwaysUp)}</dd>
              </div>
            </dl>
            <p className="mt-1 text-body text-ink">{yardstick.verdict}</p>
            <p className="mt-1 max-w-note text-small text-muted">
              On {n(yardstick.calls)} calls that said up or down, same stocks and days. Only the direction counts here, so this is not the % right above.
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
        sub={
          show
            ? `Newest first. ${n(showCount)} in total.`
            : `Newest first. ${n(allCalls)} calls in total, each with a link to where they said it when we have one.`
        }
      >
        {isOn("callFilters") && (
          <nav
            aria-label="Show calls"
            className="mb-2 flex flex-wrap gap-x-1 border-b border-line"
          >
            {(
              [
                ["", "All"],
                ["right", "Right"],
                ["wrong", "Wrong"],
                ["waiting", "Waiting"],
              ] as [CallFilter | "", string][]
            ).map(([k, label]) => (
              <a
                key={k || "all"}
                href={
                  k
                    ? `/forecaster/${f.id}/calls/${k}#calls`
                    : `/forecaster/${f.id}#calls`
                }
                aria-current={(show ?? "") === k ? "page" : undefined}
                className={`-mb-px flex min-h-tap items-center border-b-4 px-3 text-body font-semibold ${
                  (show ?? "") === k
                    ? "border-ink text-ink"
                    : "border-transparent text-muted hover:text-ink"
                }`}
              >
                {label}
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
                    <a
                      href={`/leaderboard?sector=${encodeURIComponent(s.sector)}`}
                      className="min-h-tap content-center text-body font-semibold text-ink underline-offset-4 hover:underline"
                    >
                      {s.sector}
                    </a>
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
