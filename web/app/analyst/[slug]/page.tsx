import { notFound, permanentRedirect } from "next/navigation";
import { getForecasterBySlug } from "@/lib/api";

// Old address /analyst/ruben-roy: find the expert and send the visitor to /forecaster/624.
export const revalidate = 3600;
export async function generateStaticParams() {
  return [];
}

export default async function Page({ params }: PageProps<"/analyst/[slug]">) {
  const { slug } = await params;
  if (!/^[A-Za-z0-9%._-]{1,120}$/.test(slug)) notFound();
  const f = await getForecasterBySlug(decodeURIComponent(slug).toLowerCase());
  if (!f?.id) notFound();
  permanentRedirect(`/forecaster/${f.id}`);
}
