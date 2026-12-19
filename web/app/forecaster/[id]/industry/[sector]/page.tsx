import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { CallList, CallRow } from "@/components/CallRow";
import { MIN_RECORD } from "@/components/ExpertRow";
import { HowChecked } from "@/components/HowChecked";
import { Source } from "@/components/Marks";
import { Note, Section } from "@/components/Section";
import { getForecasterInIndustry, getForecasterSectors, getRecordLabels } from "@/lib/api";
import type { SealTag } from "@/lib/api";
import { n, pct } from "@/lib/format";
import { INDUSTRIES, industryHref } from "@/lib/industries";
import { isOn } from "@/lib/switches";
import { WORDS } from "@/lib/words";
import { parseId } from "../../expert";

// One forecaster's calls in one industry: "is this person any good on tech?"
// (the old expert page's industry buttons over the call list). The calls come
// from the API (?sector=), the counts from /forecaster/{id}/sectors.

export const revalidate = 900;
export async function generateStaticParams() {
  return [];
}

async function load(rawId: string, rawSector: string) {
  if (!isOn("industryCalls")) notFound();
  const id = parseId(rawId);
  const sector = decodeURIComponent(rawSector);
  if (!INDUSTRIES.includes(sector)) notFound();
  const [f, sectors] = await Promise.all([getForecasterInIndustry(id, sector), getForecasterSectors(id).catch(() => null)]);
  if (!f?.name) notFound();
  const stats = sectors?.sector_strengths?.find((s) => s.sector === sector) ?? null;
  return { f, sector, stats };
}

export async function generateMetadata({ params }: PageProps<"/forecaster/[id]/industry/[sector]">): Promise<Metadata> {
  const p = await params;
  const { f, sector } = await load(p.id, p.sector);
  return {
    title: `${f.name} on ${sector} stocks: every call and how it turned out`,
    alternates: { canonical: `/forecaster/${f.id}/industry/${encodeURIComponent(sector)}` },
    robots: { index: false, follow: true },
  };
}

export default async function Page({ params }: PageProps<"/forecaster/[id]/industry/[sector]">) {
  const p = await params;
  const { f, sector, stats } = await load(p.id, p.sector);
  const calls = (f.predictions ?? [])
    .filter((c) => !c.sector || c.sector === sector)
    .sort((a, b) => Date.parse(b.prediction_date ?? "") - Date.parse(a.prediction_date ?? "") || 0);
  const labels = await getRecordLabels(calls.map((c) => c.id)).catch(() => ({}) as Record<string, SealTag>);
  const scored = stats?.scored ?? null;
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
        <h1 className="text-display font-extrabold text-ink">{`${f.name} on ${sector}`}</h1>
        {stats && (
          <p className="num mt-3 max-w-text text-lead text-ink">
            {scored != null && scored < MIN_RECORD ? (
              <>
                {n(stats.count)} calls in {sector}, {n(scored)} checked.{" "}
                <span className="block text-body text-muted">{WORDS.fewCalls}: fewer than {MIN_RECORD} checked calls here.</span>
              </>
            ) : (
              <>
                <strong className="font-extrabold">{pct(stats.accuracy)} right</strong> on {n(scored ?? stats.count)} checked calls in {sector} ({WORDS.closeHalf}).
              </>
            )}
          </p>
        )}
        <p className="mt-2 flex flex-wrap gap-x-5 text-body">
          <Link href={industryHref(sector)} className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
            Everyone in {sector}
          </Link>
          <Link href={`/forecaster/${f.id}`} className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
            Their whole record
          </Link>
        </p>
      </header>

      <Section id="calls" title={`Every call in ${sector}, newest first`}>
        {calls.length === 0 ? (
          <p className="text-body text-muted">
            {f.name} has no calls in {sector} on the record.
          </p>
        ) : (
          <CallList>
            {calls.map((c) => (
              <CallRow key={c.id} c={c} lock={labels[String(c.id)]} />
            ))}
          </CallList>
        )}
        {(stats?.count ?? 0) > calls.length && <Note>Showing the newest {n(calls.length)} of {n(stats?.count ?? 0)}.</Note>}
        <Note>{WORDS.notAdviceShort}</Note>
        <HowChecked />
      </Section>
    </>
  );
}
