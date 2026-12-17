// Line chart drawn on the server as plain SVG: no chart library, no JavaScript.
// Shows two running totals: $100 on each of the expert's "up" calls, against
// $100 in the S&P 500 over the same days.
import { shortDay } from "@/lib/format";

type Point = { date: string; expert: number; market: number };

export function TrackChart({ series, label }: { series: Point[]; label: string }) {
  if (series.length < 2) return null;
  const W = 640;
  const H = 240;
  const P = { l: 70, r: 12, t: 14, b: 34 };
  const vals = series.flatMap((s) => [s.expert, s.market, 0]);
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const span = max - min || 1;
  const x = (i: number) => P.l + (i / (series.length - 1)) * (W - P.l - P.r);
  const y = (v: number) => P.t + (1 - (v - min) / span) * (H - P.t - P.b);
  const line = (k: "expert" | "market") => series.map((s, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(s[k]).toFixed(1)}`).join("");
  // Drop a tick that would print on top of the $0 line.
  const ticks = [min, 0, max].filter((v, i, a) => a.indexOf(v) === i && (v === 0 || Math.abs(v) / span > 0.12));
  const money = (v: number) => `${v < 0 ? "-" : ""}$${Math.abs(Math.round(v)).toLocaleString("en-US")}`;
  const last = series[series.length - 1];

  return (
    <figure className="max-w-text">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${label}: their up calls ${money(last.expert)}, the S&P 500 ${money(last.market)}, from ${shortDay(series[0].date)} ${series[0].date.slice(0, 4)} to ${shortDay(last.date)} ${last.date.slice(0, 4)}.`} className="h-auto w-full">
        {ticks.map((v) => (
          <g key={v}>
            <line x1={P.l} x2={W - P.r} y1={y(v)} y2={y(v)} className="stroke-line" strokeWidth={v === 0 ? 1.5 : 1} />
            <text x={P.l - 8} y={y(v) + 4} textAnchor="end" className="fill-muted text-chart">
              {money(v)}
            </text>
          </g>
        ))}
        <path d={line("market")} fill="none" className="stroke-muted" strokeWidth="2" strokeDasharray="5 4" />
        <path d={line("expert")} fill="none" className="stroke-ink" strokeWidth="2.5" />
        <text x={P.l} y={H - 6} className="fill-muted text-chart">
          {shortDay(series[0].date)} {series[0].date.slice(0, 4)}
        </text>
        <text x={W - P.r} y={H - 6} textAnchor="end" className="fill-muted text-chart">
          {shortDay(last.date)} {last.date.slice(0, 4)}
        </text>
      </svg>
      <figcaption className="mt-2 flex flex-wrap gap-x-5 text-small text-muted">
        <span>
          <span aria-hidden="true" className="text-ink">
            ━
          </span>{" "}
          Their up calls: <span className="num text-ink">{money(last.expert)}</span>
        </span>
        <span>
          <span aria-hidden="true">┅</span> S&amp;P 500 over the same days: <span className="num text-ink">{money(last.market)}</span>
        </span>
      </figcaption>
    </figure>
  );
}
