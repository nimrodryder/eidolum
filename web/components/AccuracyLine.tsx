// One line, drawn on the server as plain SVG: a forecaster's share of calls right
// (close counts half) after each checked call, oldest check first. Data is the
// API's accuracy_over_time (backend/routers/forecasters.py _build_accuracy_trend):
// cumulative, so the last point is their record as of today.
// One series: no legend. The dashed line at 50% is a reference ("half right"),
// named in the caption; scale names sit in a gutter, never over the line. Text is page text in the text inks; the line is ink.
import { useId } from "react";

export type AccuracyPoint = { prediction_number: number; cumulative_accuracy: number; total: number };

const W = 640;
const H = 260;
const P = { l: 8, r: 8, t: 16, b: 16 };
/** The first calls swing the share from 0% to 100%; start once it means something. */
const FROM_CALL = 10;

const ord = (k: number) => {
  const t = k % 100;
  if (t >= 11 && t <= 13) return `${k}th`;
  return `${k}${["th", "st", "nd", "rd"][k % 10] ?? "th"}`;
};

export function AccuracyLine({ points, name }: { points: AccuracyPoint[]; name: string }) {
  const capId = useId();
  const pts = points.filter((p) => p.prediction_number >= FROM_CALL);
  if (pts.length < 3) return null;
  const firstN = pts[0].prediction_number;
  const lastN = pts[pts.length - 1].prediction_number;
  const spanN = lastN - firstN || 1;
  const x = (k: number) => P.l + ((k - firstN) / spanN) * (W - P.l - P.r);
  const y = (v: number) => P.t + (1 - v / 100) * (H - P.t - P.b);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${x(p.prediction_number).toFixed(1)},${y(p.cumulative_accuracy).toFixed(1)}`).join("");
  const end = pts[pts.length - 1];
  const start = pts[0];
  const vals = pts.map((p) => p.cumulative_accuracy);
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  const r = (v: number) => `${Math.round(v)}%`;

  return (
    <figure className="max-w-text">
      {/* Scale names sit in their own gutter left of the plot, so they never cover the line. */}
      <div className="relative pl-11">
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${name}: share of checked calls right after each one`} aria-describedby={capId} className="h-auto w-full overflow-visible border-y border-line">
          {/* 100% and 0% as hairlines, 50% as the dashed reference. */}
          <line x1={P.l} x2={W - P.r} y1={y(100)} y2={y(100)} className="stroke-line" strokeWidth="1" vectorEffect="non-scaling-stroke" />
          <line x1={P.l} x2={W - P.r} y1={y(0)} y2={y(0)} className="stroke-line" strokeWidth="1" vectorEffect="non-scaling-stroke" />
          <line x1={P.l} x2={W - P.r} y1={y(50)} y2={y(50)} className="stroke-muted" strokeWidth="1.5" strokeDasharray="6 4" vectorEffect="non-scaling-stroke" />
          <path d={d} fill="none" className="stroke-ink" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
          {/* End dot, ringed in the page colour. */}
          <circle cx={x(end.prediction_number)} cy={y(end.cumulative_accuracy)} r="9" className="fill-ink stroke-page" strokeWidth="4" />
        </svg>
        {[100, 50, 0].map((v) => (
          <span
            key={v}
            aria-hidden="true"
            className="num pointer-events-none absolute left-0 -translate-y-1/2 text-small text-muted"
            style={{ top: `${(y(v) / H) * 100}%` }}
          >
            {v}%
          </span>
        ))}
      </div>
      <div className="mt-1 flex justify-between pl-11 text-small text-muted">
        <span>{ord(firstN)} checked call</span>
        <span>
          {ord(lastN)}: <span className="num font-semibold text-ink">{r(end.cumulative_accuracy)}</span>
        </span>
      </div>
      <figcaption id={capId} className="mt-2 text-small text-muted">
        After their {ord(firstN)} checked call they were right {r(start.cumulative_accuracy)} of the time; after their {ord(lastN)},{" "}
        {r(end.cumulative_accuracy)}. Lowest along the way {r(lo)}, highest {r(hi)}. The dashed line is half right (50%). Close counts half. Oldest check first.
      </figcaption>
    </figure>
  );
}
