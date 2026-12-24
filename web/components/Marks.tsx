// Small marks used in every list: what someone said, how it turned out, where they said it.
// Colour rule (DESIGN.md > Colors): only the result words "Right" and "Wrong" get colour.
// Directions, returns and "beat the S&P 500" are ink.
import { isOn } from "@/lib/switches";
import { WORDS, dirKey, resultKey, sourceLabel } from "@/lib/words";

export function Said({ direction }: { direction: string | null | undefined }) {
  const d = dirKey(direction);
  return <span className="font-semibold text-ink">{WORDS.direction[d]}</span>;
}

/** The result word. `big`: the verdict of a register entry, set large (DESIGN.md > result). */
export function Outcome({ outcome, big = false, held }: { outcome: string | null | undefined; big?: boolean; held?: string | null }) {
  // A call held out of every score (lib/held.ts) carries its label, never a result word.
  if (held) return <span className={`inline-block max-w-40 text-right font-semibold text-muted ${big ? "text-body lg:text-lead" : ""}`}>{held}</span>;
  const r = resultKey(outcome);
  const cls = r === "right" ? "text-result-right" : r === "wrong" ? "text-result-wrong" : r === "close" ? "text-ink" : "text-muted";
  const size = big ? (r === "open" ? "text-lead lg:text-title" : "text-verdict lg:text-verdict-wide") : "";
  return <span className={`font-extrabold ${size} ${cls}`}>{WORDS.result[r]}</span>;
}

export function Source({ platform }: { platform: string | null | undefined }) {
  const mark = isOn("logos") ? SOURCE_MARK[platform ?? ""] : undefined;
  return (
    <span className={mark ? "inline-flex items-baseline gap-1.5" : undefined}>
      {mark && (
        <svg aria-hidden="true" viewBox="0 0 24 24" className="size-[0.9em] shrink-0 self-center fill-current">{/* design-ok: sized to the text */}
          <path d={mark} />
        </svg>
      )}
      {sourceLabel(platform)}
    </span>
  );
}

// The YouTube and X marks, in ink like every other mark (BRAND.md: one ink), next to the words.
const SOURCE_MARK: Record<string, string> = {
  youtube:
    "M23.5 6.2a3 3 0 0 0-2.1-2.1C19.5 3.6 12 3.6 12 3.6s-7.5 0-9.4.5A3 3 0 0 0 .5 6.2 31 31 0 0 0 0 12a31 31 0 0 0 .5 5.8 3 3 0 0 0 2.1 2.1c1.9.5 9.4.5 9.4.5s7.5 0 9.4-.5a3 3 0 0 0 2.1-2.1A31 31 0 0 0 24 12a31 31 0 0 0-.5-5.8zM9.6 15.6V8.4l6.2 3.6-6.2 3.6z",
  x: "M18.2 2.3h3.4l-7.4 8.4 8.7 11.5h-6.8l-5.3-7-6.1 7H1.3l7.9-9L.8 2.3h7l4.8 6.4 5.6-6.4zm-1.2 17.9h1.9L7 4.2H5l12 16z",
};

/** "+28%" with "vs the S&P 500" under it. Ink: a return is not a result. */
export function BeatSp({ value, calls }: { value: number | null | undefined; calls?: number | null }) {
  if (value == null) return null;
  const r = Math.round(value);
  return (
    <span className="inline-flex flex-col items-end">
      <span className="num text-number font-extrabold text-ink">
        {r > 0 ? "+" : ""}
        {r}%
      </span>
      <span className="max-w-32 text-right text-small text-muted">
        {calls ? `${WORDS.beatSp}, on ${calls.toLocaleString("en-US")} up calls` : WORDS.beatSpRow}
      </span>
    </span>
  );
}

/** A signed whole-number move: "+12%" / "-8%". Ink, never green or red. */
export function Move({ value }: { value: number }) {
  const r = Math.round(value);
  return (
    <span className="num font-semibold text-ink">
      {r > 0 ? "+" : ""}
      {r}%
    </span>
  );
}
