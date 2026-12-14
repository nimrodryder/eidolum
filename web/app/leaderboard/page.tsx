import type { Metadata } from "next";
import { getExperts } from "@/lib/data";
import { ExpertRow } from "@/components/ui";
import { SITE, jsonLd } from "@/lib/site";

export const metadata: Metadata = {
  title: "Stock experts ranked by results",
  description:
    "Wall Street analysts, YouTubers and X accounts ranked by how far their stock calls beat the S&P 500, with how many calls each number rests on.",
  alternates: { canonical: "/leaderboard" },
};

export default async function Leaderboard() {
  const experts = await getExperts();
  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={jsonLd({
          "@context": "https://schema.org",
          "@type": "ItemList",
          name: "Stock experts ranked by results",
          itemListElement: experts.map((e) => ({
            "@type": "ListItem",
            position: e.rank,
            name: e.name,
            url: `${SITE}/forecaster/${e.id}`,
          })),
        })}
      />
      <h1 className="pt-10 text-[30px] font-bold leading-tight tracking-tight">Experts ranked by results</h1>
      <p className="mt-3 text-[16px] leading-7 text-muted">
        The big number is how far each person&rsquo;s &ldquo;up&rdquo; calls beat the S&amp;P 500 in the 13 weeks after
        the call, on average, over the last 2 years. Short records are pulled toward zero so a few lucky calls cannot
        top the list.
      </p>
      <ol className="mt-4 divide-y divide-line">
        {experts.map((e) => (
          <ExpertRow key={e.id} e={e} />
        ))}
      </ol>
    </>
  );
}
