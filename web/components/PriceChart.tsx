// Closing prices drawn on the server as plain SVG (no chart library, no JavaScript).
import { shortDay } from "@/lib/format";

export function PriceChart({ prices, label }: { prices: { date: string; close: number }[]; label: string }) {
  if (prices.length < 2) return null;
  const W = 640;
  const H = 220;
  const P = { l: 70, r: 12, t: 14, b: 34 };
  const vals = prices.map((p) => p.close);
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const span = max - min || 1;
  const x = (i: number) => P.l + (i / (prices.length - 1)) * (W - P.l - P.r);
  const y = (v: number) => P.t + (1 - (v - min) / span) * (H - P.t - P.b);
  const d = prices.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.close).toFixed(1)}`).join("");
  const up = vals[vals.length - 1] >= vals[0];
  const money = (v: number) => `$${v >= 100 ? Math.round(v).toLocaleString("en-US") : v.toFixed(2)}`;
  const first = prices[0];
  const last = prices[prices.length - 1];
  return (
    <figure>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} className="h-auto w-full">
        {[min, max].map((v) => (
          <g key={v}>
            <line x1={P.l} x2={W - P.r} y1={y(v)} y2={y(v)} className="stroke-line" />
            <text x={P.l - 8} y={y(v) + 6} textAnchor="end" className="fill-muted text-[18px]">
              {money(v)}
            </text>
          </g>
        ))}
        <path d={d} fill="none" className={up ? "stroke-up" : "stroke-down"} strokeWidth="2.5" />
        <text x={P.l} y={H - 6} className="fill-muted text-[18px]">
          {shortDay(first.date)} {first.date.slice(0, 4)}
        </text>
        <text x={W - P.r} y={H - 6} textAnchor="end" className="fill-muted text-[18px]">
          {shortDay(last.date)} {last.date.slice(0, 4)}
        </text>
      </svg>
    </figure>
  );
}
