import Link from "next/link";
import { SearchBox } from "@/components/SearchBox";

// Shown for any address that does not exist, with a real "not found" (404) answer.
export default function NotFound() {
  return (
    <section className="max-w-text pt-12 sm:pt-20">
      <h1 className="text-display font-semibold tracking-tight text-ink">We can&rsquo;t find that page</h1>
      <p className="mt-3 text-lead text-muted">
        The stock or expert may not be in our records yet, or the address has a typo. Try searching:
      </p>
      <div className="mt-5">
        <SearchBox />
      </div>
      <p className="mt-6 flex flex-wrap gap-x-6 text-body">
        <Link href="/" className="inline-flex min-h-tap items-center font-semibold text-ink underline decoration-line underline-offset-4 hover:decoration-brand">
          Home
        </Link>
        <Link href="/leaderboard" className="inline-flex min-h-tap items-center font-semibold text-ink underline decoration-line underline-offset-4 hover:decoration-brand">
          All experts
        </Link>
      </p>
    </section>
  );
}
