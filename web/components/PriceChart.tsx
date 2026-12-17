// Closing prices drawn on the server as plain SVG (no chart library, no JavaScript).
// With `calls`: a mark on the line where each checked call was made.
//   Shape = what they said: a triangle pointing up for "up", down for "down".
//   Fill = how it turned out: Right is a solid green mark, Close a solid ink mark,
//   Wrong an open (hollow) red mark. Hollow vs solid tells Right from Wrong
//   without colour (the dark-mode green/red pair fails the colour-blind check
//   on its own; dataviz validator, 2026-12-17), and the call list under the
//   chart carries every value in words.
// Colour rule (DESIGN.md > Colors): Right/Wrong colour only on "the dot of a
// scored call in a chart"; directions stay shapes, never colours.
import { day } from "@/lib/format";
import { WORDS, dirKey, resultKey } from "@/lib/words";
import { useId } from "react";

export type ChartCall = { date: string; direction: string; outcome?: string | null; who: string };

const W = 640;
const H = 300;
const PAD = 14; // room for a mark at the top or bottom edge

export function PriceChart({ prices, label, calls = [] }: { prices: { date: string; close: number }[]; label: string; calls?: ChartCall[] }) {
  const capId = useId();
  if (prices.length < 2) return null;
  const vals = prices.map((p) => p.close);
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const span = max - min || 1;
  const x = (i: number) => (i / (prices.length - 1)) * W;
  const y = (v: number) => PAD + (1 - (v - min) / span) * (H - 2 * PAD);
  const d = prices.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.close).toFixed(1)}`).join("");
  // Same money format as the call entries: always two decimals.
  const money = (v: number) => `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const first = prices[0];
  const last = prices[prices.length - 1];

  // Each call sits on the line on the first trading day on or after it was made.
  const marks = calls
    .map((c) => {
      const dir = dirKey(c.direction);
      const res = resultKey(c.outcome);
      const date = c.date.slice(0, 10);
      if ((dir !== "up" && dir !== "down") || res === "open" || date < first.date || date > last.date) return null;
      const i = prices.findIndex((p) => p.date >= date);
      if (i < 0) return null;
      return { ...c, dir, res, i, cx: x(i), cy: y(prices[i].close) };
    })
    .filter((m) => m !== null);
  const shown = new Set(marks.map((m) => m.res));

  // Labels are page text, not SVG text, so they stay readable at phone size.
  return (
    <figure className="max-w-text">
      <div className="flex items-baseline justify-between text-small text-muted">
        <span>
          Highest <span className="num text-ink">{money(max)}</span>
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} aria-describedby={capId} className="mt-1 h-auto w-full overflow-visible border-y border-line">
        <path d={d} fill="none" className="stroke-ink" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
        {marks.map((m, k) => (
          <g key={k}>
            <title>{`${m.who} said ${WORDS.direction[m.dir]} on ${day(m.date)}: ${WORDS.result[m.res]}`}</title>
            <Tri dir={m.dir} res={m.res} cx={m.cx} cy={m.cy} />
          </g>
        ))}
      </svg>
      <div className="mt-1 flex items-baseline justify-between text-small text-muted">
        <span>
          Lowest <span className="num text-ink">{money(min)}</span>
        </span>
      </div>
      <div className="mt-1 flex justify-between text-small text-muted">
        <span>{day(first.date)}</span>
        <span>{day(last.date)}</span>
      </div>
      {marks.length > 0 && (
        <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-small text-muted" aria-label="What the marks mean">
          <li className="inline-flex items-center gap-1.5">
            <Key dir="up" res="close" /> Said up
          </li>
          <li className="inline-flex items-center gap-1.5">
            <Key dir="down" res="close" /> Said down
          </li>
          {(["right", "close", "wrong"] as const)
            .filter((r) => shown.has(r))
            .map((r) => (
              <li key={r} className="inline-flex items-center gap-1.5">
                <Key dir="up" res={r} /> {WORDS.result[r]}
              </li>
            ))}
        </ul>
      )}
      <figcaption id={capId} className="mt-2 text-small text-muted">
        Closed at <span className="num text-ink">{money(last.close)}</span> on {day(last.date)}, from{" "}
        <span className="num text-ink">{money(first.close)}</span> on {day(first.date)}. Lowest{" "}
        <span className="num text-ink">{money(min)}</span>, highest <span className="num text-ink">{money(max)}</span>.
        {marks.length > 0 && (
          <>
            {" "}
            Marks: {marks.length === 1 ? "the newest checked call" : `the ${marks.length} newest checked calls`} made in this time, each
            listed under &ldquo;Just checked&rdquo; below.
          </>
        )}
      </figcaption>
    </figure>
  );
}

const FILL = { right: "fill-result-right stroke-result-right", wrong: "fill-page stroke-result-wrong", close: "fill-ink stroke-ink" } as const;

/** A triangle about 18 units wide, pointing the way they said, ringed in the page colour. */
function Tri({ dir, res, cx, cy }: { dir: "up" | "down"; res: "right" | "wrong" | "close"; cx: number; cy: number }) {
  const s = 9;
  const pts =
    dir === "up"
      ? `${cx},${cy - s} ${cx + s},${cy + s * 0.75} ${cx - s},${cy + s * 0.75}`
      : `${cx},${cy + s} ${cx + s},${cy - s * 0.75} ${cx - s},${cy - s * 0.75}`;
  return (
    <>
      {/* Ring in the page colour so a mark stays clear where it crosses the line or another mark. */}
      <polygon points={pts} className="fill-page stroke-page" strokeWidth="7" strokeLinejoin="round" />
      <polygon points={pts} className={FILL[res]} strokeWidth="3" strokeLinejoin="round" />
    </>
  );
}

/** The same mark at text size, for the key under the chart. */
function Key({ dir, res }: { dir: "up" | "down"; res: "right" | "wrong" | "close" }) {
  return (
    <svg viewBox="-12 -12 24 24" className="size-4 shrink-0" aria-hidden="true">
      <Tri dir={dir} res={res} cx={0} cy={0} />
    </svg>
  );
}
