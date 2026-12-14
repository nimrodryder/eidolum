import type { Metadata } from "next";
import Link from "next/link";
import { getHomeExperts, getStats, getTopPicks } from "@/lib/data";
import { ExpertLink, ExpertRow, SectionTitle } from "@/components/ui";
import { SITE, jsonLd } from "@/lib/site";

export const metadata: Metadata = {
  alternates: { canonical: "/" },
};

export default async function Home() {
  const [stats, experts, picks] = await Promise.all([getStats(), getHomeExperts(), getTopPicks()]);
  const n = (v: number) => v.toLocaleString("en-US");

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
        })}
      />
      <section className="pt-10">
        <h1 className="text-[32px] font-bold leading-[1.15] tracking-tight">Who&rsquo;s actually right about stocks?</h1>
        <p className="mt-3 text-[17px] leading-7 text-muted">
          We save public stock calls from <span className="num text-ink">{n(stats.experts)}</span> Wall Street analysts,
          YouTubers and X accounts, then check each one against what the stock really did.{" "}
          <span className="num text-ink">{n(stats.checked)}</span> calls checked so far.
        </p>
        <form action="/go" className="mt-5 flex gap-2" role="search">
          <label htmlFor="q" className="sr-only">
            Stock symbol
          </label>
          <input
            id="q"
            name="q"
            required
            autoCapitalize="characters"
            autoComplete="off"
            placeholder="Stock symbol, like MU"
            className="h-12 min-w-0 flex-1 rounded-lg border border-line bg-white px-4 text-[17px] placeholder:text-muted"
          />
          <button className="h-12 shrink-0 rounded-lg bg-ink px-5 text-[16px] font-semibold text-white">
            Who was right?
          </button>
        </form>
      </section>

      <SectionTitle sub="Ranked by how far their &ldquo;up&rdquo; calls beat the S&amp;P 500 in the 13 weeks after, over the last 2 years.">
        Top experts right now
      </SectionTitle>
      <ol className="mt-2 divide-y divide-line">
        {experts.map((e, i) => (
          <ExpertRow key={e.id} e={{ ...e, rank: i + 1 }} />
        ))}
      </ol>
      <p className="mt-3">
        <Link href="/leaderboard" className="inline-block py-2 font-medium text-link underline-offset-2 hover:underline">
          See all experts
        </Link>
      </p>

      <SectionTitle sub="Stocks where two or more of the top-ranked experts have an open call pointing the same way. This is what they say, not a tip.">
        What the top experts are calling now
      </SectionTitle>
      <ul className="mt-2 divide-y divide-line">
        {picks.map((p) => (
          <li key={p.ticker} className="py-3.5">
            <div className="flex items-baseline justify-between gap-3">
              <Link href={`/asset/${p.ticker}`} className="text-[17px] font-semibold text-link underline-offset-2 hover:underline">
                {p.company} <span className="font-normal text-muted">{p.ticker}</span>
              </Link>
              <span className="num shrink-0 font-medium text-up">
                ▲ {p.agree} of {p.total} say up
              </span>
            </div>
            <p className="mt-1 text-sm text-muted">
              {p.experts.map((x, i) => (
                <span key={x.id}>
                  {i > 0 && ", "}
                  <ExpertLink id={x.id} name={x.name} />
                </span>
              ))}
            </p>
          </li>
        ))}
      </ul>

      <SectionTitle>How it works</SectionTitle>
      <ol className="mt-3 space-y-3 text-[16px] leading-7">
        <li>
          <span className="font-semibold">1. Someone says it in public.</span> An analyst note, a YouTube video or a post
          on X: &ldquo;this stock is going up&rdquo;.
        </li>
        <li>
          <span className="font-semibold">2. We save it.</span> Who said it, the date, the price that day, and a link to
          where they said it.
        </li>
        <li>
          <span className="font-semibold">3. Time passes, and we check.</span> Did the stock do what they said? Did it
          beat simply holding the S&amp;P 500? Right or wrong, it stays on their record.
        </li>
      </ol>
    </>
  );
}
