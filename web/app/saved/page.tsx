import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { isOn } from "@/lib/switches";
import { SavedList } from "@/components/SavedList";

export const metadata: Metadata = {
  title: "Your forecasters",
  alternates: { canonical: "/saved" },
  robots: { index: false, follow: true },
};

export default function SavedPage() {
  if (!isOn("savedList")) notFound();
  return (
    <section className="max-w-list pt-8 sm:pt-12">
      <h1 className="text-display font-extrabold text-ink">Your forecasters</h1>
      <p className="mt-3 max-w-text text-lead text-ink">The people you saved, to open, compare, or follow by email.</p>
      <p className="mt-2 max-w-note text-small text-muted">
        Kept on this device only, with no account. To get someone&rsquo;s new calls by email, open their page.
      </p>
      <div className="mt-6">
        <SavedList
          empty={
            <p className="border-y border-line py-4 text-body text-ink">
              Nobody saved yet. Open a forecaster and press &ldquo;Save to your list&rdquo;.{" "}
              <Link href="/leaderboard" className="font-semibold underline underline-offset-4 hover:decoration-2">
                See every forecaster
              </Link>
            </p>
          }
        />
      </div>
    </section>
  );
}
