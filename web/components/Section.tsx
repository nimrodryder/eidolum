// A titled block of a page. Every section on every page uses this, so spacing
// and heading sizes stay the same everywhere. The heading sits on a 2 px ink
// rule: the head of a register page (DESIGN.md > Layout).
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
  wide?: boolean;
}) {
  return (
    <section id={id} aria-labelledby={id ? `${id}-title` : undefined} className={`mt-12 ${wide ? "" : "max-w-list"}`}>
      <h2 id={id ? `${id}-title` : undefined} className="border-b-2 border-ink pb-2 text-title font-extrabold text-ink">
        {title}
      </h2>
      {sub && <p className="mt-2 max-w-text text-small text-muted">{sub}</p>}
      <div className="mt-1">{children}</div>
    </section>
  );
}

export function Note({ children }: { children: React.ReactNode }) {
  return <p className="mt-3 max-w-text text-small text-muted">{children}</p>;
}
