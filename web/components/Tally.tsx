import { n } from "@/lib/format";

// Four big counts side by side (Right / Close / Wrong / Checked, or
// Calls / Said up / Said down / Hold). Four-digit counts do not fit four
// columns on a phone, so the row turns into two rows of two; and if the
// figures still would not fit their column (big system text on a small
// phone), they shrink to fit instead of running into each other (globals.css > .tally).
export type TallyItem = { label: string; value: number; tone?: string };

export function Tally({ items, size = "figure", className = "" }: { items: readonly TallyItem[]; size?: "figure" | "title"; className?: string }) {
  const chars = Math.max(...items.map((i) => n(i.value).length));
  const twoRows = chars > 3; // "1,188" and up
  return (
    <dl
      className={`tally num grid gap-x-3 ${twoRows ? "tally-2 grid-cols-2 gap-y-3 sm:grid-cols-4" : "grid-cols-4"} ${size === "title" ? "tally-title" : ""} ${chars > 5 ? "" : "tally-wide"} ${className}`}
      style={{ "--chars": chars } as React.CSSProperties}
    >
      {items.map(({ label, value, tone }) => (
        <div key={label} className="min-w-0">
          <dt className={`text-small font-extrabold lg:text-body ${tone ?? "text-ink"}`}>{label}</dt>
          <dd className="tally-num mt-1 font-extrabold text-ink">{n(value)}</dd>
        </div>
      ))}
    </dl>
  );
}
