import type { Metadata } from "next";
import { notFound, permanentRedirect } from "next/navigation";
import { type CallFilter, CALL_FILTERS } from "@/lib/api";
import { isOn } from "@/lib/switches";
import { ExpertPage, expertTitle, loadExpert, parseId } from "../../../expert";

// Later pages of a filtered list: /forecaster/624/calls/right/2 ...
export const revalidate = 900;
export async function generateStaticParams() {
  return [];
}

function parse(show: string, n: string, id?: string): { show: CallFilter; page: number } {
  if (!isOn("callFilters") || !Object.hasOwn(CALL_FILTERS, show)) notFound();
  // Page 1 of a filtered list lives at the plain tab address.
  if (id && n === "1") permanentRedirect(`/forecaster/${encodeURIComponent(id)}/calls/${show}`);
  if (!/^\d{1,4}$/.test(n) || Number(n) < 2) notFound();
  return { show: show as CallFilter, page: Number(n) };
}

export async function generateMetadata({ params }: PageProps<"/forecaster/[id]/calls/[page]/[n]">): Promise<Metadata> {
  const p = await params;
  const { show, page } = parse(p.page, p.n, p.id);
  const f = await loadExpert(parseId(p.id), page, show);
  return {
    title: `${expertTitle(f)}, ${show} calls, page ${page}`,
    alternates: { canonical: `/forecaster/${f.id}/calls/${show}/${page}` },
    robots: { index: false, follow: true },
  };
}

export default async function Page({ params }: PageProps<"/forecaster/[id]/calls/[page]/[n]">) {
  const p = await params;
  const { show, page } = parse(p.page, p.n, p.id);
  const f = await loadExpert(parseId(p.id), page, show);
  if ((f.predictions ?? []).length === 0) notFound();
  return <ExpertPage f={f} page={page} show={show} />;
}
