import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { isOn } from "@/lib/switches";
import { HowChecked } from "@/components/HowChecked";
import { Outcome, Said, Source } from "@/components/Marks";
import { SavedList } from "@/components/SavedList";
import { Note, Section } from "@/components/Section";
import { type Forecaster, type TrackRecord, getBoard, getForecaster, getHeadToHead, getTrackRecord } from "@/lib/api";
import { n, pct } from "@/lib/format";
import { stockHref } from "@/lib/site";
import { WORDS } from "@/lib/words";
import { MIN_RECORD } from "@/components/ExpertRow";

// Two forecasters side by side, at the old site's address (/compare?a=624&b=5838),
// so links from the plug-in and from emails keep working.

export const metadata: Metadata = {
  title: "Compare two forecasters",
  alternates: { canonical: "/compare" },
  robots: { index: false, follow: true },
};

type SP = Record<string, string | string[] | undefined>;
const idOf = (v: string | string[] | undefined) => {
  const s = Array.isArray(v) ? v[0] : v;
  return s && /^\d{1,9}$/.test(s) ? Number(s) : null;
};

export default async function Compare({ searchParams }: PageProps<"/compare">) {
  if (!isOn("compare")) notFound();
  const sp = (await searchParams) as SP;
  const a = idOf(sp.a);
  const b = idOf(sp.b);
  if (a && b && a !== b) return <Both a={a} b={b} />;
  return <Pick a={a} />;
}

