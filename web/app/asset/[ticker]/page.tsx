import type { Metadata } from "next";
import Link from "next/link";
import { notFound, permanentRedirect } from "next/navigation";
import { CallList, CallRow } from "@/components/CallRow";
import { Said } from "@/components/Marks";
import { PriceChart } from "@/components/PriceChart";
import { PriceRanges } from "@/components/PriceRanges";
import { TickerLogo } from "@/components/TickerLogo";
import { Note, Section } from "@/components/Section";
import {
  type AssetConsensus,
  type StockExpert,
  cleanTicker,
  getAssetConsensus,
  getPriceChart,
  getRecordLabels,
  getTopExpertsOnStock,
} from "@/lib/api";
import type { SealTag } from "@/lib/api";
import { day, n, pct, year } from "@/lib/format";
import { OLD_SITE, SITE, expertHref, jsonLd } from "@/lib/site";
import { OlderTag } from "@/components/Links";
import { INDUSTRIES, industryHref } from "@/lib/industries";
import { isOn } from "@/lib/switches";
import { heldBack } from "@/lib/held";
import { WORDS, dirKey } from "@/lib/words";
import { HowChecked } from "@/components/HowChecked";

// Built the first time someone opens it, then cached and refreshed every 15 minutes.
// An unknown symbol gets a real 404 (the API says which symbols exist).
export const revalidate = 900;
export async function generateStaticParams() {
  return [];
}

const CAUTION_BELOW = 10;
const FIRST_ROWS = 3;
// Folding away a single row costs a tap and can hide the one person who disagrees.
const fold = (count: number) => (count > FIRST_ROWS + 1 ? FIRST_ROWS : count);
const NOTE = "This is their record, not a recommendation. A good record on one stock does not make the next call right.";

async function load(raw: string) {
  const t = cleanTicker(decodeURIComponent(raw));
  if (!t) notFound();
  if (t !== raw) permanentRedirect(`/asset/${t}`);
  const c = await getAssetConsensus(t);
  if (!c) notFound();
  return c;
}

const nameOf = (c: AssetConsensus) => c.company_name || c.ticker;
/** The company description's first sentence: what the company does, in one line. */
const firstSentence = (text: string) => {
  const m = text.match(/^.{40,280}?[.!?](?=\s|$)/);
  return m ? m[0] : text.length > 280 ? `${text.slice(0, 277).replace(/\s+\S*$/, "")}…` : text;
};

export async function generateMetadata({ params }: PageProps<"/asset/[ticker]">): Promise<Metadata> {
  const c = await load((await params).ticker);
  const title = `Who was right about ${nameOf(c)} (${c.ticker}) stock?`;
  const description = `${n(c.total_all_predictions ?? c.total_predictions ?? 0)} public calls on ${c.ticker} from Wall Street analysts, YouTubers and X accounts, checked against what the stock did once their time is up. Who was right before, and what they say now.`;
  return { title, description, alternates: { canonical: `/asset/${c.ticker}` }, openGraph: { title, description } };
}

