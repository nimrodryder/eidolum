import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { type CallFilter, CALL_FILTERS } from "@/lib/api";
import { isOn } from "@/lib/switches";
import { ExpertPage, expertTitle, loadExpert, parseId } from "../../expert";

export const revalidate = 900;
export async function generateStaticParams() {
  return [];
}

// /calls/2, /calls/3 ... are later pages; /calls/right, /calls/wrong and /calls/waiting are filtered lists.
function parsePage(raw: string): { page: number; show?: CallFilter } {
  if (isOn("callFilters") && Object.hasOwn(CALL_FILTERS, raw)) return { page: 1, show: raw as CallFilter };
  if (!/^\d{1,4}$/.test(raw) || Number(raw) < 2) notFound();
  return { page: Number(raw) };
}

export async function generateMetadata({ params }: PageProps<"/forecaster/[id]/calls/[page]">): Promise<Metadata> {
  const p = await params;
  const { page, show } = parsePage(p.page);
  const f = await loadExpert(parseId(p.id), page, show);
  return {
    title: show ? `${expertTitle(f)}, ${show} calls` : `${expertTitle(f)}, page ${page}`,
    alternates: { canonical: `/forecaster/${f.id}/calls/${show ?? page}` },
    robots: { index: false, follow: true },
  };
}

export default async function Page({ params }: PageProps<"/forecaster/[id]/calls/[page]">) {
  const p = await params;
  const { page, show } = parsePage(p.page);
  const f = await loadExpert(parseId(p.id), page, show);
  if (!show && (f.predictions ?? []).length === 0) notFound();
  return <ExpertPage f={f} page={page} show={show} />;
}
