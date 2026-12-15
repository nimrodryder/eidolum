import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { SearchBox } from "@/components/SearchBox";
import { Section } from "@/components/Section";
import { cleanTicker, searchExperts, searchStocks } from "@/lib/api";
import { stockHref } from "@/lib/site";
import { sourceLabel } from "@/lib/words";

export const metadata: Metadata = {
  title: "Search stocks and forecasters",
  alternates: { canonical: "/search" },
  robots: { index: false, follow: true },
};

// Works without JavaScript: the search box is a plain form that lands here.
export default async function Search({ searchParams }: PageProps<"/search">) {
  const raw = (await searchParams).q;
  const q = (Array.isArray(raw) ? raw[0] : raw)?.trim().slice(0, 60) ?? "";
  let failed = false;
  const fail = () => {
    failed = true;
    return [];
  };
  const [stocks, experts] = q ? await Promise.all([searchStocks(q).catch(fail), searchExperts(q).catch(fail)]) : [[], []];
  // An exact stock symbol goes straight to its page.
  const exact = stocks.find((s) => s.ticker === cleanTicker(q));
  if (exact && experts.length === 0) redirect(stockHref(exact.ticker));

  return (
    <section className="max-w-list pt-8 sm:pt-12">
      <h1 className="text-display font-extrabold text-ink">{q ? <>Results for &ldquo;{q}&rdquo;</> : "Search the record"}</h1>
      <div className="mt-5">
        <SearchBox defaultValue={q} autoFocus={!q} />
      </div>
      {!q && (
        <div className="mt-8 max-w-text">
          <p className="text-body font-semibold text-ink">Or start with a stock</p>
          <p className="mt-1 flex flex-wrap gap-x-5 text-body">
            {["NVDA", "AAPL", "TSLA", "MU", "MSFT"].map((t) => (
              <Link key={t} href={stockHref(t)} className="inline-flex min-h-tap min-w-tap items-center font-extrabold text-ink underline underline-offset-4 hover:decoration-2">
                <span translate="no">{t}</span>
              </Link>
            ))}
          </p>
          <p className="mt-5 text-body font-semibold text-ink">Or look at people</p>
          <p className="mt-1 flex flex-wrap gap-x-5 text-body">
            <Link href="/leaderboard" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">All forecasters</Link>
            <Link href="/leaderboard?tab=week" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">Checked this week</Link>
            <Link href="/saved" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">Your list</Link>
            <Link href="/compare" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">Compare two</Link>
          </p>
          <p className="mt-5 text-small text-muted">
            Your recent searches show up when you tap the box.<span className="hidden sm:pointer-fine:inline"> Press / on any page to come here.</span>
          </p>
        </div>
      )}
      {q && failed && stocks.length === 0 && experts.length === 0 && (
        <p className="mt-6 text-body text-ink">Search could not reach the record just now. Try again in a minute.</p>
      )}
      {q && !failed && stocks.length === 0 && experts.length === 0 && (
        <p className="mt-6 text-body text-muted">
          Nothing on the record matches &ldquo;{q}&rdquo;. Check the spelling, or try a stock symbol like NVDA or part of a name.
        </p>
      )}
      {q && stocks.length === 0 && experts.length === 0 && (
        <p className="mt-3 flex flex-wrap gap-x-5 text-body">
          <Link href="/asset/NVDA" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4">NVDA</Link>
          <Link href="/asset/AAPL" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4">AAPL</Link>
          <Link href="/asset/TSLA" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4">TSLA</Link>
          <Link href="/leaderboard" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4">All forecasters</Link>
        </p>
      )}
      {stocks.length > 0 && (
        <Section title="Stocks">
          <ul className="divide-y divide-line border-b border-line">
            {stocks.map((s) => (
              <li key={s.ticker}>
                <Link href={stockHref(s.ticker)} className="flex min-h-tap items-center gap-3 py-2 hover:bg-wash sm:px-2">
                  <span translate="no" className="text-body font-extrabold text-ink underline underline-offset-4">{s.ticker}</span>
                  <span className="truncate text-body text-muted">{s.name}</span>
                </Link>
              </li>
            ))}
          </ul>
        </Section>
      )}
      {experts.length > 0 && (
        <Section title="Forecasters">
          <ul className="divide-y divide-line border-b border-line">
            {experts.map((e) => (
              <li key={e.id}>
                <Link href={`/forecaster/${e.id}`} className="flex min-h-tap items-center justify-between gap-3 py-2 hover:bg-wash sm:px-2">
                  <span className="truncate text-body font-extrabold text-ink underline underline-offset-4">{e.name}</span>
                  <span className="shrink-0 text-right text-small text-muted">
                    {sourceLabel(e.platform)}
                    {e.scored_predictions ? (
                      <span className="num block">
                        {e.scored_predictions} checked calls
                      </span>
                    ) : null}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </section>
  );
}