export default async function StockPage({ params }: PageProps<"/asset/[ticker]">) {
  const c = await load((await params).ticker);
  const t = c.ticker;
  // A call held out of every score (being re-checked...) is not "checked": leave it out here.
  const recent = (c.recent_predictions ?? []).filter((p) => !heldBack(p)).slice(0, 15);
  const waiting = (c.pending_predictions ?? []).slice(0, 15);
  const [now, chart, labels] = await Promise.all([
    getTopExpertsOnStock(t).catch(() => null),
    isOn("stockChart") ? getPriceChart(t, isOn("chartRanges") ? "all" : "1y").catch(() => null) : null,
    getRecordLabels([...recent, ...waiting].map((p) => p.prediction_id ?? p.id)).catch(() => ({}) as Record<string, SealTag>),
  ]);
  const prices = chart?.prices ?? [];
  const lastPrice = prices[prices.length - 1];
  const yearAgo = lastPrice ? new Date(Date.parse(`${lastPrice.date}T00:00:00Z`) - 365 * 864e5).toISOString().slice(0, 10) : "";
  const yearPrices = prices.filter((p) => p.date >= yearAgo);
  const chartCalls = isOn("stockChartCalls")
    ? recent.map((r) => ({ date: r.prediction_date, direction: r.direction, outcome: r.outcome, who: r.forecaster?.name ?? "A forecaster" }))
    : [];
  const industry = c.sector && INDUSTRIES.includes(c.sector) ? c.sector : null;
  const total = c.total_all_predictions ?? c.total_predictions ?? 0;

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={jsonLd({
          "@context": "https://schema.org",
          "@type": "WebPage",
          url: `${SITE}/asset/${t}`,
          name: `Who was right about ${nameOf(c)} (${t})`,
          about: { "@type": "Corporation", name: nameOf(c), tickerSymbol: t },
        })}
      />

      <header className="pt-8 sm:pt-12 lg:pt-16">
        <p className="text-body text-muted">
          <span translate="no">{t}</span>
          {industry && isOn("stockAbout") ? (
            <>
              {", "}
              <Link href={industryHref(industry)} className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
                {industry}
                <span className="sr-only">: forecasters ranked in this industry</span>
              </Link>
            </>
          ) : c.sector ? (
            `, ${c.sector}`
          ) : (
            ""
          )}
        </p>
        <h1 className="mt-1 flex items-center gap-3 text-display font-extrabold text-ink sm:text-display-wide">
          <TickerLogo ticker={t} size="lg" />
          <span className="min-w-0">{nameOf(c)}</span>
        </h1>
        {isOn("stockAbout") && c.description && (
          <p className="mt-3 max-w-text text-body text-ink">{firstSentence(c.description)}</p>
        )}
        {/* The size of the record on this stock, set large like a forecaster's record. */}
        <dl className="num mt-6 grid grid-cols-4 gap-x-3 border-t-2 border-ink pt-3 lg:gap-x-8 lg:pt-4">
          {([["Calls", total], ["Said up", c.bullish_count ?? 0], ["Said down", c.bearish_count ?? 0], ["Hold", c.neutral_count ?? 0]] as const).map(([label, v]) => (
            <div key={label}>
              <dt className="text-small font-extrabold text-ink lg:text-body">{label}</dt>
              <dd className="mt-1 text-title font-extrabold text-ink sm:text-figure lg:text-figure-wide">{n(v)}</dd>
            </div>
          ))}
        </dl>
        <p className="sr-only">
          {n(total)} public calls on {t} on the record.
        </p>
        {lastPrice && (
          <p className="mt-2 max-w-text text-small text-muted">
            Last close we have: <span className="num text-ink">${lastPrice.close.toFixed(2)}</span> on {day(lastPrice.date)}.
          </p>
        )}
      </header>

      {isOn("stockWhoWasRight") && <WhoWasRight c={c} />}

      {now?.available && (now.calls?.length ?? 0) > 0 && (
        <Section
          id="top-now"
          title={`What forecasters near the top say about ${t} now`}
          sub={`Not the list above: forecasters near the top of the whole record, with an open call on ${t} from the last ${Math.round((now.open_call_days ?? 180) / 30)} months.`}
        >
          <p className="text-body text-ink">
            {now.verdict === "up" || now.verdict === "down" ? (
              <>
                {(now.verdict === "up" ? now.down : now.up) === 0 ? "All" : "Most"} of them say <Said direction={now.verdict} />: {now.up} up, {now.down} down.
              </>
            ) : (
              <>
                They are split: {now.up} up, {now.down} down.
              </>
            )}
          </p>
          <ul className="mt-2 divide-y divide-line border-b border-line">
            {(now.calls ?? []).slice(0, 8).map((r) => (
              <li key={`${r.expert.id}-${r.date}`} className="flex items-center justify-between gap-4 py-2">
                <Link href={expertHref(r.expert)} className="min-h-tap content-center text-lead font-extrabold text-ink underline-offset-4 hover:underline">
                  {r.expert.name}
                </Link>
                <span className="text-small text-muted">
                  <Said direction={r.direction} /> {r.date ? `on ${day(r.date)}` : ""}
                </span>
              </li>
            ))}
          </ul>
        </Section>
      )}

      {prices.length > 1 && (
        <Section id="price" title={`${t} price`}>
          {isOn("chartRanges") ? (
            <PriceRanges ticker={t} prices={prices} calls={chartCalls} />
          ) : yearPrices.length > 1 ? (
            <PriceChart
              prices={yearPrices}
              label={`${t} closing price over the last year${chartCalls.length ? ", with a mark where each of the newest checked calls was made" : ""}`}
              calls={chartCalls}
            />
          ) : null}
        </Section>
      )}

      {waiting.length > 0 && (
        <Section id="waiting" title="Calls waiting to be checked">
          <CallList>
            {waiting.map((p) => {
              const id = p.prediction_id ?? p.id;
              const who = p.forecaster ?? (p.forecaster_id ? { id: p.forecaster_id, name: p.forecaster_name ?? "" } : null);
              return <CallRow key={id} c={{ ...p, id, ticker: t }} lock={labels[String(id)]} who={who ? { name: who.name, href: `/forecaster/${who.id}` } : undefined} />;
            })}
          </CallList>
        </Section>
      )}

      {recent.length > 0 && (
        <Section id="checked" title="Just checked">
          <CallList>
            {recent.map((p) => {
              const id = p.prediction_id ?? p.id;
              const who = p.forecaster ?? (p.forecaster_id ? { id: p.forecaster_id, name: p.forecaster_name ?? "" } : null);
              return <CallRow key={id} c={{ ...p, id, ticker: t }} lock={labels[String(id)]} who={who ? { name: who.name, href: `/forecaster/${who.id}` } : undefined} />;
            })}
          </CallList>
        </Section>
      )}

      <Section id="more" title="More about this stock">
        <p className="max-w-text text-body text-ink">
          The discussion is still on{" "}
          <a href={`${OLD_SITE}/asset/${t}`} className="font-semibold underline underline-offset-4 hover:decoration-2">
            the older stock page
          </a>
          . To see what forecasters say about many stocks at once, open{" "}
          {isOn("stocksList") ? (
            <Link href="/consensus" className="font-semibold underline underline-offset-4 hover:decoration-2">
              Stocks
            </Link>
          ) : (
            <a href={`${OLD_SITE}/consensus`} className="font-semibold underline underline-offset-4 hover:decoration-2">
              What analysts say
              <OlderTag />
            </a>
          )}
          .
        </p>
      </Section>
    </>
  );
}

