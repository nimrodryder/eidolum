"use client";

// Shown only when a page has never loaded and the API server does not answer.
// Pages that loaded before keep showing their last saved copy instead.
export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  return (
    <section className="max-w-text pt-12 sm:pt-20">
      <h1 className="text-display font-semibold tracking-tight text-ink">This page could not load right now</h1>
      <p className="mt-3 text-lead text-muted">Our data server did not answer. Please try again in a minute.</p>
      <button onClick={reset} className="mt-5 min-h-tap rounded-control bg-ink px-5 text-body font-semibold text-page">
        Try again
      </button>
    </section>
  );
}
