import type { Metadata } from "next";
import Link from "next/link";
import { ExpertList } from "@/components/ExpertRow";
import { ButtonLink, MoreLink } from "@/components/Links";
import { Outcome, Said } from "@/components/Marks";
import { SearchBox } from "@/components/SearchBox";
import { Note, Section } from "@/components/Section";
import { getGlobalStats, getHomepageData, getTopPicks } from "@/lib/api";
import { day, n, roundDown } from "@/lib/format";
import { OLD_SITE, SITE, expertHref, jsonLd, stockHref } from "@/lib/site";
import { isOn } from "@/lib/switches";

export const revalidate = 300;

export const metadata: Metadata = {
  title: { absolute: "Eidolum: who is actually right about stocks?" },
  alternates: { canonical: "/" },
};

export default async function Home() {
  const [home, stats, picks] = await Promise.all([
    getHomepageData(),
    getGlobalStats().catch(() => null),
    isOn("homeTopCalls") ? getTopPicks().catch(() => null) : null,
  ]);
  const total = stats?.total_predictions ?? home?.stats?.total_predictions ?? 0;
  const checked = stats?.total_scored ?? home?.stats?.verified_predictions ?? 0;
  const experts = home?.top_analysts?.slice(0, 5) ?? [];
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
          description: "Public stock calls checked against what the stock really did.",
          potentialAction: {
            "@type": "SearchAction",
            target: `${SITE}/search?q={search_term_string}`,
            "query-input": "required name=search_term_string",
          },
        })}
      />

      <section className="max-w-text pt-10 sm:pt-16">
        <h1 className="text-display font-bold tracking-tight text-ink">
          Who&rsquo;s{" "}
          <mark className="rounded-sm bg-highlight px-1 text-ink [box-decoration-break:clone]">actually right</mark> about stocks?
        </h1>
        <p className="mt-4 text-lead text-muted">
          We save {total ? <span className="num text-ink">{n(roundDown(total))}</span> : "hundreds of thousands of"} public
          stock calls from Wall Street analysts, YouTubers and X accounts, and check each one against what the stock
          really did{checked ? <>: <span className="num text-ink">{n(roundDown(checked))}</span> checked so far</> : null}.
        </p>
        <div className="mt-6">
          <SearchBox placeholder="A stock, like NVDA" button="Who was right?" />
        </div>
        {isOn("homeWeeklyEmail") && (
          <p className="mt-4">
            <a
              href={`${OLD_SITE}/investor#weekly-email`}
              className="inline-flex min-h-tap items-center font-semibold text-ink underline decoration-brand decoration-2 underline-offset-4"
            >
              Get the top analysts&rsquo; picks by email every week
            </a>
          </p>
        )}
      </section>

      {experts.length > 0 && (
        <Section
          id="top-experts"
          title="Top experts right now"
          sub="Ranked by how much their calls beat the S&P 500 in the 13 weeks after, over the last 2 years. Only people right on more than half of their checked calls."
        >
          <ExpertList rows={experts} />
          <MoreLink href="/leaderboard">See all experts</MoreLink>
        </Section>
      )}

      {topCalls.length > 0 && (
        <Section
          id="top-calls"
          title="What the top experts are calling now"
          sub={`Stocks where 2 or more of the experts at the top of our list made the same call in the last ${Math.round((picks?.open_call_days ?? 180) / 30)} months.`}
        >
          <ul className="divide-y divide-line border-y border-line">
            {topCalls.map((p) => (
              <li key={p.ticker} className="flex items-start justify-between gap-4 py-3.5">
                <div className="min-w-0">
                  <Link href={stockHref(p.ticker)} className="inline-flex min-h-tap items-center gap-2 text-lead font-semibold text-ink hover:underline hover:decoration-brand hover:underline-offset-4">
                    {p.ticker}
                    {p.company_name && <span className="truncate text-body font-normal text-muted">{p.company_name}</span>}
                  </Link>
                  {p.experts && p.experts.length > 0 && (
                    <p className="text-small text-muted">
                      {p.experts.filter((e) => e.name).slice(0, 3).map((e, i) => (
                        <span key={e.id}>
                          {i > 0 && ", "}
                          <Link href={expertHref(e)} className="inline-flex min-h-tap items-center text-ink underline decoration-line underline-offset-4 hover:decoration-brand">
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
                    {p.agree} of {p.total} top experts
                  </p>
                </div>
              </li>
            ))}
          </ul>
          <Note>This is what they are saying, not advice. A good track record does not make the next call right.</Note>
        </Section>
      )}

      {isOn("homeExpertsDisagree") && divided.length > 0 && (
        <Section id="disagree" title="Experts disagree" sub="Stocks where experts&rsquo; latest calls in the past year are split between up and down.">
          <ul className="divide-y divide-line border-y border-line">
            {divided.slice(0, 5).map((d) => (
              <li key={d.ticker}>
                <Link href={stockHref(d.ticker)} className="flex min-h-tap items-center justify-between gap-4 py-3 hover:bg-wash sm:px-2">
                  <span className="min-w-0 truncate">
                    <span className="text-lead font-semibold text-ink">{d.ticker}</span>
                    {d.company_name && <span className="ml-2 text-body text-muted">{d.company_name}</span>}
                  </span>
                  <span className="num shrink-0 text-small">
                    <span className="text-up">{d.bullish} up</span> <span className="text-muted">/</span>{" "}
                    <span className="text-down">{d.bearish} down</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section id="how" title="How a call gets checked">
        {example ? (
          <div className="max-w-text rounded-card border border-line p-5">
            <p className="text-body text-ink">
              On {day(example.prediction_date)},{" "}
              <Link href={`/forecaster/${example.forecaster_id}`} className="font-semibold underline decoration-line underline-offset-4 hover:decoration-brand">
                {example.forecaster_name}
              </Link>{" "}
              said{" "}
              <Link href={stockHref(example.ticker)} className="font-semibold underline decoration-line underline-offset-4 hover:decoration-brand">
                {example.company_name ?? example.ticker}
              </Link>{" "}
              would go <Said direction={example.direction} />
              {example.entry_price ? <>. The price that day was ${example.entry_price.toFixed(2)}</> : null}.
            </p>
            {example.evaluation_date && example.actual_return != null && (
              <p className="mt-2 text-body text-ink">
                On {day(example.evaluation_date)} we checked: the stock had moved{" "}
                <span className={`num font-semibold ${example.actual_return >= 0 ? "text-up" : "text-down"}`}>
                  {example.actual_return >= 0 ? "+" : ""}
                  {Math.round(example.actual_return)}%
                </span>
                . <Outcome outcome={example.outcome} />
              </p>
            )}
            <p className="mt-3 text-small text-muted">
              Every call is saved with who said it, the date, the price that day and a link to where they said it. Right or
              wrong, it stays on their record.
            </p>
          </div>
        ) : (
          <p className="max-w-text text-body text-ink">
            Every call is saved with who said it, the date, the price that day and a link to where they said it. When its
            time is up we check what the stock did and whether it beat the S&amp;P 500. Right or wrong, it stays on their
            record.
          </p>
        )}
        <p className="mt-3">
          <ButtonLink href={`${OLD_SITE}/how-it-works`} external>
            How we check every call
          </ButtonLink>
        </p>
      </Section>
    </>
  );
}