function WhoWasRight({ c }: { c: AssetConsensus }) {
  const t = c.ticker;
  // The heading says "sorted by % right", so sort by the number each row shows
  // (rounded the same way), then by how many calls it rests on. The API's own
  // order can differ by a point or two after rounding.
  const top = [...(c.top_accurate_forecasters ?? [])].sort(
    (a, b) => Math.round(b.ticker_accuracy ?? 0) - Math.round(a.ticker_accuracy ?? 0) || (b.ticker_predictions ?? 0) - (a.ticker_predictions ?? 0),
  );
  const few = c.few_calls_forecasters ?? [];
  if (top.length === 0) {
    return (
      <Section id="who-was-right" title={`Too few checked calls on ${t} to judge yet`} sub="We rank people on a stock only after 5 or more of their calls on it were checked.">
        {few.length > 0 && (
          <ul className="divide-y divide-line border-b border-line">
            {few.map((f) => (
              <li key={f.id} className="py-3">
                <Link href={expertHref(f)} className="inline-flex min-h-tap items-center text-body font-extrabold text-ink underline underline-offset-4 hover:decoration-2">
                  {f.name}
                </Link>
                <span className="text-body text-muted">
                  : {f.ticker_right ?? 0} right{f.ticker_close ? `, ${f.ticker_close} close` : ""} on {f.ticker_predictions ?? 0} checked calls
                </span>
                <p className="text-small">
                  <NowLine call={f.latest_call} />
                </p>
              </li>
            ))}
          </ul>
        )}
        <Note>{NOTE}</Note>
      </Section>
    );
  }
  const open = top.map((r) => r.latest_call).filter((x) => x?.outcome === "pending");
  const up = open.filter((x) => dirKey(x?.direction) === "up").length;
  const down = open.filter((x) => dirKey(x?.direction) === "down").length;
  const hold = open.length - up - down;
  const none = top.length - open.length;
  const say = (k: number) => (k === 1 ? "says" : "say");
  const parts = [
    up ? <span key="u" className="font-semibold">{up} {say(up)} up</span> : null,
    down ? <span key="d" className="font-semibold">{down} {say(down)} down</span> : null,
    hold ? <span key="h" className="font-semibold">{hold} {say(hold)} hold</span> : null,
    none ? <span key="n">{none} {none === 1 ? "has" : "have"} no open call</span> : null,
  ].filter(Boolean);
  const base = c.up_call_baseline;

  return (
    <Section id="who-was-right" title={`Who was right about ${t} before`} sub={`${c.top_min_used || 10}+ checked calls on ${t}, sorted by % right (${WORDS.closeHalf}).`}>
      <p className="text-body text-ink">
        Of these {top.length} people, right now:{" "}
        {parts.map((p, i) => (
          <span key={i}>
            {i ? ", " : ""}
            {p}
          </span>
        ))}
        .
      </p>
      <ul className="mt-2 divide-y divide-line border-b border-line">
        {top.slice(0, fold(top.length)).map((f) => (
          <RecordRow key={f.id} f={f} t={t} />
        ))}
      </ul>
      {top.length > fold(top.length) && (
        <details className="group">
          <summary className="flex min-h-tap cursor-pointer list-none items-center font-semibold text-ink underline underline-offset-4 group-open:hidden [&::-webkit-details-marker]:hidden">
            Show {top.length - FIRST_ROWS} more
          </summary>
          <ul className="divide-y divide-line border-b border-line">
            {top.slice(FIRST_ROWS).map((f) => (
              <RecordRow key={f.id} f={f} t={t} />
            ))}
          </ul>
        </details>
      )}
      {c.top_min_used != null && c.top_min_used > 0 && c.top_min_used < CAUTION_BELOW && (
        <Note>
          Few people have {CAUTION_BELOW}+ checked calls on {t}, so this list includes people with {c.top_min_used}+.
        </Note>
      )}
      {base && base.checked >= CAUTION_BELOW && (
        <Note>
          For comparison: calls that said &ldquo;up&rdquo; on {t} were right {pct(base.right_pct)} of the time ({n(base.checked)}{" "}
          checked, {WORDS.closeHalf}). A record close to that may just mean the stock went up.
        </Note>
      )}
      <Note>{NOTE}</Note>
      <HowChecked />
    </Section>
  );
}

