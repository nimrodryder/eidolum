import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { isOn } from "@/lib/switches";
import { HowChecked } from "@/components/HowChecked";
import { Outcome, Said, Source } from "@/components/Marks";
import { SavedList } from "@/components/SavedList";
import { Note, Section } from "@/components/Section";
import { type Forecaster, type TrackRecord, getBoard, getForecaster, getHeadToHead, getTrackRecord, searchExperts } from "@/lib/api";
import { day, n, pct, plainReturns } from "@/lib/format";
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
  const rawQ = Array.isArray(sp.q) ? sp.q[0] : sp.q;
  return <Pick a={a} q={rawQ?.trim().slice(0, 60) ?? ""} />;
}

/** Step 1 or 2: choose who to compare, from your saved list or the top of the record. */
async function Pick({ a, q }: { a: number | null; q: string }) {
  const [first, board, found] = await Promise.all([
    a ? getForecaster(a).catch(() => null) : null,
    getBoard({ min_predictions: MIN_RECORD }).catch(() => ({ rows: [] })),
    q ? searchExperts(q).catch(() => null) : [],
  ]);
  const lost = a != null && !first?.name;
  const top = board.rows.filter((r) => r.id !== a && (r.scored_count ?? 0) >= MIN_RECORD).slice(0, 10);
  const people = (found ?? []).filter((e) => e.id !== a);
  const href = (id: number) => (first?.name ? `/compare?a=${first.id}&b=${id}` : `/compare?a=${id}`);
  const tally = (r: (typeof top)[number]) => {
    const checked = r.scored_count ?? 0;
    const right = r.hits ?? r.correct_predictions ?? 0;
    const close = r.nears ?? 0;
    return `${n(right)} right, ${n(close)} close, ${n(r.misses ?? Math.max(0, checked - right - close))} wrong of ${n(checked)}`;
  };
  return (
    <section className="max-w-list pt-8 sm:pt-12">
      <h1 className="text-display font-extrabold text-ink">
        {first?.name ? <>Compare {first.name} with&hellip;</> : "Compare two forecasters"}
      </h1>
      {lost && (
        <p role="status" className="mt-3 max-w-text border-l-2 border-ink pl-3 text-body text-ink">
          We could not load that person. Pick again.
        </p>
      )}
      <p className="mt-3 max-w-text text-lead text-ink">
        {first?.name ? "Pick the second person." : "Pick the first person, then the second. Same rule, same numbers, side by side."}
      </p>
      {first?.name && (
        <p className="mt-2 text-body">
          <Link href="/compare" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
            Start again with someone else
          </Link>
        </p>
      )}
      <form action="/compare" method="get" role="search" className="mt-6 flex flex-wrap items-end gap-2">
        {first?.name && <input type="hidden" name="a" value={first.id} />}
        <label className="flex min-w-40 flex-1 flex-col text-small font-semibold text-ink">
          Find someone by name
          <input
            name="q"
            defaultValue={q}
            minLength={2}
            autoComplete="off"
            className="mt-1 h-tap w-full rounded-control border-2 border-ink bg-page px-3 text-body font-normal text-ink"
          />
        </label>
        <button type="submit" className="h-tap shrink-0 rounded-control bg-ink px-4 text-body font-semibold text-page hover:opacity-90">
          Find
        </button>
      </form>
      {q && (
        <div className="mt-4">
          <h2 className="text-body font-semibold text-ink">Names like &ldquo;{q}&rdquo;</h2>
          {found == null ? (
            <p className="mt-2 border-y border-line py-3 text-small text-ink">Search did not answer. Try again in a minute.</p>
          ) : people.length === 0 ? (
            <p className="mt-2 border-y border-line py-3 text-small text-ink">Nobody else by that name. Check the spelling, or pick from below.</p>
          ) : (
            <ul className="mt-2 divide-y divide-line border-b border-t-2 border-b-line border-t-ink">
              {people.map((e) => (
                <li key={e.id}>
                  <Link href={href(e.id)} className="group flex min-h-tap items-center justify-between gap-3 py-2 hover:bg-wash sm:-mx-2 sm:px-2">
                    <span className="truncate text-body font-extrabold text-ink underline underline-offset-4">{e.name}</span>
                    <span className="shrink-0 text-right text-small text-muted">
                      <Source platform={e.platform} />
                      <span className="num block">{n(e.scored_predictions ?? 0)} checked calls</span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <div className="mt-8">
        <h2 className="text-body font-semibold text-ink">From your list</h2>
        <div className="mt-2">
          <SavedList
            pick
            pickFor={first?.name ? first.id : undefined}
            empty={
              <p className="border-y border-line py-3 text-small text-muted">
                Nobody saved yet. On any forecaster&rsquo;s page, press &ldquo;Save to your list&rdquo;.
              </p>
            }
            emptyOther={
              <p className="border-y border-line py-3 text-small text-muted">
                Nobody else on your list. On any forecaster&rsquo;s page, press &ldquo;Save to your list&rdquo;.
              </p>
            }
          />
        </div>
      </div>
      {top.length > 0 && (
        <div className="mt-8">
          <h2 className="text-body font-semibold text-ink">From the top of the record</h2>
          <p className="mt-1 text-small text-muted">People with {MIN_RECORD} or more checked calls.</p>
          <ul className="mt-2 divide-y divide-line border-b border-t-2 border-b-line border-t-ink">
            {top.map((r) => (
              <li key={r.id}>
                <Link href={href(r.id)} className="group flex min-h-tap flex-col justify-center py-2 hover:bg-wash sm:-mx-2 sm:px-2">
                  <span className="text-body font-extrabold text-ink underline underline-offset-4 group-hover:decoration-2">{r.name}</span>
                  <span className="text-small text-muted">
                    <Source platform={r.platform} />
                  </span>
                  <span className="num text-small text-muted">{tally(r)} checked</span>
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

type Side = { f: Forecaster; track: TrackRecord | null };

async function Both({ a, b }: { a: number; b: number }) {
  const [fa, fb, ta, tb, h2h, board] = await Promise.all([
    getForecaster(a).catch(() => null),
    getForecaster(b).catch(() => null),
    getTrackRecord(a).catch(() => null),
    getTrackRecord(b).catch(() => null),
    getHeadToHead(a, b).catch(() => []),
    getBoard({ min_predictions: MIN_RECORD }).catch(() => ({ rows: [] })),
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
  // Where each stands on the forecasters list, by the number it is sorted by.
  const listed = board.rows.filter((r) => (r.scored_count ?? r.total_predictions ?? 0) >= MIN_RECORD);
  const lead = (f: Forecaster) => {
    const i = listed.findIndex((r) => r.id === f.id);
    const row = i >= 0 ? listed[i] : null;
    if (!row) return <span className="text-small font-normal text-muted">Not on the list</span>;
    // The place only: the weighted figure that sets it is not shown (2026-12-16).
    return (
      <>
        {n(i + 1)}
        <span className="block text-small font-normal text-muted">of {listed.length}</span>
      </>
    );
  };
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
        <table className="w-full table-fixed border-collapse text-left">
          <caption className="sr-only">
            {fa.name} and {fb.name}, the same numbers for each
          </caption>
          <thead>
            <tr className="border-b border-line">
              <th scope="col" className="w-1/3 py-2 text-small font-semibold text-muted sm:w-2/5">
                <span className="sr-only">Measure</span>
              </th>
              {[fa, fb].map((f) => (
                <th key={f.id} scope="col" className="py-2 pl-3 align-bottom text-small font-extrabold text-ink sm:text-body">
                  <Link href={`/forecaster/${f.id}`} className="inline-flex min-h-tap max-w-full items-end underline decoration-1 underline-offset-4 wrap-anywhere hover:decoration-2">
                    {f.name}
                  </Link>
                  <span className="block text-small font-normal text-muted wrap-anywhere">
                    <Source platform={f.platform} />
                    {f.firm ? `, ${f.firm}` : ""}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="num">
            <Row label="Place on the forecasters list" a={lead(fa)} b={lead(fb)} strong />
            <Row label="Checked calls" a={tally(L)} b={tally(R)} />
            <Row label={`Right (${WORDS.closeHalf})`} a={right(L)} b={right(R)} strong />
            <Row label="Stocks they said would rise, 3 months later (S&P 500 in the same weeks)" a={beat(L)} b={beat(R)} strong />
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
      >
        {h2h.length === 0 ? (
          <p className="py-3 text-body text-muted">They never made a checked call on the same stock on the same day.</p>
        ) : (
          <>
          <p aria-hidden="true" className="flex gap-3 border-b border-line pb-2 text-small font-semibold text-muted sm:px-2">
            <span className="w-24 shrink-0">Stock, day</span>
            <span className="min-w-0 flex-1 wrap-anywhere">{fa.name}</span>
            <span className="min-w-0 flex-1 wrap-anywhere">{fb.name}</span>
          </p>
          <ul className="divide-y divide-line border-b border-line">
            {h2h.map((h, i) => (
              <li key={`${h.ticker}-${i}`} className="flex items-baseline gap-3 py-2.5 sm:px-2">
                <span className="w-24 shrink-0">
                  <Link href={stockHref(h.ticker)} className="inline-flex min-h-tap items-center font-extrabold text-ink underline decoration-1 underline-offset-4 hover:decoration-2">
                    <span translate="no">{h.ticker}</span>
                  </Link>
                  {h.date && <span className="num block text-small text-muted">{day(h.date)}</span>}
                </span>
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
  if (!checked || s.f.accuracy_rate == null) return none("No checked calls yet");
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
  const p = plainReturns(t.stock_return_pct, t.sp500_return_pct);
  if (p)
    return (
      <>
        {pct(p.stock, true)}
        <span className="block text-small font-normal text-muted">S&amp;P 500 {pct(p.sp, true)}, on {n(t.recent_calls ?? 0)} up calls</span>
      </>
    );
  return (
    <>
      {pct(t.beat_market_pct, true)}
      <span className="block text-small font-normal text-muted">on {n(t.recent_calls ?? 0)} up calls</span>
    </>
  );
}

// A missing number says why in words, never a bare dash.
const none = (why: string) => <span className="text-body font-semibold text-muted">{why}</span>;
const fewDirection = (s: Side) =>
  s.track?.direction_calls != null ? "Too few calls in the last 2 years" : "Not shown yet";
const yard = (s: Side) => (s.track?.direction_calls && s.track.direction_calls >= 10 ? s.track : null);
function direction(s: Side) {
  const y = yard(s);
  return y?.direction_right_pct != null ? (
    <>
      {pct(y.direction_right_pct)}
      <span className="block text-small font-normal text-muted">on {n(y.direction_calls ?? 0)} calls</span>
    </>
  ) : (
    none(fewDirection(s))
  );
}
function alwaysUp(s: Side) {
  const y = yard(s);
  return y?.always_up_pct != null ? pct(y.always_up_pct) : none(fewDirection(s));
}
