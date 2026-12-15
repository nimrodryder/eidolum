// A titled block of a page. Every section on every page uses this, so spacing
// and heading sizes stay the same everywhere. The heading sits on a 2 px ink
// rule: the head of a register page (DESIGN.md > Layout). On desktop a section
// runs the width of the page and its heading is set larger, so the page reads
// as a register with chapters, not a phone column.
export function Section({
  title,
  sub,
  id,
  children,
  wide = false,
}: {
  title: React.ReactNode;
  sub?: React.ReactNode;
  id?: string;
  children: React.ReactNode;
  /** Kept for callers; every section now runs the page width on desktop. */
  wide?: boolean;
}) {
  void wide;
  return (
    <section id={id} aria-labelledby={id ? `${id}-title` : undefined} className="mt-14 lg:mt-20">
      <h2 id={id ? `${id}-title` : undefined} className="border-b-2 border-ink pb-2 text-title font-extrabold text-ink lg:pb-3 lg:text-title-wide">
        {title}
      </h2>
      {sub && <p className="mt-2 max-w-note text-small text-muted">{sub}</p>}
      <div className="mt-1">{children}</div>
    </section>
  );
}

export function Note({ children }: { children: React.ReactNode }) {
  return <p className="mt-3 max-w-note text-small text-muted">{children}</p>;
}
