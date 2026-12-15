import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { type CallFilter, CALL_FILTERS } from "@/lib/api";
import { isOn } from "@/lib/switches";
import { ExpertPage, expertTitle, loadExpert, parseId } from "../../../expert";

// Later pages of a filtered list: /forecaster/624/calls/right/2 ...
export const revalidate = 900;
export async function generateStaticParams() {
  return [];
}

function parse(show: string, n: string): { show: CallFilter; page: number } {
  if (!isOn("callFilters") || !Object.hasOwn(CALL_FILTERS, show)) notFound();
  if (!/^\d{1,4}$/.test(n) || Number(n) < 2) notFound();
  return { show: show as CallFilter, page: Number(n) };
}

export async function generateMetadata({ params }: PageProps<"/forecaster/[id]/calls/[page]/[n]">): Promise<Metadata> {
  const p = await params;
  const { show, page } = parse(p.page, p.n);
  const f = await loadExpert(parseId(p.id), page, show);
  return {
    title: `${expertTitle(f)}, ${show} calls, page ${page}`,
    alternates: { canonical: `/forecaster/${f.id}/calls/${show}/${page}` },
    robots: { index: false, follow: true },
  };
}

export default async function Page({ params }: PageProps<"/forecaster/[id]/calls/[page]/[n]">) {
  const p = await params;
  const { show, page } = parse(p.page, p.n);
  const f = await loadExpert(parseId(p.id), page, show);
  if ((f.predictions ?? []).length === 0) notFound();
  return <ExpertPage f={f} page={page} show={show} />;
}
