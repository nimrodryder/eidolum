import Link from "next/link";
import type { BoardRow } from "@/lib/api";
import { n } from "@/lib/format";
import { expertHref } from "@/lib/site";
import { WORDS } from "@/lib/words";
import { BeatSp, Source } from "./Marks";

export type RowMetric = "alpha" | "hit_rate" | "avg_return" | "none";

/** Fewest checked calls before a percentage is treated as a record (Nimrod, 2026-12-11). */
export const MIN_RECORD = 30;

/**
 * One forecaster in a list. The whole row is one link (big tap target).
 * Rank in the margin, name and source, the record in counts, and one number
 * at the right with its label. Every percentage says what it rests on.
 */
export function ExpertRow({ e, rank, metric = "alpha" }: { e: BoardRow; rank?: number; metric?: RowMetric }) {
  const right = e.hits ?? e.correct_predictions ?? 0;
  const close = e.nears ?? 0;
  const checked = e.scored_count ?? e.total_predictions ?? 0;
  const wrong = e.misses ?? Math.max(0, checked - right - close);
  const few = checked < MIN_RECORD;
  return (
    <li>
      <Link href={expertHref(e)} className="group flex min-h-tap items-center gap-3 py-3.5 hover:bg-wash sm:px-2">
        {rank != null && <span className="num w-8 shrink-0 text-small text-muted">{rank}</span>}
        <span className="min-w-0 flex-1">
          <span className="block truncate text-body font-extrabold text-ink underline-offset-4 group-hover:underline">{e.name}</span>
          <span className="block truncate text-small text-muted">
            <Source platform={e.platform} />
            {e.firm ? `, ${e.firm}` : ""}
          </span>
          <span className="num block text-small text-muted">
            {n(right)} right, {n(close)} close, {n(wrong)} wrong on {n(checked)} checked calls
            {few && <span className="text-ink">. {WORDS.fewCalls}</span>}
          </span>
        </span>
        {metric !== "none" && (
          <span className="shrink-0 text-right">
            <Metric e={e} metric={metric} />
          </span>
        )}
      </Link>
    </li>
  );
}

function Metric({ e, metric }: { e: BoardRow; metric: RowMetric }) {
  if (metric === "hit_rate") {
    return (
      <span className="inline-flex flex-col items-end">
        <span className="num text-number font-extrabold text-ink">{Math.round(e.accuracy_rate ?? 0)}%</span>
        <span className="text-small text-muted">right, {WORDS.closeHalf}</span>
      </span>
    );
  }
  if (metric === "avg_return") {
    const v = Math.round(e.avg_return ?? 0);
    return (
      <span className="inline-flex flex-col items-end">
        <span className="num text-number font-extrabold text-ink">
          {v > 0 ? "+" : ""}
          {v}%
        </span>
        <span className="text-small text-muted">average stock move after their calls</span>
      </span>
    );
  }
  return <BeatSp value={e.alpha} calls={e.alpha_calls} />;
}

export function ExpertList({ rows, ranked = true, metric }: { rows: BoardRow[]; ranked?: boolean; metric?: RowMetric }) {
  return (
    <ol className="divide-y divide-line border-b border-line">
      {rows.map((e, i) => (
        <ExpertRow key={e.id} e={e} rank={ranked ? i + 1 : undefined} metric={metric} />
      ))}
    </ol>
  );
}
