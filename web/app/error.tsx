"use client";

// Shown only when a page has never loaded and the API server does not answer.
// Pages that loaded before keep showing their last saved copy instead.
export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  return (
    <section className="max-w-text pt-12 sm:pt-20">
      <h1 className="text-display font-extrabold text-ink">This page could not load right now</h1>
      <p className="mt-3 text-lead text-muted">Our data server did not answer. Try again in a minute.</p>
      <p className="mt-5 flex flex-wrap items-center gap-x-6 gap-y-2">
        <button onClick={reset} className="min-h-tap rounded-control bg-ink px-5 text-body font-semibold text-page">
          Try again
        </button>
        <a href="/" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4">
          Home
        </a>
        <a href="/leaderboard" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4">
          All forecasters
        </a>
      </p>
    </section>
  );
}
