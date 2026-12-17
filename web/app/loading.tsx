// Shown while a page that is not cached yet is being built from the record.
export default function Loading() {
  return (
    <section className="max-w-text pt-8 sm:pt-12" aria-busy="true">
      <p role="status" className="text-lead text-muted">
        Loading the record…
      </p>
    </section>
  );
}
