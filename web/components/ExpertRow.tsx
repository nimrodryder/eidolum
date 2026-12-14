import Link from "next/link";
import type { BoardRow } from "@/lib/api";
import { n } from "@/lib/format";
import { expertHref } from "@/lib/site";
import { WORDS } from "@/lib/words";
import { BeatSp, Source } from "./Marks";

export type RowMetric = "alpha" | "hit_rate" | "avg_return";

/**
 * One expert in a list. The whole row is one link (big tap target).
 * Main number: how far their calls beat the S&P 500 (or the chosen metric),
 * with "Right on N of M" in gray so the reader sees what it rests on.
 */
export function ExpertRow({ e, rank, metric = "alpha" }: { e: BoardRow; rank?: number; metric?: RowMetric }) {
  const right = e.correct_predictions ?? e.hits ?? 0;
  const close = e.nears ?? 0;
  const checked = e.scored_count ?? e.total_predictions ?? 0;
  const few = checked < 30;
  return (
    <li>
      <Link href={expertHref(e)} className="group flex min-h-tap items-center gap-4 py-3.5 hover:bg-wash sm:px-2">
        {rank != null && <span className="num w-7 shrink-0 text-right text-body text-muted">{rank}</span>}
        <span className="min-w-0 flex-1">
          <span className="block truncate text-lead font-semibold text-ink group-hover:underline group-hover:decoration-brand group-hover:underline-offset-4">
            {e.name}
          </span>
          <span className="mt-0.5 block text-small text-muted">
            <Source platform={e.platform} />
            {e.firm ? `, ${e.firm}` : ""}
          </span>
          <span className="block text-small text-muted">
            Right on <span className="num">{n(right)}</span> of <span className="num">{n(checked)}</span> checked calls
            {metric === "hit_rate" && close > 0 && (
              <>
                , close on <span className="num">{n(close)}</span> ({WORDS.closeHalf})
              </>
            )}
            {few && <span className="text-ink">. {WORDS.fewCalls}</span>}
          </span>
        </span>
        <span className="shrink-0 text-right">
          <Metric e={e} metric={metric} />
        </span>
      </Link>
    </li>
  );
}

function Metric({ e, metric }: { e: BoardRow; metric: RowMetric }) {
  if (metric === "hit_rate") {
    return (
      <span className="inline-flex flex-col items-end">
        <span className="num text-number font-semibold text-ink">{Math.round(e.accuracy_rate ?? 0)}%</span>
        <span className="text-small text-muted">right</span>
      </span>
    );
  }
  if (metric === "avg_return") {
    const v = Math.round(e.avg_return ?? 0);
    return (
      <span className="inline-flex flex-col items-end">
        <span className={`num text-number font-semibold ${v >= 0 ? "text-up" : "text-down"}`}>
          {v > 0 ? "+" : ""}
          {v}%
        </span>
        <span className="text-small text-muted">gain per call</span>
      </span>
    );
  }
  return <BeatSp value={e.alpha} />;
}

export function ExpertList({ rows, ranked = true, metric }: { rows: BoardRow[]; ranked?: boolean; metric?: RowMetric }) {
  return (
    <ol className="divide-y divide-line border-y border-line">
      {rows.map((e, i) => (
        <ExpertRow key={e.id} e={e} rank={ranked ? i + 1 : undefined} metric={metric} />
      ))}
    </ol>
  );
}
