// The record as a short register: one line per number, the label on the left,
// the figure on the right, and what it rests on under it. Not a grid of tiles.
export function Stat({ value, label, note }: { value: React.ReactNode; label: React.ReactNode; note?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4 border-b border-line py-3">
      <dt className="text-body font-semibold text-ink">{label}</dt>
      <dd className="num shrink-0 text-number font-extrabold text-ink">{value}</dd>
      {note && <dd className="mt-0.5 basis-full text-small text-muted">{note}</dd>}
    </div>
  );
}

export function StatGrid({ children }: { children: React.ReactNode }) {
  return <dl className="mt-6 max-w-text border-t-2 border-ink">{children}</dl>;
}
