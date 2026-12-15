// Closing prices drawn on the server as plain SVG (no chart library, no JavaScript).
import { day } from "@/lib/format";
import { useId } from "react";

export function PriceChart({ prices, label }: { prices: { date: string; close: number }[]; label: string }) {
  if (prices.length < 2) return null;
  const W = 640;
  const H = 200;
  const vals = prices.map((p) => p.close);
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const span = max - min || 1;
  const x = (i: number) => (i / (prices.length - 1)) * W;
  const y = (v: number) => 4 + (1 - (v - min) / span) * (H - 8);
  const d = prices.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.close).toFixed(1)}`).join("");
  // Same money format as the call entries: always two decimals.
  const money = (v: number) => `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const first = prices[0];
  const last = prices[prices.length - 1];
  const when = (iso: string) => day(iso);
  const capId = useId();
  // Labels are page text, not SVG text, so they stay readable at phone size.
  return (
    <figure className="max-w-text">
      <div className="flex items-baseline justify-between text-small text-muted">
        <span>
          Highest <span className="num text-ink">{money(max)}</span>
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} aria-describedby={capId} preserveAspectRatio="none" className="mt-1 h-40 w-full border-y border-line sm:h-48">
        <path d={d} fill="none" className="stroke-ink" strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
      </svg>
      <div className="mt-1 flex items-baseline justify-between text-small text-muted">
        <span>
          Lowest <span className="num text-ink">{money(min)}</span>
        </span>
      </div>
      <div className="mt-1 flex justify-between text-small text-muted">
        <span>{when(first.date)}</span>
        <span>{when(last.date)}</span>
      </div>
      <figcaption id={capId} className="mt-2 text-small text-muted">
        Closed at <span className="num text-ink">{money(last.close)}</span> on {when(last.date)}, from{" "}
        <span className="num text-ink">{money(first.close)}</span> on {when(first.date)}. Lowest{" "}
        <span className="num text-ink">{money(min)}</span>, highest <span className="num text-ink">{money(max)}</span>.
      </figcaption>
    </figure>
  );
}
