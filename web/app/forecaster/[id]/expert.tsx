// The expert page body, shared by /forecaster/[id] and its later pages of calls.
import { notFound } from "next/navigation";
import { CallList, CallRow } from "@/components/CallRow";
import { MIN_RECORD } from "@/components/ExpertRow";
import { FollowEmail } from "@/components/FollowEmail";
import { Source } from "@/components/Marks";
import { Note, Section } from "@/components/Section";
import { Stat, StatGrid } from "@/components/Stat";
import { TrackChart } from "@/components/TrackChart";
import {
  CALLS_PER_PAGE,
  type Forecaster,
  getForecaster,
  getForecasterSectors,
  getRecordLabels,
  getTrackRecord,
} from "@/lib/api";
import { day, n, pct, year } from "@/lib/format";
import { OLD_SITE, SITE, jsonLd } from "@/lib/site";
import { isOn } from "@/lib/switches";
import { WORDS } from "@/lib/words";

export function parseId(raw: string): number {
  if (!/^\d{1,9}$/.test(raw)) notFound();
  return Number(raw);
}

export async function loadExpert(id: number, page: number) {
  const f = await getForecaster(id, page);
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

export async function ExpertPage({ f, page }: { f: Forecaster; page: number }) {
  // Newest first by the day the call was made (the API can mix waiting calls in after older checked ones).
  const calls = [...(f.predictions ?? [])].sort((a, b) => Date.parse(b.prediction_date ?? "") - Date.parse(a.prediction_date ?? "") || 0);
  const [track, sectors, labels] = await Promise.all([
    getTrackRecord(f.id).catch(() => null),
    getForecasterSectors(f.id).catch(() => null),
    getRecordLabels(calls.map((c) => c.id)).catch(() => ({}) as Record<string, "locked" | "corrected">),
  ]);
  const pc = f.prediction_counts ?? {};
  const checked = pc.evaluated ?? f.total_predictions ?? 0;
  const right = pc.hits ?? f.correct_predictions ?? 0;
  const close = pc.nears ?? 0;
  const waiting = pc.pending ?? 0;
  const ranked = Boolean(track?.ranked && track.beat_market_pct != null);
  const beat = ranked ? (track?.beat_market_pct ?? null) : null;
  const few = checked < MIN_RECORD;
  const wrong = pc.misses ?? Math.max(0, checked - right - close);
  const allCalls = f.total_all_predictions ?? checked + waiting;
  const pages = Math.max(1, Math.ceil(allCalls / CALLS_PER_PAGE));
  const strengths = (sectors?.sector_strengths ?? []).filter((s) => s.count > 0).slice(0, 8);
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
            "@type": f.platform === "institutional" && !f.firm ? "Organization" : "Person",
            name: f.name,
            ...(f.firm ? { worksFor: { "@type": "Organization", name: f.firm } } : {}),
            ...(f.channel_url ? { sameAs: [f.channel_url] } : {}),
          },
        })}
      />

      <header className="max-w-list pt-8 sm:pt-12">
        <p className="text-body text-muted">
          <Source platform={f.platform} />
          {f.firm ? `, ${f.firm}` : ""}
        </p>
        <h1 className="mt-1 text-display font-extrabold text-ink sm:text-display-wide">{f.name}</h1>
        <p className="num mt-4 max-w-text text-lead text-ink">
          {checked > 0 ? (
            <>
              <span className="font-extrabold">{n(right)} right, {n(close)} close, {n(wrong)} wrong</span> on {n(checked)} checked calls.
              {few && <> {WORDS.fewCalls}.</>}
            </>
          ) : (
            <>Every call is still running, so nothing is checked. {WORDS.fewCalls}.</>
          )}
        </p>
        <p className="mt-2 text-small text-muted">
          {f.first_prediction_date && <>Calls since {year(f.first_prediction_date)}. </>}
          {f.last_prediction_at && <>Newest call we have: {day(f.last_prediction_at)}. </>}
          {f.channel_url && /^https?:\/\//.test(f.channel_url) && (
            <a href={f.channel_url} rel="nofollow noopener" target="_blank" className="font-semibold text-ink underline underline-offset-4 hover:decoration-2">
              Their channel<span className="sr-only"> (opens in a new tab)</span>
            </a>
          )}
        </p>

        <StatGrid>
          <Stat
            value={beat == null ? "–" : pct(beat, true)}
            label="Up calls vs the S&P 500"
            note={
              ranked
                ? `Each up call against the S&P 500, 13 weeks after the call, last 2 years (${n(track?.recent_calls ?? 0)} calls).`
                : "Not enough checked up calls in the last 2 years yet."
            }
          />
          <Stat
            value={checked && f.accuracy_rate != null ? pct(f.accuracy_rate) : "–"}
            label="Right"
            note={`On ${n(checked)} checked calls, ${WORDS.closeHalf}.`}
          />
          <Stat
            value={f.avg_return == null ? "–" : pct(f.avg_return, true)}
            label="Average stock move after a call"
            note={`From the day each call was made to the day we checked it, on ${n(checked)} checked calls.`}
          />
          <Stat value={n(waiting)} label="Waiting" note="Calls whose time is not up yet." />
        </StatGrid>
      </header>

      {page === 1 && (
        <>
          {track?.direction_calls && track.direction_calls >= 10 && track.direction_right_pct != null && track.always_up_pct != null ? (
            <Section id="yardstick" title="Better than always saying up?">
              <p className="max-w-text text-body text-ink">
                On {n(track.direction_calls)} checked calls, {f.name} called the direction right{" "}
                <span className="num font-semibold">{pct(track.direction_right_pct)}</span> of the time (counting only whether the stock went the way they said, so close calls are not counted here). Someone who said
                &ldquo;up&rdquo; on every one of the same stocks and days would have been right{" "}
                <span className="num font-semibold">{pct(track.always_up_pct)}</span>.
              </p>
              <Note>
                {track.direction_right_pct > track.always_up_pct + 2
                  ? "So their calls added something beyond a rising market."
                  : track.direction_right_pct < track.always_up_pct - 2
                    ? "So simply saying up would have done better."
                    : "So they did about as well as simply saying up."}
              </Note>
            </Section>
          ) : null}

          {isOn("expertChart") && track?.series && track.series.length > 1 && (
            <Section
              id="vs-sp"
              title="Their up calls against the S&P 500"
              sub="$100 on each of their up calls, held 13 weeks, added up over time. The dashed line is $100 in the S&P 500 over the same days."
            >
              <TrackChart series={track.series} label={`${f.name}'s up calls compared with the S&P 500`} />
            </Section>
          )}

          {strengths.length > 0 && (
            <Section id="industries" title="By industry" sub={`How often their checked calls were right in each industry (${WORDS.closeHalf}).`}>
              <ul className="max-w-text divide-y divide-line border-b border-line">
                {strengths.map((s) => (
                  <li key={s.sector} className="flex items-center justify-between gap-4 py-3">
                    <a href={`/leaderboard?sector=${encodeURIComponent(s.sector)}`} className="min-h-tap content-center text-body font-semibold text-ink underline-offset-4 hover:underline">
                      {s.sector}
                    </a>
                    <span className="num text-right text-body">
                      {s.count < MIN_RECORD ? (
                        <span className="text-small text-muted">{n(s.count)} checked calls, too few to judge</span>
                      ) : (
                        <>
                          <span className="font-extrabold text-ink">{pct(s.accuracy)} right</span>{" "}
                          <span className="text-small text-muted">on {n(s.count)}</span>
                        </>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </Section>
          )}

          {split && (split.bullish || split.bearish) ? (
            <Section id="up-down" title="Up and down calls">
              <p className="num max-w-text text-body text-ink">
                {n(split.bullish ?? 0)} up, {n(split.bearish ?? 0)} down
                {split.neutral ? <>, {n(split.neutral)} hold</> : null}.
              </p>
            </Section>
          ) : null}

          {isOn("expertFollowEmail") && (
            <Section id="follow" title={`Follow ${f.name}`}>
              <FollowEmail id={f.id} name={f.name} />
            </Section>
          )}
        </>
      )}

      <Section
        id="calls"
        title={page === 1 ? "Every call" : `Every call, page ${page} of ${pages}`}
        sub={`Newest first. ${n(allCalls)} calls in total, each with a link to where they said it when we have one.`}
      >
        {calls.length === 0 ? (
          <p className="text-body text-muted">No calls on this page.</p>
        ) : (
          <CallList>
            {calls.map((c) => (
              <CallRow key={c.id} c={c} lock={labels[String(c.id)]} />
            ))}
          </CallList>
        )}
        <nav aria-label="Pages of calls" className="mt-4 flex flex-wrap gap-3">
          {page > 1 && (
            <a href={page === 2 ? `/forecaster/${f.id}#calls` : `/forecaster/${f.id}/calls/${page - 1}`} className="inline-flex min-h-tap items-center rounded-control border-2 border-ink px-4 font-semibold text-ink hover:bg-wash">
              Newer calls
            </a>
          )}
          {page < pages && (
            <a href={`/forecaster/${f.id}/calls/${page + 1}`} className="inline-flex min-h-tap items-center rounded-control border-2 border-ink px-4 font-semibold text-ink hover:bg-wash">
              Older calls
            </a>
          )}
        </nav>
      </Section>

      <Section id="more" title="More about this record">
        <p className="max-w-text text-body text-ink">
          Monthly report cards for {f.name} are still on{" "}
          <a href={`${OLD_SITE}/forecaster/${f.id}`} className="font-semibold underline underline-offset-4 hover:decoration-2">
            the older page<span className="sr-only"> for {f.name}</span>
          </a>
          . To put two people side by side,{" "}
          <a href={`/compare`} className="font-semibold underline underline-offset-4 hover:decoration-2">
            compare forecasters
          </a>
          .
        </p>
      </Section>
    </>
  );
}
