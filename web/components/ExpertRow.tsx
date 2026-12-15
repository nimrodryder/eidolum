import Link from "next/link";
import type { BoardRow } from "@/lib/api";
import { n } from "@/lib/format";
import { expertHref } from "@/lib/site";
import { WORDS, sourceLabel } from "@/lib/words";

export type RowMetric = "alpha" | "hit_rate" | "avg_return" | "none";

/** Fewest checked calls before a percentage is treated as a record (Nimrod, 2026-12-11). */
export const MIN_RECORD = 30;

/**
 * One forecaster in a list: a line of the register, not a league-table card.
 * Rank in the margin; name and the one number on the first line; who they are
 * and the record in counts below. What the number means is said once, in the
 * list head, and how many calls it rests on sits right under it.
 */
export function ExpertRow({ e, rank, metric = "alpha", basis = "" }: { e: BoardRow; rank?: number; metric?: RowMetric; basis?: string }) {
  const right = e.hits ?? e.correct_predictions ?? 0;
  const close = e.nears ?? 0;
  const checked = e.scored_count ?? e.total_predictions ?? 0;
  const wrong = e.misses ?? Math.max(0, checked - right - close);
  const few = checked < MIN_RECORD;
  const who = [sourceLabel(e.platform), e.firm].filter(Boolean).join(", ");
  return (
    <li>
      <Link href={expertHref(e)} className="group flex min-h-tap gap-3 py-3 hover:bg-wash sm:px-2">
        {rank != null && <span className="num w-7 shrink-0 pt-0.5 text-small text-muted">{rank}</span>}
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline justify-between gap-3">
            <span className="truncate text-body font-extrabold text-ink underline-offset-4 group-hover:underline">{e.name}</span>
            {metric !== "none" && <MetricValue e={e} metric={metric} />}
          </span>
          <span className="flex items-baseline justify-between gap-3 text-small text-muted">
            <span className="truncate">{who}</span>
            {metric !== "none" && <MetricBase e={e} metric={metric} checked={checked} basis={basis} />}
          </span>
          {/* One basis per row: the S&P figure rests on up calls only, so the all-calls
              tally stays on the person's page instead of sitting under it. */}
          {metric === "alpha" && checked > 0 && e.accuracy_rate != null && (
            <span className="num block text-small text-muted">
              {Math.round(e.accuracy_rate)}% right on {n(checked)} checked calls
            </span>
          )}
          {metric !== "alpha" && (
            <span className="num block text-small text-muted">
              {n(right)} right, {n(close)} close, {n(wrong)} wrong of {n(checked)} checked
              {few && metric !== "none" && <span className="text-ink">. {WORDS.fewCalls}</span>}
            </span>
          )}
        </span>
      </Link>
    </li>
  );
}

const signed = (v: number) => `${v > 0 ? "+" : ""}${v}%`;

function MetricValue({ e, metric }: { e: BoardRow; metric: RowMetric }) {
  const v =
    metric === "hit_rate"
      ? `${Math.round(e.accuracy_rate ?? 0)}%`
      : metric === "avg_return"
        ? signed(Math.round(e.avg_return ?? 0))
        : e.alpha_score != null
          ? signed(Math.round(e.alpha_score))
          : e.alpha == null
            ? "–"
            : signed(Math.round(e.alpha));
  return <span className="num shrink-0 text-number font-extrabold text-ink">{v}</span>;
}

function MetricBase({ e, metric, checked, basis }: { e: BoardRow; metric: RowMetric; checked: number; basis: string }) {
  const text =
    metric === "alpha" && e.alpha_calls
      ? e.alpha_score != null && e.alpha != null
        ? `${signed(Math.round(e.alpha))} average, ${n(e.alpha_calls)} up calls`
        : `on ${n(e.alpha_calls)} up calls`
      : `on ${n(checked)} calls${basis}`;
  return <span className="num shrink-0">{text}</span>;
}

/** What the number at the right of each row means, said once for the whole list. */
export const METRIC_HEAD: Record<RowMetric, string> = {
  alpha: "Average up call vs the S&P 500",
  hit_rate: `Right, ${WORDS.closeHalf}`,
  avg_return: "Average move their way, per call",
  none: "",
};

/** Said once under the head of a list sorted by the weighted lead. */
export const WEIGHTED_NOTE = "Sorted by this number: their average lead, weighted by how many up calls it rests on.";

export function ExpertList({
  rows,
  ranked = true,
  metric = "alpha",
  head = "Forecaster",
  note,
  basis = "",
}: {
  rows: BoardRow[];
  ranked?: boolean;
  metric?: RowMetric;
  /** Left side of the list head, e.g. "19 ranked". */
  head?: string;
  /** One short line under the head, e.g. how the order is set. */
  note?: string;
  /** Added to "on N calls", e.g. " in 30 days". */
  basis?: string;
}) {
  // The server sends the number it sorts by; show it, so the order can be checked on the page.
  const weighted = metric === "alpha" && rows.some((r) => r.alpha_score != null);
  const headRight = weighted ? "Weighted lead over the S&P 500" : METRIC_HEAD[metric];
  const shownNote = weighted ? WEIGHTED_NOTE : note;
  return (
    <div>
      {shownNote && <p className="pb-2 text-small text-muted sm:px-2">{shownNote}</p>}
      {metric !== "none" && (
        <p className="flex justify-between gap-3 border-b-2 border-ink pb-2 text-small text-muted sm:px-2">
          <span>{head}</span>
          <span className="text-right">{headRight}</span>
        </p>
      )}
      <ol aria-label={metric !== "none" ? `Forecasters, number shown: ${headRight}` : "Forecasters"} className="divide-y divide-line border-b border-line">
        {rows.map((e, i) => (
          <ExpertRow key={e.id} e={e} rank={ranked ? i + 1 : undefined} metric={metric} basis={basis} />
        ))}
      </ol>
    </div>
  );
}
