import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { HowChecked } from "@/components/HowChecked";
import { Note } from "@/components/Section";
import { PendingNote } from "@/components/PendingNote";
import { TickerLogo } from "@/components/TickerLogo";
import { type ConsensusRow, getConsensusList } from "@/lib/api";
import { company, n } from "@/lib/format";
import { INDUSTRIES } from "@/lib/industries";
import { OLD_SITE, SITE, jsonLd, stockHref } from "@/lib/site";
import { isOn } from "@/lib/switches";

// Stocks: every stock with 5 or more calls on the record (the 200 most called),
// and how its calls split between up, down and hold. The old site's "Consensus"
// page, at the same address and with the same ?sector= and ?sort= options, so
// old links keep working. Counts and the order come from the API.

export const metadata: Metadata = {
  title: "Stocks: what analysts, YouTubers and X accounts say about each",
  description:
    "The 200 most-called stocks on the Eidolum record, with how many calls said up, down or hold. Open a stock to see who was right about it before.",
  alternates: { canonical: "/consensus" },
};

const SORTS: [string, string][] = [
  ["", "Most calls"],
  ["bullish", "Most say up"],
  ["bearish", "Fewest say up"],
  ["divided", "Most split"],
];
const SORT_NOTE: Record<string, string> = {
  "": "Most calls first.",
  bullish: "Highest share of calls saying up first.",
  bearish: "Lowest share of calls saying up first (holds count as not up).",
  divided: "Closest to half of the calls saying up first.",
};

type SP = Record<string, string | string[] | undefined>;
const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v) ?? "";

export default async function Stocks({ searchParams }: PageProps<"/consensus">) {
  if (!isOn("stocksList")) redirect(`${OLD_SITE}/consensus`);
  const sp = (await searchParams) as SP;
  const sector = INDUSTRIES.includes(one(sp.sector)) ? one(sp.sector) : "";
  const sort = SORTS.some(([k]) => k === one(sp.sort)) ? one(sp.sort) : "";
  const rows = (await getConsensusList({ sector, sort })) ?? [];

  const keep = (change: { sector?: string; sort?: string }) => {
    const p = new URLSearchParams();
    const s = change.sector ?? sector;
    const o = change.sort ?? sort;
    if (s) p.set("sector", s);
    if (o) p.set("sort", o);
    const q = p.toString();
    return q ? `/consensus?${q}` : "/consensus";
  };

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={jsonLd({
          "@context": "https://schema.org",
          "@type": "ItemList",
          name: "Stocks on the Eidolum record",
          url: `${SITE}/consensus`,
          itemListElement: rows.slice(0, 20).map((r, i) => ({
            "@type": "ListItem",
            position: i + 1,
            url: `${SITE}${stockHref(r.ticker)}`,
            name: r.company_name || r.ticker,
          })),
        })}
      />
      <section className="max-w-list pt-8 sm:pt-12">
        <h1 className="text-display font-extrabold text-ink sm:text-display-wide">Stocks</h1>
        <p className="mt-3 max-w-text text-lead text-ink">
          What analysts, YouTubers and X accounts said about each stock. Open one to see who was right about it before.
        </p>

        <form key={`${sector}-${sort}`} action="/consensus" className="mt-6">
          {sort && <input type="hidden" name="sort" value={sort} />}
          <nav aria-label="Sort by" className="flex flex-wrap items-center gap-x-1">
            <span className="mr-1 text-small text-muted">Sort by</span>
            {SORTS.map(([k, l]) => (
              <Link
                key={k || "count"}
                href={keep({ sort: k })}
                aria-current={sort === k ? "page" : undefined}
                className={`inline-flex min-h-tap items-center px-2 text-small font-semibold underline-offset-4 ${
                  sort === k ? "text-ink underline decoration-2" : "text-muted hover:text-ink hover:underline"
                }`}
              >
                {l}
              </Link>
            ))}
          </nav>
          <div className="mt-2 flex flex-wrap items-end gap-3">
            <label className="block min-w-0 flex-1 sm:max-w-xs">
              <span className="text-small font-semibold text-ink">Industry</span>
              <select name="sector" defaultValue={sector} className="mt-1 block h-tap w-full rounded-control border-2 border-ink bg-page px-2 text-body text-ink">
                <option value="">All industries</option>
                {INDUSTRIES.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </label>
            <button type="submit" className="min-h-tap rounded-control bg-ink px-5 text-body font-semibold text-page">
              Show
            </button>
          </div>
          <PendingNote />
          {sector && (
            <p className="mt-2 text-small text-ink">
              Showing: {sector}.{" "}
              <Link href={keep({ sector: "" })} className="inline-flex min-h-tap items-center font-semibold underline underline-offset-4 hover:decoration-2">
                All industries
              </Link>
            </p>
          )}
        </form>
      </section>

      <section className="mt-6" aria-label="Stocks">
        {rows.length === 0 ? (
          <p className="max-w-text text-body text-muted">
            No stocks to show{sector ? ` in ${sector}` : ""} right now. A stock shows here once it has 5 or more calls.
          </p>
        ) : (
          <StockList rows={rows} note={`${n(rows.length)} stocks. ${SORT_NOTE[sort]}`} />
        )}
        <Note>
          Looking for one stock?{" "}
          <Link href="/search" className="font-semibold text-ink underline underline-offset-4 hover:decoration-2">
            Search
          </Link>{" "}
          finds every stock on the record, not only these.
        </Note>
        <div className="mt-6">
          <HowChecked />
        </div>
      </section>
    </>
  );
}

function StockList({ rows, note }: { rows: ConsensusRow[]; note: string }) {
  return (
    <div className="sm:-mx-2">
      <p className="pb-2 text-small text-muted sm:px-2">{note}</p>
      <p className="flex justify-between gap-3 border-b-2 border-ink pb-2 text-small text-muted sm:px-2">
        <span>Stock</span>
        <span className="text-right">Calls that said up</span>
      </p>
      <ol aria-label="Stocks, number shown: share of calls that said up" className="divide-y divide-line border-b border-line">
        {rows.map((r) => (
          <StockRow key={r.ticker} r={r} />
        ))}
      </ol>
    </div>
  );
}

function StockRow({ r }: { r: ConsensusRow }) {
  return (
    <li>
      <Link href={stockHref(r.ticker)} className="group flex min-h-tap items-center gap-3 py-4 hover:bg-wash sm:px-2">
        <TickerLogo ticker={r.ticker} />
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline gap-2">
            <span translate="no" className="text-lead font-extrabold text-ink underline-offset-4 group-hover:underline">
              {r.ticker}
            </span>
            {r.company_name && <span className="truncate text-body text-muted">{company(r.company_name)}</span>}
          </span>
          <span className="num block text-small text-muted">
            {n(r.bullish_count)} up, {n(r.bearish_count)} down, {n(r.neutral_count)} hold, of {n(r.total_predictions)} calls
            {r.sector ? `. ${r.sector}` : ""}
          </span>
        </span>
        <span className="num shrink-0 text-number font-extrabold text-ink">{Math.round(r.bullish_percentage)}%</span>
      </Link>
    </li>
  );
}
