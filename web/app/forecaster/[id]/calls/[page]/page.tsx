import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ExpertPage, expertTitle, loadExpert, parseId } from "../../expert";

export const revalidate = 900;
export async function generateStaticParams() {
  return [];
}

function parsePage(raw: string) {
  if (!/^\d{1,4}$/.test(raw) || Number(raw) < 2) notFound();
  return Number(raw);
}

export async function generateMetadata({ params }: PageProps<"/forecaster/[id]/calls/[page]">): Promise<Metadata> {
  const p = await params;
  const page = parsePage(p.page);
  const f = await loadExpert(parseId(p.id), page);
  return {
    title: `${expertTitle(f)}, page ${page}`,
    alternates: { canonical: `/forecaster/${f.id}/calls/${page}` },
    robots: { index: false, follow: true },
  };
}

export default async function Page({ params }: PageProps<"/forecaster/[id]/calls/[page]">) {
  const p = await params;
  const page = parsePage(p.page);
  const f = await loadExpert(parseId(p.id), page);
  if ((f.predictions ?? []).length === 0) notFound();
  return <ExpertPage f={f} page={page} />;
}
