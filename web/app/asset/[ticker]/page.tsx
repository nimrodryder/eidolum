import type { Metadata } from "next";
import Link from "next/link";
import { notFound, permanentRedirect } from "next/navigation";
import { CallRow } from "@/components/CallRow";
import { Said } from "@/components/Marks";
import { PriceChart } from "@/components/PriceChart";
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
import { day, n, pct, year } from "@/lib/format";
import { OLD_SITE, SITE, expertHref, jsonLd } from "@/lib/site";
import { isOn } from "@/lib/switches";
import { WORDS, dirKey } from "@/lib/words";

// Built the first time someone opens it, then cached and refreshed every 15 minutes.
// An unknown symbol gets a real 404 (the API says which symbols exist).
export const revalidate = 900;
export async function generateStaticParams() {
  return [];
}

const CAUTION_BELOW = 10;
const FIRST_ROWS = 3;
const NOTE = "A good record on one stock does not mean the next call will be right. This is not investment advice.";

async function load(raw: string) {
  const t = cleanTicker(decodeURIComponent(raw));
  if (!t) notFound();
  if (t !== raw) permanentRedirect(`/asset/${t}`);
  const c = await getAssetConsensus(t);
  if (!c) notFound();
  return c;
}

const nameOf = (c: AssetConsensus) => c.company_name || c.ticker;

export async function generateMetadata({ params }: PageProps<"/asset/[ticker]">): Promise<Metadata> {
  const c = await load((await params).ticker);
  const title = `Who was right about ${nameOf(c)} (${c.ticker}) stock?`;
  const description = `${n(c.total_all_predictions ?? c.total_predictions ?? 0)} public calls on ${c.ticker} from Wall Street analysts, YouTubers and X accounts, checked against what the stock really did. See who was right before and what they say now.`;
  return { title, description, alternates: { canonical: `/asset/${c.ticker}` }, openGraph: { title, description } };
}

export default async function StockPage({ params }: PageProps<"/asset/[ticker]">) {
  const c = await load((await params).ticker);
  const t = c.ticker;
  const recent = (c.recent_predictions ?? []).slice(0, 15);
  const waiting = (c.pending_predictions ?? []).slice(0, 15);
  const [now, chart, labels] = await Promise.all([
    getTopExpertsOnStock(t).catch(() => null),
    isOn("stockChart") ? getPriceChart(t).catch(() => null) : null,
    getRecordLabels([...recent, ...waiting].map((p) => p.prediction_id ?? p.id)).catch(() => ({}) as Record<string, "locked" | "corrected">),
  ]);
  const prices = chart?.prices ?? [];
  const lastPrice = prices[prices.length - 1];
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

      <header className="max-w-list pt-8 sm:pt-12">
        <p className="text-body text-muted">{[t, c.sector].filter(Boolean).join(", ")}</p>
        <h1 className="mt-1 text-display font-semibold tracking-tight text-ink">{nameOf(c)}</h1>
        <p className="mt-2 max-w-text text-body text-muted">
          {n(total)} public calls on {t} saved so far
          {c.bullish_count || c.bearish_count ? (
            <>
              : <span className="text-up">{n(c.bullish_count ?? 0)} up</span>,{" "}
              <span className="text-down">{n(c.bearish_count ?? 0)} down</span>
              {c.neutral_count ? <>, {n(c.neutral_count)} hold</> : null}
            </>
          ) : null}
          .
          {lastPrice && (
            <>
              {" "}
              Last close we have: <span className="num text-ink">${lastPrice.close.toFixed(2)}</span> on {day(lastPrice.date)}.
            </>
          )}
        </p>
      </header>

      {isOn("stockWhoWasRight") && <WhoWasRight c={c} />}

      {now?.available && (now.calls?.length ?? 0) > 0 && (
        <Section
          id="top-now"
          title={`What the top-ranked experts say about ${t} now`}
          sub={`Open calls from the last ${Math.round((now.open_call_days ?? 180) / 30)} months by experts at the top of our list.`}
        >
          <p className="text-lead text-ink">
            {now.verdict === "up" || now.verdict === "down" ? (
              <>
                Most say <Said direction={now.verdict} />: {now.up} up, {now.down} down.
              </>
            ) : (
              <>
                They are split: {now.up} up, {now.down} down.
              </>
            )}
          </p>
          <ul className="mt-2 divide-y divide-line border-y border-line">
            {(now.calls ?? []).slice(0, 8).map((r) => (
              <li key={`${r.expert.id}-${r.date}`} className="flex items-center justify-between gap-4 py-2">
                <Link href={expertHref(r.expert)} className="min-h-tap content-center text-body font-semibold text-ink hover:underline hover:decoration-brand hover:underline-offset-4">
                  {r.expert.name}
                </Link>
                <span className="text-small text-muted">
                  <Said direction={r.direction} /> {r.date ? `on ${day(r.date)}` : ""}
                </span>
              </li>
            ))}
          </ul>
          <Note>This is what they are saying, not advice.</Note>
        </Section>
      )}

      {prices.length > 1 && (
        <Section id="price" title={`${t} price, last year`}>
          <PriceChart prices={prices} label={`${t} closing price over the last year`} />
        </Section>
      )}

      {waiting.length > 0 && (
        <Section id="waiting" title="Calls waiting to be checked" sub="Newest first.">
          <ul className="divide-y divide-line border-y border-line">
            {waiting.map((p) => {
              const id = p.prediction_id ?? p.id;
              const who = p.forecaster ?? (p.forecaster_id ? { id: p.forecaster_id, name: p.forecaster_name ?? "" } : null);
              return <CallRow key={id} c={{ ...p, id, ticker: t }} lock={labels[String(id)]} who={who ? { name: who.name, href: `/forecaster/${who.id}` } : undefined} />;
            })}
          </ul>
        </Section>
      )}

      {recent.length > 0 && (
        <Section id="checked" title="Just checked" sub="The newest calls on this stock whose time is up, and how they turned out.">
          <ul className="divide-y divide-line border-y border-line">
            {recent.map((p) => {
              const id = p.prediction_id ?? p.id;
              const who = p.forecaster ?? (p.forecaster_id ? { id: p.forecaster_id, name: p.forecaster_name ?? "" } : null);
              return <CallRow key={id} c={{ ...p, id, ticker: t }} lock={labels[String(id)]} who={who ? { name: who.name, href: `/forecaster/${who.id}` } : undefined} />;
            })}
          </ul>
        </Section>
      )}

      <Section id="more" title="More about this stock">
        <p className="max-w-text text-body text-ink">
          The discussion and the older full view are on{" "}
          <a href={`${OLD_SITE}/asset/${t}`} className="font-semibold underline decoration-line underline-offset-4 hover:decoration-brand">
            the full stock page
          </a>
          . To see what every analyst says about many stocks at once, open{" "}
          <a href="/consensus" className="font-semibold underline decoration-line underline-offset-4 hover:decoration-brand">
            What analysts say
          </a>
          .
        </p>
      </Section>
    </>
  );
}

