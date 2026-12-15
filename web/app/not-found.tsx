import type { Metadata } from "next";
import Link from "next/link";
import { SearchBox } from "@/components/SearchBox";

export const metadata: Metadata = { title: "Not on the record", robots: { index: false } };

// Shown for any address that does not exist, with a real "not found" (404) answer.
export default function NotFound() {
  return (
    <section className="max-w-text pt-12 sm:pt-20">
      <h1 className="text-display font-extrabold text-ink">This page is not on the record</h1>
      <p className="mt-3 text-lead text-muted">
        The stock or the person may not be on the record yet, or the address has a typo. Search for it:
      </p>
      <div className="mt-5">
        <SearchBox />
      </div>
      <p className="mt-6 flex flex-wrap gap-x-6 text-body">
        <Link href="/" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
          Home
        </Link>
        <Link href="/leaderboard" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
          All forecasters
        </Link>
      </p>
    </section>
  );
}
