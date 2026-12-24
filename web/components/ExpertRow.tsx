import Link from "next/link";
import type { BoardRow } from "@/lib/api";
import { n, plainReturns } from "@/lib/format";
import { expertHref } from "@/lib/site";
import { Source } from "./Marks";
import { SplitBar } from "./SplitBar";
import { RecordTag, recordOf } from "./RecordTag";
import { isOn } from "@/lib/switches";
import { WORDS } from "@/lib/words";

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
  // The industry where they have the most right calls (the server sorts by that), like the old "Best at".
  const main = isOn("rowIndustry") ? e.sector_strengths?.[0]?.sector : undefined;
  const base = (
    <>
      <Source platform={e.platform} />
      {e.firm ? `, ${e.firm}` : ""}
    </>
  );
  // Desktop has room on the who line; on phones that line is cut short next to
  // the S&P 500 figure, so the industry gets its own line under the counts.
  const rec = recordOf(e.whole_record);
  const who = (
    <>
      {rec && (
        <>
          <RecordTag block={e.whole_record} />.{" "}
        </>
      )}
      {base}
      {main ? `. Most right calls: ${main}` : ""}
    </>
  );
  return (
    <li>
      <Link href={expertHref(e)} className="group flex min-h-tap gap-3 py-4 hover:bg-wash sm:px-2 lg:grid lg:board-cols lg:items-baseline lg:gap-x-4 lg:py-5">
        {rank != null ? <span className="num w-7 shrink-0 pt-0.5 text-small text-muted lg:w-auto lg:text-lead">{rank}</span> : <span className="hidden lg:block" />}
        <span className="min-w-0 flex-1 lg:contents">
          <span className="flex items-baseline justify-between gap-3 lg:block lg:min-w-0">
            <span className="block truncate text-lead font-extrabold text-ink underline-offset-4 group-hover:underline">{e.name}</span>
            <span className="hidden truncate text-small text-muted lg:block">{who}</span>
            {metric !== "none" && <span className="lg:hidden"><MetricValue e={e} metric={metric} /></span>}
          </span>
          {rec && <RecordTag block={e.whole_record} className="block text-small lg:hidden" />}
          <span className="flex items-baseline justify-between gap-3 text-small text-muted lg:hidden">
            <span className="truncate">{base}</span>
            {metric === "alpha" && <MetricBase e={e} />}
          </span>
          {/* The record in counts, the same line on every list, so "% right" is never
              read as a plain share when close calls count half. Phones: one line under
              the name; each count stays whole if it has to wrap. Desktop: real table columns with a head. */}
          {checked > 0 ? (
            <>
              <span className="num mt-1 flex flex-wrap justify-between gap-x-3 text-small text-muted lg:contents">
                <span className="whitespace-nowrap lg:text-right"><b className="font-semibold text-ink lg:text-lead lg:font-extrabold">{n(right)}</b><span className="lg:sr-only"> right</span></span>
                <span className="whitespace-nowrap lg:text-right"><b className="font-semibold text-ink lg:text-lead lg:font-extrabold">{n(close)}</b><span className="lg:sr-only"> close</span></span>
                <span className="whitespace-nowrap lg:text-right"><b className="font-semibold text-ink lg:text-lead lg:font-extrabold">{n(wrong)}</b><span className="lg:sr-only"> wrong</span></span>
                <span className="whitespace-nowrap lg:text-right"><span className="lg:sr-only">of </span><b className="font-semibold text-ink lg:text-lead lg:font-normal">{n(checked)}</b></span>
              </span>
              {isOn("splitBars") && (
                <SplitBar
                  thin
                  decorative
                  className="mt-1.5 lg:hidden"
                  parts={[
                    { label: "Right", value: right, tone: "right" },
                    { label: "Close", value: close, tone: "close" },
                    { label: "Wrong", value: wrong, tone: "wrong" },
                  ]}
                />
              )}
              {few && metric !== "none" && <span className="block text-small text-ink lg:col-start-2">{WORDS.fewCalls}</span>}
            </>
          ) : (
            <span className="hidden lg:col-span-4 lg:block" />
          )}
          {main && <span className="mt-1 block text-small text-muted lg:hidden">Most right calls: {main}</span>}
          {metric !== "none" ? (
            <span className="hidden text-right lg:block">
              <MetricValue e={e} metric={metric} />
              {metric === "alpha" && <span className="block text-small text-muted"><MetricBase e={e} /></span>}
            </span>
          ) : (
            <span className="hidden lg:block" />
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
        : plainOf(e)
          ? signed(Math.round(plainOf(e)!.stock))
        : e.alpha_score != null
          ? signed(Math.round(e.alpha_score))
          : e.alpha == null
            ? "–"
            : signed(Math.round(e.alpha));
  return <span className="num shrink-0 text-number font-extrabold text-ink lg:text-title-wide">{v}</span>;
}

const plainOf = (e: BoardRow) => plainReturns(e.avg_stock_return_13w, e.avg_sp500_return_13w);

function MetricBase({ e }: { e: BoardRow }) {
  if (!e.alpha_calls) return null;
  const p = plainOf(e);
  // The 3-month figure rests on calls to rise (or, on a "down" board, calls to fall).
  const kind = e.alpha_direction === "bearish" ? "down calls" : "up calls";
  const text = p
    ? `S&P 500 ${signed(Math.round(p.sp))}, ${n(e.alpha_calls)} ${kind}`
    : e.alpha_score != null && e.alpha != null
      ? `${signed(Math.round(e.alpha))} average, ${n(e.alpha_calls)} ${kind}`
      : `on ${n(e.alpha_calls)} ${kind}`;
  return <span className="num min-w-0 text-right">{text}</span>;
}

/** What the number at the right of each row means, said once for the whole list. */
export const METRIC_HEAD: Record<RowMetric, string> = {
  alpha: "Average lead per up call over the S&P 500",
  hit_rate: `Right, ${WORDS.closeHalf}`,
  avg_return: "Average move their way, per call",
  none: "",
};

/** Said once under the head of a list that shows the plain moves (the order still follows the weighted lead). */
export const PLAIN_NOTE =
  "Average move of the stocks each forecaster said would rise, 3 months after each call, with the S&P 500 in the same weeks under it. Whoever beat the S&P 500 most is first. Longer records count for more, so a bigger number can sit lower.";

/** Said once under the head of a list sorted by the weighted lead. */
export const WEIGHTED_NOTE =
  "Sorted by this number: their average lead, weighted so more up calls count more. So +35% on a few calls can rank below +29% on many.";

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
  // Plain moves first (Nimrod 2026-12-16: the weighted lead was unclear); the weighting only orders.
  const plain = metric === "alpha" && rows.some((r) => plainOf(r) != null);
  const weighted = !plain && metric === "alpha" && rows.some((r) => r.alpha_score != null);
  const headRight = plain ? "Their stocks, 3 months later" : weighted ? "Weighted lead over the S&P 500" : METRIC_HEAD[metric];
  const shownNote = plain ? PLAIN_NOTE : weighted ? WEIGHTED_NOTE : note;
  return (
    <div className="sm:-mx-2">
      {shownNote && <p className="pb-2 text-small text-muted sm:px-2">{shownNote}</p>}
      {metric !== "none" && (
        <>
          <p className="flex justify-between gap-3 border-b-2 border-ink pb-2 text-small text-muted sm:px-2 lg:hidden">
            <span>{head}</span>
            <span className="text-right">{headRight}</span>
          </p>
          {/* Desktop: the head of a table, one label over each column. */}
          <p aria-hidden="true" className="hidden border-b-2 border-ink pb-2 text-small text-muted sm:px-2 lg:grid lg:board-cols lg:items-end lg:gap-x-4">
            <span />
            <span>{head}</span>
            <span className="text-right">Right</span>
            <span className="text-right">Close</span>
            <span className="text-right">Wrong</span>
            <span className="text-right">Checked</span>
            <span className="text-right">{headRight}</span>
          </p>
        </>
      )}
      <ol aria-label={metric !== "none" ? `Forecasters, number shown: ${headRight}` : "Forecasters"} className="divide-y divide-line border-b border-line">
        {rows.map((e, i) => (
          <ExpertRow key={e.id} e={e} rank={ranked ? i + 1 : undefined} metric={metric} basis={basis} />
        ))}
      </ol>
    </div>
  );
}