function WhoWasRight({ c }: { c: AssetConsensus }) {
  const t = c.ticker;
  const top = c.top_accurate_forecasters ?? [];
  const few = c.few_calls_forecasters ?? [];
  if (top.length === 0) {
    return (
      <Section id="who-was-right" title={`Not enough checked calls on ${t} yet to say who is right`} sub="We name the most accurate people on a stock only after 5 or more of their calls on it were checked.">
        {few.length > 0 && (
          <ul className="divide-y divide-line border-y border-line">
            {few.map((f) => (
              <li key={f.id} className="py-3">
                <Link href={expertHref(f)} className="inline-flex min-h-tap items-center text-body font-semibold text-ink hover:underline hover:decoration-brand hover:underline-offset-4">
                  {f.name}
                </Link>
                <span className="text-body text-muted">
                  : right {f.ticker_right ?? 0} of {f.ticker_predictions ?? 0}
                  {f.ticker_close ? `, close ${f.ticker_close}` : ""}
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
    up ? <span key="u" className="font-semibold text-up">{up} {say(up)} up</span> : null,
    down ? <span key="d" className="font-semibold text-down">{down} {say(down)} down</span> : null,
    hold ? <span key="h" className="font-semibold">{hold} {say(hold)} hold</span> : null,
    none ? <span key="n">{none} {none === 1 ? "has" : "have"} no open call</span> : null,
  ].filter(Boolean);
  const base = c.up_call_baseline;

  return (
    <Section id="who-was-right" title={`Who was right about ${t} before`} sub="The most accurate people on this stock, and what they say now.">
      <p className="text-lead text-ink">
        Right now:{" "}
        {parts.map((p, i) => (
          <span key={i}>
            {i ? ", " : ""}
            {p}
          </span>
        ))}
        .
      </p>
      <ul className="mt-2 divide-y divide-line border-y border-line">
        {top.slice(0, FIRST_ROWS).map((f) => (
          <RecordRow key={f.id} f={f} t={t} />
        ))}
      </ul>
      {top.length > FIRST_ROWS && (
        <details className="group">
          <summary className="flex min-h-tap cursor-pointer list-none items-center font-semibold text-ink underline decoration-line underline-offset-4 group-open:hidden [&::-webkit-details-marker]:hidden">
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
          checked). A record close to that may just mean the stock went up.
        </Note>
      )}
      <Note>{NOTE}</Note>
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
        <Link href={expertHref(f)} className="flex min-h-tap min-w-0 flex-col justify-center hover:underline hover:decoration-brand hover:underline-offset-4">
          <span className="block truncate text-lead font-semibold text-ink">{f.name}</span>
          {who && <span className="block truncate text-small text-muted">{who}</span>}
        </Link>
        <span className="shrink-0 text-right">
          <span className={`num block text-number font-semibold ${p > 50 ? "text-up" : "text-down"}`}>{p}% right</span>
          <span className="block text-small text-muted" title={`${count} of their calls on ${t} were checked`}>
            {n(count)} calls checked{count < CAUTION_BELOW ? ", few, could be luck" : ""}
          </span>
        </span>
      </div>
      <p className="mt-1 text-small">
        <NowLine call={f.latest_call} />
      </p>
    </li>
  );
}

function NowLine({ call }: { call?: { direction: string; outcome?: string | null; prediction_date: string } | null }) {
  if (!call) return <span className="text-muted">No call found</span>;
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
        {result ? `, ${result.toLowerCase()}` : ""}
      </span>
    </span>
  );
}