function RecordRow({ f, t }: { f: StockExpert; t: string }) {
  const count = f.ticker_predictions ?? 0;
  const p = Math.round(f.ticker_accuracy ?? 0);
  const who = [f.source ? (WORDS.source as Record<string, string>)[f.source] : null, f.firm].filter(Boolean).join(", ");
  return (
    <li className="py-3">
      <div className="flex items-start justify-between gap-4">
        <Link href={expertHref(f)} className="group flex min-h-tap min-w-0 flex-col justify-center">
          <span className="block truncate text-lead font-extrabold text-ink underline-offset-4 group-hover:underline">{f.name}</span>
          {who && <span className="block truncate text-small text-muted">{who}</span>}
        </Link>
        <span className="shrink-0 text-right">
          <span className="num block text-number font-extrabold text-ink lg:text-title-wide">{p}%</span>
          <span className="block text-small text-muted">
            right on {n(count)} checked{count < CAUTION_BELOW ? ", too few to judge" : ""}
          </span>
        </span>
      </div>
      <p className="mt-1 text-small">
        <NowLine call={f.latest_call} />
      </p>
      {isOn("stockCalls") && (
        <p className="text-small">
          <Link href={`/forecaster/${f.id}/stock/${t}`} className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
            Their {count === 1 ? "call" : `${n(count)} checked calls`} on <span translate="no" className="ml-1">{t}</span>
          </Link>
        </p>
      )}
    </li>
  );
}

function NowLine({ call }: { call?: { direction: string; outcome?: string | null; prediction_date: string } | null }) {
  if (!call) return <span className="text-muted">Their latest call on this stock is not on the record.</span>;
  if (call.outcome === "pending") {
    return (
      <span>
        <span className="text-muted">Says now: </span>
        <Said direction={call.direction} />
        <span className="text-muted">, {day(call.prediction_date)}</span>
      </span>
    );
  }
  const stale = Date.now() - Date.parse(call.prediction_date) > 365 * 24 * 3600 * 1000;
  const result = call.outcome ? WORDS.result[call.outcome === "hit" || call.outcome === "correct" ? "right" : call.outcome === "near" ? "close" : "wrong"] : "";
  return (
    <span>
      <span className="text-muted">{stale ? `No call since ${year(call.prediction_date)}. Last: ` : "No open call. Last: "}</span>
      <Said direction={call.direction} />
      <span className="text-muted">
        , {day(call.prediction_date)}
        {result ? `, ${result}` : ""}
      </span>
    </span>
  );
}
