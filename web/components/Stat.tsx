// A headline number with a plain-words label and an optional line under it.
export function Stat({
  value,
  label,
  note,
  tone = "ink",
}: {
  value: React.ReactNode;
  label: React.ReactNode;
  note?: React.ReactNode;
  tone?: "ink" | "up" | "down" | "muted";
}) {
  const color = tone === "up" ? "text-up" : tone === "down" ? "text-down" : tone === "muted" ? "text-muted" : "text-ink";
  return (
    <div className="border-t border-line pt-3">
      <dd className={`num text-hero-number font-semibold ${color}`}>{value}</dd>
      <dt className="text-body font-semibold text-ink">{label}</dt>
      {note && <p className="mt-0.5 text-small text-muted">{note}</p>}
    </div>
  );
}

export function StatGrid({ children }: { children: React.ReactNode }) {
  return <dl className="mt-6 grid grid-cols-2 gap-x-6 gap-y-5 lg:grid-cols-4">{children}</dl>;
}
