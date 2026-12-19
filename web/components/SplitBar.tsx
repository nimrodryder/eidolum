// A record as one bar, in place of the old site's pie charts (Nimrod 2026-12-19:
// "תוסיף"). Right, Close and Wrong in their result colours; Said up in ink, Said down
// in grey. The numbers stay in words next to the bar, so the bar is never the only
// way to read them (dataviz: identity is never colour alone). Spans only, so it can
// sit inside a link (a list row).
import { n } from "@/lib/format";

export type BarPart = { label: string; value: number; tone: "right" | "close" | "wrong" | "up" | "down" | "rest" };

const TONE: Record<BarPart["tone"], string> = {
  right: "bg-result-right",
  close: "bg-bar-close",
  wrong: "bg-result-wrong",
  up: "bg-ink",
  down: "bg-bar-down",
  rest: "bg-line",
};

/** `decorative`: the same numbers are already written right next to it (a list row), so screen readers skip it. */
export function SplitBar({
  parts,
  thin = false,
  decorative = false,
  className = "",
}: {
  parts: BarPart[];
  thin?: boolean;
  decorative?: boolean;
  className?: string;
}) {
  const shown = parts.filter((p) => p.value > 0);
  const total = shown.reduce((s, p) => s + p.value, 0);
  if (total <= 0) return null;
  const label = parts.map((p) => `${p.label} ${n(p.value)}`).join(", ");
  return (
    <span {...(decorative ? { "aria-hidden": true } : { role: "img", "aria-label": label })} className={`flex w-full gap-0.5 ${thin ? "h-1.5" : "h-2.5"} ${className}`}>
      {shown.map((p) => (
        <span
          key={p.label}
          className={`min-w-1 rounded-full ${TONE[p.tone]}`}
          style={{ flexGrow: p.value, flexBasis: 0 }}
        />
      ))}
    </span>
  );
}
