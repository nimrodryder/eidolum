// Small marks used in every list: what someone said, how it turned out, where they said it.
// Colour rule (DESIGN.md > Colors): only the result words "Right" and "Wrong" get colour.
// Directions, returns and "beat the S&P 500" are ink.
import { WORDS, dirKey, resultKey, sourceLabel } from "@/lib/words";

export function Said({ direction }: { direction: string | null | undefined }) {
  const d = dirKey(direction);
  return <span className="font-semibold text-ink">{WORDS.direction[d]}</span>;
}

/** The result word. `big`: the verdict of a register entry, set large (DESIGN.md > result). */
export function Outcome({ outcome, big = false }: { outcome: string | null | undefined; big?: boolean }) {
  const r = resultKey(outcome);
  const cls = r === "right" ? "text-result-right" : r === "wrong" ? "text-result-wrong" : r === "close" ? "text-ink" : "text-muted";
  const size = big ? (r === "open" ? "text-lead lg:text-title" : "text-verdict lg:text-verdict-wide") : "";
  return <span className={`font-extrabold ${size} ${cls}`}>{WORDS.result[r]}</span>;
}

export function Source({ platform }: { platform: string | null | undefined }) {
  return <span>{sourceLabel(platform)}</span>;
}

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
