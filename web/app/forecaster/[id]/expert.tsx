// The expert page body, shared by /forecaster/[id] and its later pages of calls.
import { notFound } from "next/navigation";
import { CallRow } from "@/components/CallRow";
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
  return `Every public stock call by ${f.name} that Eidolum checked against what the stock really did: right on ${n(right)} of ${n(checked)} checked calls, with links to where each call was made.`;
}

export async function ExpertPage({ f, page }: { f: Forecaster; page: number }) {
  const calls = f.predictions ?? [];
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
  const few = checked < 30;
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
        <h1 className="mt-1 text-display font-semibold tracking-tight text-ink">{f.name}</h1>
        <p className="mt-2 text-body text-muted">
          {f.first_prediction_date && <>Calls since {year(f.first_prediction_date)}. </>}
          {f.last_prediction_at && <>Newest call we have: {day(f.last_prediction_at)}. </>}
          {f.channel_url && /^https?:\/\//.test(f.channel_url) && (
            <a href={f.channel_url} rel="nofollow noopener" target="_blank" className="font-semibold text-ink underline decoration-line underline-offset-4 hover:decoration-brand">
              Their channel
            </a>
          )}
        </p>

        <StatGrid>
          <Stat
            value={beat == null ? "–" : pct(beat, true)}
            tone={beat == null ? "muted" : beat >= 0 ? "up" : "down"}
            label="Beat the S&P 500 by"
            note={
              ranked
                ? `Each up call against the S&P 500, 3 months later, last 2 years (${n(track?.recent_calls ?? 0)} calls).`
                : "Not enough checked up calls in the last 2 years yet."
            }
          />
          <Stat
            value={f.accuracy_rate != null ? pct(f.accuracy_rate) : checked ? pct((100 * right) / checked) : "–"}
            label="Right"
            note={
              <>
                On {n(right)} of {n(checked)} checked calls{close > 0 ? `, and close on ${n(close)} (${WORDS.closeHalf})` : ""}.{few && <span className="text-ink"> {WORDS.fewCalls}.</span>}
              </>
            }
          />
          <Stat
            value={f.avg_return == null ? "–" : pct(f.avg_return, true)}
            tone={f.avg_return == null ? "muted" : f.avg_return >= 0 ? "up" : "down"}
            label="Average gain per call"
            note="If you had followed each call from the day it was made to the day we checked it."
          />
          <Stat value={n(waiting)} label="Waiting" note="Calls whose time is not up yet." />
        </StatGrid>
      </header>

      {page === 1 && (
        <>
          {track?.direction_calls && track.direction_calls >= 10 && track.direction_right_pct != null && track.always_up_pct != null ? (
            <Section id="yardstick" title="Better than always saying up?">
              <p className="max-w-text text-body text-ink">
                On {n(track.direction_calls)} checked calls, {f.name} got the direction right{" "}
                <span className="num font-semibold">{pct(track.direction_right_pct)}</span> of the time. Someone who said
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
            <Section id="industries" title="Where they are right" sub="How often their checked calls came true, by industry.">
              <ul className="max-w-text divide-y divide-line border-y border-line">
                {strengths.map((s) => (
                  <li key={s.sector} className="flex items-center justify-between gap-4 py-3">
                    <a href={`/leaderboard?sector=${encodeURIComponent(s.sector)}`} className="min-h-tap content-center text-body text-ink hover:underline hover:decoration-brand hover:underline-offset-4">
                      {s.sector}
                    </a>
                    <span className="num text-right text-body">
                      <span className="font-semibold text-ink">{pct(s.accuracy)}</span>{" "}
                      <span className="text-small text-muted">of {n(s.count)}</span>
                    </span>
                  </li>
                ))}
              </ul>
            </Section>
          )}

          {split && (split.bullish || split.bearish) ? (
            <Section id="up-down" title="Up and down calls">
              <p className="num max-w-text text-body text-ink">
                <span className="text-up">{n(split.bullish ?? 0)} up</span>, <span className="text-down">{n(split.bearish ?? 0)} down</span>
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
          <ul className="divide-y divide-line border-y border-line">
            {calls.map((c) => (
              <CallRow key={c.id} c={c} lock={labels[String(c.id)]} />
            ))}
          </ul>
        )}
        <nav aria-label="Pages of calls" className="mt-4 flex flex-wrap gap-3">
          {page > 1 && (
            <a href={page === 2 ? `/forecaster/${f.id}#calls` : `/forecaster/${f.id}/calls/${page - 1}`} className="inline-flex min-h-tap items-center rounded-control border border-line px-4 font-semibold text-ink hover:bg-wash">
              Newer calls
            </a>
          )}
          {page < pages && (
            <a href={`/forecaster/${f.id}/calls/${page + 1}`} className="inline-flex min-h-tap items-center rounded-control border border-line px-4 font-semibold text-ink hover:bg-wash">
              Older calls
            </a>
          )}
        </nav>
      </Section>

      <Section id="more" title="More about this record">
        <p className="max-w-text text-body text-ink">
          The portfolio simulator, monthly report cards, reported trades and the list of their current picks are on{" "}
          <a href={`${OLD_SITE}/forecaster/${f.id}`} className="font-semibold underline decoration-line underline-offset-4 hover:decoration-brand">
            the full expert page
          </a>
          . To put two experts side by side,{" "}
          <a href={`/compare`} className="font-semibold underline decoration-line underline-offset-4 hover:decoration-brand">
            compare them
          </a>
          .
        </p>
      </Section>
    </>
  );
}
