import type { Metadata } from "next";
import { ExpertPage, expertDescription, expertTitle, loadExpert, parseId } from "./expert";

// Built the first time someone opens it, then served from the cache and
// refreshed every 15 minutes. An unknown id gets a real 404.
export const revalidate = 900;
export async function generateStaticParams() {
  return [];
}

export async function generateMetadata({ params }: PageProps<"/forecaster/[id]">): Promise<Metadata> {
  const f = await loadExpert(parseId((await params).id), 1);
  return {
    title: expertTitle(f),
    description: expertDescription(f),
    alternates: { canonical: `/forecaster/${f.id}` },
    openGraph: { title: expertTitle(f), description: expertDescription(f) },
  };
}

export default async function Page({ params }: PageProps<"/forecaster/[id]">) {
  const f = await loadExpert(parseId((await params).id), 1);
  return <ExpertPage f={f} page={1} />;
}
