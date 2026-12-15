import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { CallList, CallRow } from "@/components/CallRow";
import { HowChecked } from "@/components/HowChecked";
import { Source } from "@/components/Marks";
import { Note, Section } from "@/components/Section";
import { MIN_STOCK } from "@/components/StockPick";
import { cleanTicker, getForecasterOnStock, getRecordLabels } from "@/lib/api";
import { n, pct, plural } from "@/lib/format";
import { stockHref } from "@/lib/site";
import { isOn } from "@/lib/switches";
import { WORDS } from "@/lib/words";
import { parseId } from "../../expert";

// One forecaster's calls on one stock: "is this person usually right about MU?"
// Counts come from the API (?ticker=), like every other number on the site.

export const revalidate = 900;
export async function generateStaticParams() {
  return [];
}

async function load(rawId: string, rawTicker: string) {
  if (!isOn("stockCalls")) notFound();
  const id = parseId(rawId);
  const t = cleanTicker(decodeURIComponent(rawTicker));
  if (!t) notFound();
  const f = await getForecasterOnStock(id, t);
  if (!f?.name) notFound();
  return { f, t };
}

export async function generateMetadata({ params }: PageProps<"/forecaster/[id]/stock/[ticker]">): Promise<Metadata> {
  const p = await params;
  const { f, t } = await load(p.id, p.ticker);
  return {
    title: `${f.name} on ${t}: every call and how it turned out`,
    alternates: { canonical: `/forecaster/${f.id}/stock/${t}` },
    robots: { index: false, follow: true },
  };
}

export default async function Page({ params }: PageProps<"/forecaster/[id]/stock/[ticker]">) {
  const p = await params;
  const { f, t } = await load(p.id, p.ticker);
  // An older API ignores ?ticker=, so keep only this stock's calls either way.
  const calls = (f.predictions ?? [])
    .filter((c) => c.ticker === t)
    .sort((a, b) => Date.parse(b.prediction_date ?? "") - Date.parse(a.prediction_date ?? "") || 0);
  const tc = f.ticker_counts ?? null;
  const labels = await getRecordLabels(calls.map((c) => c.id)).catch(() => ({}) as Record<string, "locked" | "corrected">);
  return (
    <>
      <header className="max-w-list pt-8 sm:pt-12">
        <p className="text-small text-muted">
          <Link href={`/forecaster/${f.id}`} className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
            {f.name}
          </Link>
          {", "}
          <Source platform={f.platform} />
        </p>
        <h1 className="text-display font-extrabold text-ink">
          {`${f.name} on ${t}`}
        </h1>
        {tc ? (
          <p className="num mt-3 max-w-text text-lead text-ink">
            {tc.evaluated > 0 ? (
              <>
                <strong className="font-extrabold">
                  {n(tc.hits)} right, {n(tc.nears)} close, {n(tc.misses)} wrong
                </strong>{" "}
                on {plural(tc.evaluated, "checked call")} on {t}
                {tc.accuracy_rate != null && tc.evaluated >= MIN_STOCK ? `: ${pct(tc.accuracy_rate)} right, ${WORDS.closeHalf}` : ""}.
                {tc.evaluated < MIN_STOCK && <span className="block text-body text-muted">{WORDS.fewCalls}: fewer than {MIN_STOCK} checked calls on {t}.</span>}
              </>
            ) : (
              <>No checked calls on {t} yet.</>
            )}
            {tc.pending > 0 && <span className="block text-body text-muted">{n(tc.pending)} more waiting to be checked.</span>}
          </p>
        ) : null}
        <p className="mt-2 flex flex-wrap gap-x-5 text-body">
          <Link href={stockHref(t)} className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
            Everyone on <span translate="no" className="ml-1">{t}</span>
          </Link>
          <Link href={`/forecaster/${f.id}`} className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
            Their whole record
          </Link>
        </p>
      </header>

      <Section id="calls" title={`Every call on ${t}`} sub="Newest first, each with a link to where they said it when we have one.">
        {calls.length === 0 ? (
          <p className="text-body text-muted">
            {f.name} has no calls on {t} on the record.
          </p>
        ) : (
          <CallList>
            {calls.map((c) => (
              <CallRow key={c.id} c={c} lock={labels[String(c.id)]} />
            ))}
          </CallList>
        )}
        {(tc?.all ?? 0) > calls.length && <Note>Showing the newest {n(calls.length)} of {n(tc?.all ?? 0)}.</Note>}
        <Note>{WORDS.notAdviceShort}</Note>
        <HowChecked />
      </Section>
    </>
  );
}
