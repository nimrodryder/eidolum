import type { Metadata } from "next";
import Link from "next/link";
import { CallList, CallRow } from "@/components/CallRow";
import { ExpertList, MIN_RECORD } from "@/components/ExpertRow";
import { MoreLink } from "@/components/Links";
import { HowChecked } from "@/components/HowChecked";
import { Move, Outcome, Said } from "@/components/Marks";
import { SearchBox } from "@/components/SearchBox";
import { Note, Section } from "@/components/Section";
import { getBoard, getGlobalStats, getHomepageData, getRecentlyScored, getRecordStatus, getSourceSummary, getTopPicks } from "@/lib/api";
import type { RecordStatus } from "@/lib/api";
import type { FeaturedCall } from "@/lib/api";
import { isCrypto } from "@/lib/crypto";
import { heldBack } from "@/lib/held";
import { company, day, n, roundDown } from "@/lib/format";
import { OLD_SITE, SITE, expertHref, jsonLd, stockHref } from "@/lib/site";
import { isOn } from "@/lib/switches";
import { WORDS, dirKey } from "@/lib/words";

export const revalidate = 300;

export const metadata: Metadata = {
  title: { absolute: "Eidolum: who’s actually right about stocks?" },
  alternates: { canonical: "/" },
};

export default async function Home() {
  const sealedBlock = isOn("homeSealedRecord");
  const [home, stats, picks, board, recent, seal, yt, x] = await Promise.all([
    getHomepageData(),
    getGlobalStats().catch(() => null),
    isOn("homeTopCalls") ? getTopPicks().catch(() => null) : null,
    // The same request and order as the first screen of /leaderboard, so both show the same people.
    getBoard({ min_predictions: MIN_RECORD }).catch(() => null),
    // The record itself, newest checks first, in place of one hand-picked example.
    getRecentlyScored().catch(() => null),
    sealedBlock ? getRecordStatus().catch(() => null) : null,
    sealedBlock ? getSourceSummary("youtube").catch(() => null) : null,
    sealedBlock ? getSourceSummary("twitter").catch(() => null) : null,
  ]);
  const total = stats?.total_predictions ?? home?.stats?.total_predictions ?? 0;
  const checked = stats?.total_scored ?? home?.stats?.verified_predictions ?? 0;
  // A "best" list only names people with 30+ checked calls (Nimrod, 2026-12-11).
  const boardRows = board?.rows?.length && board.rows[0]?.ranked_by === "alpha" ? board.rows : home?.top_analysts ?? [];
  const leaders = boardRows.filter((e) => (e.scored_count ?? e.total_predictions ?? 0) >= MIN_RECORD).slice(0, 5);
  const topCalls = picks?.picks?.slice(0, 5) ?? [];
  const divided = home?.most_divided ?? [];
  const example = home?.featured_prediction;
  // The opening specimen: the newest checked call that has the person's own words,
  // so the first screen shows the record itself, not a promise about it.
  const scored = (recent ?? []).filter((c) => c.outcome && c.outcome !== "pending" && !heldBack(c));
  // Stocks only: the page asks who is right about stocks, so a coin call never opens it.
  const stocks = scored.filter((c) => !isCrypto(c.ticker));
  const quoted = stocks
    .slice(0, 30)
    .filter((c) => (c.source_verbatim_quote?.trim().length ?? 0) >= 24 && (c.source_verbatim_quote?.length ?? 0) <= 160);
  // Prefer words that read as a whole sentence (start with a capital, end with . ! or ?),
  // so the first screen never opens on a cut-off fragment.
  const whole = (q?: string | null) => /^["“'‘]?[A-Z0-9$]/.test(q?.trim() ?? "") && /[.!?]["”'’]?$/.test(q?.trim() ?? "");
  // Some days only coin calls carry words (analyst notes have none): then the newest checked stock call opens, without a quote.
  const lead = quoted.find((c) => whole(c.source_verbatim_quote)) ?? quoted[0] ?? stocks[0] ?? null;
  const justChecked = (recent ?? []).filter((c) => c.id !== lead?.id && !isCrypto(c.ticker) && !heldBack(c)).slice(0, 5);

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={jsonLd({
          "@context": "https://schema.org",
          "@type": "WebSite",
          name: "Eidolum",
          url: SITE,
          description: "The public record of stock calls: who said what about a stock, and what happened next.",
          potentialAction: {
            "@type": "SearchAction",
            target: `${SITE}/search?q={search_term_string}`,
            "query-input": "required name=search_term_string",
          },
        })}
      />

      <section className="grid gap-x-16 gap-y-10 pt-8 sm:pt-14 lg:hero-grid lg:pt-20">
        <div className="max-w-text">
          <h1 className="text-display font-extrabold text-ink sm:text-display-wide">Who&rsquo;s actually right about stocks?</h1>
          <p className="mt-3 text-lead font-semibold text-ink">It&rsquo;s on the record.</p>
          <div className="mt-5">
            <SearchBox />
          </div>
          <p className="mt-4 text-body text-muted">
            {total ? <span className="num text-ink">{n(roundDown(total))}</span> : "Hundreds of thousands of"} public stock calls
            on the record. Each is checked against what the stock did once its time is up
            {checked ? (
              <>
                : <span className="num text-ink">{n(roundDown(checked))}</span> so far
              </>
            ) : null}
            . Most come from Wall Street analysts, the rest from YouTube and X.
          </p>
        </div>
        {lead && <LeadEntry c={lead} />}
      </section>

      {sealedBlock && seal?.available && (
        <SealedRecordBlock seal={seal} youtube={yt?.forecaster_count} xAccounts={x?.forecaster_count} />
      )}
      {justChecked.length > 0 ? (
        <Section id="entry" title="Just checked">
          <CallList>
            {justChecked.map((c) => (
              <CallRow key={c.id} c={c} who={{ name: c.forecaster_name, href: `/forecaster/${c.forecaster_id}` }} showStock />
            ))}
          </CallList>
          <HowChecked />
        </Section>
      ) : (
        example && (
          <Section id="entry" title="One entry on the record">
            <CallList>
              <CallRow c={example} who={{ name: example.forecaster_name, href: `/forecaster/${example.forecaster_id}` }} showStock />
            </CallList>
            <HowChecked />
          </Section>
        )
      )}

      {leaders.length > 0 && (
        <Section
          id="leaders"
          title="Up calls furthest ahead of the S&P 500"
          sub={`Each up call against the S&P 500 over the next 13 weeks, last 2 years. People with ${MIN_RECORD} or more checked calls.`}
        >
          <ExpertList rows={leaders} note="More calls weigh more, so +35% on a few calls can rank below +29% on many." />
          <MoreLink href="/leaderboard">See every forecaster</MoreLink>
        </Section>
      )}

      {topCalls.length > 0 && (
        <Section
          id="agree"
          title="Where forecasters near the top agree"
          sub={`Stocks where 2 or more of the ${picks?.best_expert_count ? n(picks.best_expert_count) : "top"} forecasters furthest ahead of the S&P 500 have an open call, and most point the same way.`}
        >
          <ul className="divide-y divide-line border-b border-line">
            {topCalls.map((p) => (
              <li key={p.ticker} className="flex items-start justify-between gap-4 py-3.5">
                <div className="min-w-0">
                  <Link href={stockHref(p.ticker)} className="inline-flex min-h-tap max-w-full flex-wrap items-center gap-x-2 text-body text-ink">
                    <span translate="no" className="font-extrabold underline-offset-4 hover:underline">{p.ticker}</span>
                    {p.company_name && <span className="min-w-0 text-muted wrap-anywhere">{company(p.company_name)}</span>}
                  </Link>
                  {p.experts && p.experts.length > 0 && (
                    <p className="text-small leading-relaxed text-ink">
                      {p.experts
                        .filter((e) => e.name)
                        .slice(0, 3)
                        .map((e, i) => (
                          <span key={e.id}>
                            {i > 0 && ", "}
                            <Link href={expertHref(e)} className="underline underline-offset-4 hover:decoration-2">
                              {e.name}
                            </Link>
                          </span>
                        ))}
                      {p.agree > 3 && <span className="text-muted"> and {p.agree - 3} more</span>}
                    </p>
                  )}
                </div>
                <div className="shrink-0 pt-2.5 text-right">
                  <Said direction={p.verdict} />
                  <p className="num text-small text-muted">
                    {p.agree === p.total ? `All ${p.total}` : `${p.agree} of ${p.total}`} with an open call
                  </p>
                </div>
              </li>
            ))}
          </ul>
          <Note>{WORDS.notAdviceShort} A good record does not make the next call right.</Note>
        </Section>
      )}

      {isOn("homeExpertsDisagree") && divided.length > 0 && (
        <Section id="split" title="Where forecasters are split">
          <ul className="divide-y divide-line border-b border-line">
            {divided.slice(0, 5).map((d) => (
              <li key={d.ticker}>
                <Link href={stockHref(d.ticker)} className="group flex min-h-tap items-center justify-between gap-4 py-3 hover:bg-wash sm:px-2">
                  <span className="min-w-0 truncate text-body">
                    <span translate="no" className="font-extrabold text-ink underline-offset-4 group-hover:underline">{d.ticker}</span>
                    {d.company_name && <span className="ml-2 text-muted">{company(d.company_name)}</span>}
                  </span>
                  <span className="num shrink-0 text-small text-ink">
                    {d.bullish} up, {d.bearish} down
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </Section>
      )}

      {isOn("homeWeeklyEmail") && (
        <p className="mt-10">
          <a href={`${OLD_SITE}/investor#weekly-email`} className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4">
            The weekly email
          </a>
        </p>
      )}
    </>
  );
}

/**
 * The first screen's picture: one real entry of the register, set large. Their
 * own words, who said it and when, what they called, and the verdict.
 */
function LeadEntry({ c }: { c: FeaturedCall }) {
  const down = dirKey(c.direction) === "down";
  const move = c.actual_return == null ? null : down ? -c.actual_return : c.actual_return;
  const price = (v: number) => (v >= 10 ? `$${Math.round(v).toLocaleString("en-US")}` : `$${v.toFixed(2)}`);
  return (
    <figure className="border-t-2 border-ink pt-3 lg:pt-4">
      {/* The verdict first, like the ruling at the head of a docket entry, so it is
          on the first phone screen; then their words; then who, what and when. */}
      <div className="flex items-end justify-between gap-4">
        <figcaption className="pb-1 text-small text-muted">On the record, {day(c.prediction_date)}</figcaption>
        <p className="text-figure lg:text-figure-wide">
          <span className="sr-only">Result: </span>
          <Outcome outcome={c.outcome} />
        </p>
      </div>
      {c.source_verbatim_quote?.trim() && (
        <blockquote className="mt-3 text-quote-wide font-semibold text-ink lg:mt-5 lg:text-display">
          <p>&ldquo;{c.source_verbatim_quote.replace(/\s+/g, " ").trim()}&rdquo;</p>
        </blockquote>
      )}
      <p className="mt-4 text-lead text-ink">
        <Link href={`/forecaster/${c.forecaster_id}`} className="font-extrabold underline-offset-4 hover:underline">
          {c.forecaster_name}
        </Link>{" "}
        on{" "}
        <Link href={stockHref(c.ticker)} className="font-semibold underline-offset-4 hover:underline">
          <span translate="no">{c.ticker}</span>
        </Link>
      </p>
      <p className="num mt-1 text-small text-muted">
        Said <Said direction={c.direction} />
        {c.entry_price ? <> from <span className="text-ink">{price(c.entry_price)}</span></> : null}
        {c.target_price ? <>, target <span className="text-ink">{price(c.target_price)}</span></> : null}.
        {move != null && (
          <>
            {" "}Moved <Move value={move} />
          </>
        )}
        {c.evaluation_date ? <> by {day(c.evaluation_date)}.</> : "."}
      </p>
    </figure>
  );
}

/**
 * Why this record can be checked (Nimrod, 2026-12-19: "our advantage must be shown").
 * Every figure is read live from the API; the wording passed the brand-voice check:
 * the seal's limits are stated, and unexplained changes are counted, not hidden.
 */
function SealedRecordBlock({ seal, youtube, xAccounts }: { seal: RecordStatus; youtube?: number; xAccounts?: number }) {
  const changed = (seal.changed ?? 0) + (seal.deleted ?? 0);
  const explained = Math.min(seal.explained ?? 0, changed);
  const open = changed - explained;
  const since = seal.first_locked_at ? day(seal.first_locked_at) : "Dec 9, 2026";
  const Item = ({ title, children }: { title: string; children: React.ReactNode }) => (
    <div className="border-b border-line py-4">
      <dt className="text-lead font-extrabold text-ink">{title}</dt>
      <dd className="mt-1 max-w-text text-body text-muted">{children}</dd>
    </div>
  );
  return (
    <Section id="check-the-record" title="Don’t take our word. Check the record.">
      <dl className="lg:grid lg:grid-cols-2 lg:gap-x-16">
        <Item title={`Sealed since ${since}.`}>
          New calls are sealed in groups with a public timestamp, sometimes days after they come in, so a change after
          sealing would show. Calls made before then were sealed that day, so the seal does not show when they were made.
        </Item>
        <Item title="Corrections are public.">
          A corrected call says so.{" "}
          {changed === 0 ? (
            "No sealed call has changed."
          ) : (
            <span className="num">
              {n(explained)} of {n(changed)} changes to sealed calls are explained so far
              {open > 0 ? `; we are listing the other ${n(open)}.` : "."}
            </span>
          )}
        </Item>
        <Item title="One rule for the bank and the YouTuber.">
          {youtube && xAccounts ? (
            <span className="num">
              Analysts, {n(youtube)} YouTubers and {n(xAccounts)} X accounts, checked the same way.
            </span>
          ) : (
            "Analysts, YouTubers and X accounts, checked the same way."
          )}{" "}
          A title or a subscriber count gets no head start.
        </Item>
        <Item title="Free. No account.">Names and records are free to read, and the method is open.</Item>
      </dl>
      <Note>Counts read from the live record, {day(new Date().toISOString())}.</Note>
      <MoreLink href="/record">See the sealed record and its corrections</MoreLink>
    </Section>
  );
}
