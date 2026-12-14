import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { PROTOTYPE_TICKERS, getStock } from "@/lib/data";
import { ExpertLink, Outcome, Said, SectionTitle, SourceLabel } from "@/components/ui";
import { fmtDate, jsonLd, old, pct, SITE } from "@/lib/site";

export async function generateStaticParams() {
  return PROTOTYPE_TICKERS.map((ticker) => ({ ticker }));
}

export async function generateMetadata({ params }: PageProps<"/asset/[ticker]">): Promise<Metadata> {
  const { ticker } = await params;
  const s = await getStock(ticker);
  if (!s) return {};
  const best = s.bestRecord[0];
  return {
    title: `${s.company} (${s.ticker}): which analysts were right?`,
    description: `${s.total.toLocaleString("en-US")} public calls on ${s.ticker}, each checked against the price. Best record: ${best.name}, right on ${best.right} of ${best.checked}. See who was right and what they say now.`,
    alternates: { canonical: `/asset/${s.ticker}` },
  };
}

export default async function StockPage({ params }: PageProps<"/asset/[ticker]">) {
  const { ticker } = await params;
  const s = await getStock(ticker);
  if (!s) notFound();

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={jsonLd({
          "@context": "https://schema.org",
          "@type": "WebPage",
          name: `${s.company} (${s.ticker}): which analysts were right?`,
          url: `${SITE}/asset/${s.ticker}`,
          about: { "@type": "Corporation", name: s.company, tickerSymbol: s.ticker },
        })}
      />
      <h1 className="pt-10 text-[30px] font-bold leading-tight tracking-tight">
        {s.company} <span className="font-semibold text-muted">{s.ticker}</span>
      </h1>
      <p className="mt-1 text-[16px] text-muted">
        <span className="num">{s.total.toLocaleString("en-US")}</span> public calls saved ·{" "}
        <span className="num">{s.open}</span> still waiting for a result
      </p>

      <SectionTitle sub={`People with 10 or more checked calls on ${s.ticker}, best record first.`}>
        Who was right about {s.ticker}?
      </SectionTitle>
      <ol className="mt-1 divide-y divide-line">
        {s.bestRecord.map((x) => (
          <li key={x.id} className="flex items-center gap-3 py-3.5">
            <div className="min-w-0 flex-1">
              <ExpertLink id={x.id} name={x.name} className="block truncate text-[17px] font-semibold" />
              <p className="mt-0.5 text-sm text-muted">
                Last said <Said direction={x.last.direction} /> on {fmtDate(x.last.date)} ·{" "}
                {x.last.result === "open" ? `we check on ${fmtDate(x.last.checkDate)}` : `that call was ${x.last.result}`}
              </p>
            </div>
            <div className="shrink-0 text-right">
              <p className="num text-xl font-semibold">
                {x.right} <span className="text-base font-medium text-muted">of {x.checked}</span>
              </p>
              <p className="text-xs text-muted">calls right</p>
            </div>
          </li>
        ))}
      </ol>
      <p className="mt-3 text-sm leading-6 text-muted">
        A good record on one stock does not make the next call on it more likely to be right.
      </p>

      <SectionTitle sub="Open calls from the last 6 months by people at the top of our ranking.">
        What top-ranked experts say now
      </SectionTitle>
      <p className="num mt-3 text-[22px] font-semibold">
        <span className="text-up">▲ {s.topNow.up} say up</span>
        <span className="text-muted"> · </span>
        <span className={s.topNow.down ? "text-down" : "text-muted"}>▼ {s.topNow.down} say down</span>
      </p>
      <ul className="mt-2 divide-y divide-line">
        {s.topNow.calls.map((x) => (
          <li key={x.id} className="flex items-baseline justify-between py-3 text-[16px]">
            <ExpertLink id={x.id} name={x.name} className="font-medium" />
            <span className="text-sm text-muted">
              <Said direction={x.direction} /> · {fmtDate(x.date)}
            </span>
          </li>
        ))}
      </ul>

      <SectionTitle sub={`All ${s.total.toLocaleString("en-US")} calls we have saved on ${s.ticker}.`}>What everyone said</SectionTitle>
      <div
        className="mt-3 flex h-3 overflow-hidden rounded-full"
        role="img"
        aria-label={`${pct(s.upPct)} said up, ${pct(s.downPct)} said down, ${pct(s.holdPct)} said hold`}
      >
        <span className="bg-up" style={{ width: `${s.upPct}%` }} />
        <span className="bg-down" style={{ width: `${s.downPct}%` }} />
        <span className="bg-line" style={{ width: `${s.holdPct}%` }} />
      </div>
      <p className="num mt-2 text-[15px]">
        <span className="font-semibold text-up">{pct(s.upPct)} up</span> ·{" "}
        <span className="font-semibold text-down">{pct(s.downPct)} down</span> ·{" "}
        <span className="text-muted">{pct(s.holdPct)} hold</span>
      </p>

      <SectionTitle sub="Newest first. Each one links to the original call.">Latest checked calls</SectionTitle>
      <ul className="mt-1 divide-y divide-line">
        {s.checkedCalls.map((x) => (
          <li key={x.id} className="flex items-center gap-3 py-3">
            <div className="min-w-0 flex-1">
              <ExpertLink id={x.expertId} name={x.expert} className="block truncate text-[16px] font-semibold" />
              <p className="mt-0.5 text-sm text-muted">
                <SourceLabel source={x.source} /> · said <Said direction={x.direction} /> on {fmtDate(x.date)} ·{" "}
                <a href={old(`/prediction/${x.id}`)} className="underline underline-offset-2">
                  see the call
                </a>
              </p>
            </div>
            <Outcome result={x.result} />
          </li>
        ))}
      </ul>
    </>
  );
}
