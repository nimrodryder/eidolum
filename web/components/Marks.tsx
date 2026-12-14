// Small marks used in every list: what someone said, how it turned out, where they said it.
import { WORDS, dirKey, resultKey, sourceLabel } from "@/lib/words";

export function Said({ direction }: { direction: string | null | undefined }) {
  const d = dirKey(direction);
  const cls = d === "up" ? "text-up" : d === "down" ? "text-down" : "text-muted";
  const arrow = d === "up" ? "▲ " : d === "down" ? "▼ " : "";
  return (
    <span className={`font-semibold ${cls}`}>
      {arrow}
      {WORDS.direction[d]}
    </span>
  );
}

export function Outcome({ outcome }: { outcome: string | null | undefined }) {
  const r = resultKey(outcome);
  const cls =
    r === "right" ? "bg-up-wash text-up" : r === "wrong" ? "bg-down-wash text-down" : "bg-wash text-muted";
  return <span className={`inline-block rounded-pill px-2.5 py-0.5 text-small font-semibold ${cls}`}>{WORDS.result[r]}</span>;
}

export function Source({ platform }: { platform: string | null | undefined }) {
  return <span>{sourceLabel(platform)}</span>;
}

/** "+28%" in green or red, with "vs S&P 500" under it. */
export function BeatSp({ value, size = "number" }: { value: number | null | undefined; size?: "number" | "hero" }) {
  if (value == null) return null;
  const r = Math.round(value);
  const cls = r >= 0 ? "text-up" : "text-down";
  return (
    <span className="inline-flex flex-col items-end">
      <span className={`num font-semibold ${size === "hero" ? "text-hero-number" : "text-number"} ${cls}`}>
        {r > 0 ? "+" : ""}
        {r}%
      </span>
      <span className="text-small text-muted">{WORDS.beatSp}</span>
    </span>
  );
}
