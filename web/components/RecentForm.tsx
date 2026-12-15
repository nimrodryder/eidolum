import type { Call } from "@/lib/api";
import { resultKey, WORDS } from "@/lib/words";

/**
 * The last checked calls, newest first, as a row of result marks (R / C / W) with
 * the words for screen readers and a count line under it. List sites show recent
 * form this way (a last-10 row); here each mark is a letter, so color is never the
 * only signal.
 */
export function RecentForm({ calls, max = 10 }: { calls: Call[]; max?: number }) {
  const done = calls.filter((c) => resultKey(c.outcome) !== "open").slice(0, max);
  if (done.length < 5) return null;
  const count = (k: "right" | "close" | "wrong") => done.filter((c) => resultKey(c.outcome) === k).length;
  return (
    <div className="mt-4 max-w-text">
      <p className="text-small font-semibold text-ink">Last {done.length} checked, newest first</p>
      <ol className="mt-1 flex gap-1" aria-label={`Last ${done.length} checked calls, newest first`}>
        {done.map((c) => {
          const r = resultKey(c.outcome);
          const cls =
            r === "right" ? "border-result-right text-result-right" : r === "wrong" ? "border-result-wrong text-result-wrong" : "border-ink text-ink";
          return (
            <li key={c.id} className={`num flex h-7 w-7 items-center justify-center rounded-control border-2 text-small font-extrabold ${cls}`}>
              <span aria-hidden="true">{WORDS.result[r].charAt(0)}</span>
              <span className="sr-only">{WORDS.result[r]}</span>
            </li>
          );
        })}
      </ol>
      <p className="num mt-1 text-small text-muted">
        {count("right")} right, {count("close")} close, {count("wrong")} wrong. R, C and W stand for Right, Close and Wrong.
      </p>
    </div>
  );
}