/** Step 1 or 2: choose who to compare, from your saved list or the top of the record. */
async function Pick({ a }: { a: number | null }) {
  const [first, board] = await Promise.all([
    a ? getForecaster(a).catch(() => null) : null,
    getBoard({ min_predictions: MIN_RECORD }).catch(() => ({ rows: [] })),
  ]);
  const top = board.rows.filter((r) => r.id !== a).slice(0, 10);
  const href = (id: number) => (first ? `/compare?a=${first.id}&b=${id}` : `/compare?a=${id}`);
  return (
    <section className="max-w-list pt-8 sm:pt-12">
      <h1 className="text-display font-extrabold text-ink">
        {first ? <>Compare {first.name} with&hellip;</> : "Compare two forecasters"}
      </h1>
      <p className="mt-3 max-w-text text-lead text-ink">
        {first ? "Pick the second person." : "Pick the first person, then the second. Same rule, same numbers, side by side."}
      </p>
      {first && (
        <p className="mt-2 text-body">
          <Link href="/compare" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
            Start again with someone else
          </Link>
        </p>
      )}
      <div className="mt-8">
        <h2 className="text-body font-semibold text-ink">From your list</h2>
        <div className="mt-2">
          <SavedList
            pick
            pickFor={first?.id ?? undefined}
            empty={
              <p className="border-y border-line py-3 text-small text-muted">
                Nobody saved yet. On any forecaster&rsquo;s page, press &ldquo;Save to your list&rdquo;.
              </p>
            }
          />
        </div>
      </div>
      {top.length > 0 && (
        <div className="mt-8">
          <h2 className="text-body font-semibold text-ink">From the top of the record</h2>
          <ul className="mt-2 divide-y divide-line border-b border-t-2 border-b-line border-t-ink">
            {top.map((r) => (
              <li key={r.id}>
                <Link href={href(r.id)} className="group flex min-h-tap items-center justify-between gap-3 py-2 hover:bg-wash sm:px-2">
                  <span className="truncate text-body font-extrabold text-ink underline-offset-4 group-hover:underline">{r.name}</span>
                  <span className="shrink-0 text-right text-small text-muted">
                    <Source platform={r.platform} />
                    {r.accuracy_rate != null && (r.scored_count ?? 0) > 0 && (
                      <span className="num block">
                        {Math.round(r.accuracy_rate)}% right on {n(r.scored_count ?? 0)} checked
                      </span>
                    )}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="mt-6 text-body">
        <Link href="/search" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
          Find someone else by name
        </Link>
      </p>
    </section>
  );
}

type Side = { f: Forecaster; track: TrackRecord | null };

async function Both({ a, b }: { a: number; b: number }) {
  const [fa, fb, ta, tb, h2h] = await Promise.all([
    getForecaster(a).catch(() => null),
    getForecaster(b).catch(() => null),
    getTrackRecord(a).catch(() => null),
    getTrackRecord(b).catch(() => null),
    getHeadToHead(a, b).catch(() => []),
  ]);
  if (!fa?.name || !fb?.name) {
    return (
      <section className="max-w-list pt-8 sm:pt-12">
        <h1 className="text-display font-extrabold text-ink">One of these two is not on the record</h1>
        <p className="mt-3 text-body text-ink">
          The link may be old.{" "}
          <Link href="/compare" className="font-semibold underline underline-offset-4 hover:decoration-2">
            Pick two forecasters
          </Link>
          .
        </p>
      </section>
    );
  }
  const L: Side = { f: fa, track: ta };
  const R: Side = { f: fb, track: tb };
  return (
    <>
      <section className="max-w-list pt-8 sm:pt-12">
        <h1 className="text-display font-extrabold text-ink">
          {fa.name} and {fb.name}
        </h1>
        <p className="mt-3 max-w-text text-body text-ink">Their records side by side, by the same rule. This compares records, not who to follow.</p>
        <p className="mt-1 flex flex-wrap gap-x-5 text-body">
          <Link href={`/compare?a=${fb.id}&b=${fa.id}`} className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
            Swap sides
          </Link>
          <Link href={`/compare?a=${fa.id}`} className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
            Change the second person
          </Link>
        </p>
      </section>

      <Section id="side-by-side" title="Side by side">
        <table className="w-full border-collapse text-left">
          <caption className="sr-only">
            {fa.name} and {fb.name}, the same numbers for each
          </caption>
          <thead>
            <tr className="border-b border-line">
              <th scope="col" className="w-2/5 py-2 text-small font-semibold text-muted">
                <span className="sr-only">Measure</span>
              </th>
              {[fa, fb].map((f) => (
                <th key={f.id} scope="col" className="py-2 pl-3 align-bottom text-body font-extrabold text-ink">
                  <Link href={`/forecaster/${f.id}`} className="inline-flex min-h-tap items-end underline decoration-1 underline-offset-4 hover:decoration-2">
                    {f.name}
                  </Link>
                  <span className="block text-small font-normal text-muted">
                    <Source platform={f.platform} />
                    {f.firm ? `, ${f.firm}` : ""}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="num">
            <Row label="Checked calls" a={tally(L)} b={tally(R)} />
            <Row label={`Right (${WORDS.closeHalf})`} a={right(L)} b={right(R)} strong />
            <Row label="Average up call vs the S&P 500, 13 weeks" a={beat(L)} b={beat(R)} strong />
            <Row label="Stock went the way they said" a={direction(L)} b={direction(R)} />
            <Row label="Saying “up” every time, same calls" a={alwaysUp(L)} b={alwaysUp(R)} />
            <Row label="Waiting to be checked" a={n(fa.prediction_counts?.pending ?? 0)} b={n(fb.prediction_counts?.pending ?? 0)} />
          </tbody>
        </table>
        <Note>A % on fewer than {MIN_RECORD} checked calls is too few to judge, and says so.</Note>
        <HowChecked />
      </Section>

      <Section
        id="same-calls"
        title="Same stock, same day"
        sub={h2h.length ? "Calls both of them made on the same stock on the same day, and how each turned out." : undefined}
      >
        {h2h.length === 0 ? (
          <p className="py-3 text-body text-muted">They never made a checked call on the same stock on the same day.</p>
        ) : (
          <>
          <p aria-hidden="true" className="flex gap-3 border-b border-line pb-2 text-small font-semibold text-muted sm:px-2">
            <span className="w-16 shrink-0">Stock</span>
            <span className="flex-1">{fa.name}</span>
            <span className="flex-1">{fb.name}</span>
          </p>
          <ul className="divide-y divide-line border-b border-line">
            {h2h.map((h, i) => (
              <li key={`${h.ticker}-${i}`} className="flex items-baseline gap-3 py-2.5 sm:px-2">
                <Link href={stockHref(h.ticker)} className="inline-flex min-h-tap w-16 shrink-0 items-center font-extrabold text-ink underline decoration-1 underline-offset-4 hover:decoration-2">
                  <span translate="no">{h.ticker}</span>
                </Link>
                <span className="flex-1 text-small text-ink">
                  <span className="sr-only">{fa.name}: </span>
                  Said <Said direction={h.a_direction} />, <Outcome outcome={h.a_outcome} />
                </span>
                <span className="flex-1 text-small text-ink">
                  <span className="sr-only">{fb.name}: </span>
                  Said <Said direction={h.b_direction} />, <Outcome outcome={h.b_outcome} />
                </span>
              </li>
            ))}
          </ul>
          </>
        )}
        <Note>{WORDS.notAdviceShort}</Note>
      </Section>
    </>
  );
}

function Row({ label, a, b, strong = false }: { label: string; a: React.ReactNode; b: React.ReactNode; strong?: boolean }) {
  const cls = strong ? "text-number font-extrabold" : "text-body font-semibold";
  return (
    <tr className="border-b border-line align-top">
      <th scope="row" className="py-3 pr-2 text-small font-semibold text-ink">
        {label}
      </th>
      <td className={`py-3 pl-3 text-ink ${cls}`}>{a}</td>
      <td className={`py-3 pl-3 text-ink ${cls}`}>{b}</td>
    </tr>
  );
}

const counts = (s: Side) => {
  const pc = s.f.prediction_counts ?? {};
  const checked = pc.evaluated ?? s.f.total_predictions ?? 0;
  const r = pc.hits ?? s.f.correct_predictions ?? 0;
  const c = pc.nears ?? 0;
  return { checked, r, c, w: pc.misses ?? Math.max(0, checked - r - c) };
};

function tally(s: Side) {
  const { checked, r, c, w } = counts(s);
  return (
    <>
      {n(checked)}
      <span className="block text-small font-normal text-muted">
        {n(r)} right, {n(c)} close, {n(w)} wrong
      </span>
    </>
  );
}

function right(s: Side) {
  const { checked } = counts(s);
  if (!checked || s.f.accuracy_rate == null) return "–";
  return (
    <>
      {pct(s.f.accuracy_rate)}
      {checked < MIN_RECORD && <span className="block text-small font-normal text-muted">{WORDS.fewCalls}</span>}
    </>
  );
}

function beat(s: Side) {
  const t = s.track;
  if (!t?.ranked || t.beat_market_pct == null) return <span className="text-body font-semibold text-muted">Too few up calls</span>;
  return (
    <>
      {pct(t.beat_market_pct, true)}
      <span className="block text-small font-normal text-muted">on {n(t.recent_calls ?? 0)} up calls</span>
    </>
  );
}

const yard = (s: Side) => (s.track?.direction_calls && s.track.direction_calls >= 10 ? s.track : null);
function direction(s: Side) {
  const y = yard(s);
  return y?.direction_right_pct != null ? (
    <>
      {pct(y.direction_right_pct)}
      <span className="block text-small font-normal text-muted">on {n(y.direction_calls ?? 0)} calls</span>
    </>
  ) : (
    "–"
  );
}
function alwaysUp(s: Side) {
  const y = yard(s);
  return y?.always_up_pct != null ? pct(y.always_up_pct) : "–";
}
