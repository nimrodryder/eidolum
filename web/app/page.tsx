import type { Metadata } from "next";
import Link from "next/link";
import { CallList, CallRow } from "@/components/CallRow";
import { ExpertList, MIN_RECORD } from "@/components/ExpertRow";
import { ButtonLink, MoreLink } from "@/components/Links";
import { Said } from "@/components/Marks";
import { SearchBox } from "@/components/SearchBox";
import { Note, Section } from "@/components/Section";
import { getBoard, getGlobalStats, getHomepageData, getTopPicks } from "@/lib/api";
import { n, roundDown } from "@/lib/format";
import { OLD_SITE, SITE, expertHref, jsonLd, stockHref } from "@/lib/site";
import { isOn } from "@/lib/switches";
import { WORDS } from "@/lib/words";

export const revalidate = 300;

export const metadata: Metadata = {
  title: { absolute: "Eidolum: who’s actually right about stocks?" },
  alternates: { canonical: "/" },
};

export default async function Home() {
  const [home, stats, picks, board] = await Promise.all([
    getHomepageData(),
    getGlobalStats().catch(() => null),
    isOn("homeTopCalls") ? getTopPicks().catch(() => null) : null,
    // The same request and order as the first screen of /leaderboard, so both show the same people.
    getBoard({ min_predictions: MIN_RECORD }).catch(() => null),
  ]);
  const total = stats?.total_predictions ?? home?.stats?.total_predictions ?? 0;
  const checked = stats?.total_scored ?? home?.stats?.verified_predictions ?? 0;
  // A "best" list only names people with 30+ checked calls (Nimrod, 2026-12-11).
  const boardRows = board?.rows?.length && board.rows[0]?.ranked_by === "alpha" ? board.rows : home?.top_analysts ?? [];
  const leaders = boardRows.filter((e) => (e.scored_count ?? e.total_predictions ?? 0) >= MIN_RECORD).slice(0, 5);
  const topCalls = picks?.picks?.slice(0, 5) ?? [];
  const divided = home?.most_divided ?? [];
  const example = home?.featured_prediction;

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

      <section className="max-w-text pt-8 sm:pt-16">
        <h1 className="text-display font-extrabold text-ink sm:text-display-wide">Who&rsquo;s actually right about stocks?</h1>
        <p className="mt-3 text-lead font-semibold text-ink">It&rsquo;s on the record.</p>
        <div className="mt-5">
          <SearchBox />
        </div>
        <p className="mt-4 text-body text-muted">
          We keep{" "}
          {total ? <span className="num text-ink">{n(roundDown(total))}</span> : "hundreds of thousands of"} public stock
          calls from Wall Street analysts, YouTubers and X accounts, and check each one against what the stock did once its time is up
          {checked ? (
            <>
              : <span className="num text-ink">{n(roundDown(checked))}</span> checked so far
            </>
          ) : null}
          . Most are Wall Street analyst calls; YouTube and X calls are fewer. One rule for everyone.
        </p>
      </section>

      {example && (
        <Section id="entry" title="One entry on the record" sub="Who said it, what they said, the date, and what the stock did next.">
          <CallList>
            <CallRow c={example} who={{ name: example.forecaster_name, href: `/forecaster/${example.forecaster_id}` }} showStock />
          </CallList>
          <p className="mt-4 flex flex-wrap gap-3">
            <ButtonLink href={`${OLD_SITE}/how-it-works`} external quiet>
              How calls are checked (older site)
            </ButtonLink>
          </p>
        </Section>
      )}

      {leaders.length > 0 && (
        <Section
          id="leaders"
          title="Up calls furthest ahead of the S&P 500"
          sub={`How far each forecaster's up calls beat the S&P 500, 13 weeks after each call, over the last 2 years. The order also weighs how many calls each number rests on. Only people with ${MIN_RECORD} or more checked calls.`}
        >
          <ExpertList rows={leaders} />
          <MoreLink href="/leaderboard">See every forecaster</MoreLink>
        </Section>
      )}

      {topCalls.length > 0 && (
        <Section
          id="agree"
          title="Where forecasters near the top agree"
          sub={`"Near the top" means the ${picks?.best_expert_count ? n(picks.best_expert_count) : "highest-ranked"} forecasters furthest ahead of the S&P 500. These are stocks where 2 or more of them have an open call from the last ${Math.round((picks?.open_call_days ?? 180) / 30)} months, and most point the same way.`}
        >
          <ul className="divide-y divide-line border-b border-line">
            {topCalls.map((p) => (
              <li key={p.ticker} className="flex items-start justify-between gap-4 py-3.5">
                <div className="min-w-0">
                  <Link href={stockHref(p.ticker)} className="inline-flex min-h-tap max-w-full items-center gap-2 text-body text-ink underline-offset-4 hover:underline">
                    <span translate="no" className="font-extrabold">{p.ticker}</span>
                    {p.company_name && <span className="truncate text-muted">{p.company_name}</span>}
                  </Link>
                  {p.experts && p.experts.length > 0 && (
                    <p className="text-small text-muted">
                      {p.experts.filter((e) => e.name).slice(0, 3).map((e, i) => (
                        <span key={e.id}>
                          {i > 0 && ", "}
                          <Link href={expertHref(e)} className="inline-flex min-h-tap items-center text-ink underline underline-offset-4 hover:decoration-2">
                            {e.name}
                          </Link>
                        </span>
                      ))}
                      {p.agree > 3 && ` and ${p.agree - 3} more`}
                    </p>
                  )}
                </div>
                <div className="shrink-0 pt-2.5 text-right">
                  <Said direction={p.verdict} />
                  <p className="num text-small text-muted">
                    {p.agree} of {p.total} with a call
                  </p>
                </div>
              </li>
            ))}
          </ul>
          <Note>{WORDS.notAdviceShort} A good record does not make the next call right.</Note>
        </Section>
      )}

      {isOn("homeExpertsDisagree") && divided.length > 0 && (
        <Section id="split" title="Where forecasters are split" sub="Stocks where the latest calls of the past year are divided between up and down.">
          <ul className="divide-y divide-line border-b border-line">
            {divided.slice(0, 5).map((d) => (
              <li key={d.ticker}>
                <Link href={stockHref(d.ticker)} className="group flex min-h-tap items-center justify-between gap-4 py-3 hover:bg-wash sm:px-2">
                  <span className="min-w-0 truncate text-body">
                    <span translate="no" className="font-extrabold text-ink underline-offset-4 group-hover:underline">{d.ticker}</span>
                    {d.company_name && <span className="ml-2 text-muted">{d.company_name}</span>}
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
