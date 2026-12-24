// The one verdict on a forecaster's whole record (backend/services/whole_record.py,
// the same one the old site and the Claude plug-in show): Proven record, Weak record
// or Not proven yet. About the record, never about a stock. Rows and profiles carry
// it as `whole_record` ({record, record_reason}). Nothing is drawn when the API
// sends no verdict. Ink, not green: colour is only for the words Right and Wrong.
import type { WholeRecord } from "@/lib/api";

const LABEL: Record<string, string> = {
  proven: "Proven record",
  weak: "Weak record",
  not_proven: "Not proven yet",
};

// Why a record is not proven, in plain words (old site RecordTag.jsx, mcp shape._REASON_WHY).
const WHY: Record<string, string> = {
  few_checked: "fewer than 30 checked calls",
  few_up_calls: "fewer than 30 calls to rise with a 3-month result",
  short_history: "their calls to rise with a 3-month result span less than a year",
  low_accuracy: "right under half the time",
  behind_sp500: "the stocks they said would rise trailed the S&P 500",
  most_calls_behind: "most of the stocks they said would rise trailed the S&P 500",
  rests_on_few_calls: "their lead over the S&P 500 comes from a few calls",
  videos_rechecking: "most of their calls come from videos we are still re-checking",
};

export function recordOf(block: WholeRecord | null | undefined): string | null {
  const v = block?.record;
  return v && LABEL[v] ? v : null;
}

export function RecordTag({ block, withWhy = false, className = "" }: { block: WholeRecord | null | undefined; withWhy?: boolean; className?: string }) {
  const v = recordOf(block);
  if (!v) return null;
  const why = v !== "proven" && block?.record_reason ? WHY[block.record_reason] : undefined;
  return (
    <span className={className} data-record={v}>
      <span className={v === "proven" ? "font-semibold text-ink" : "text-muted"}>{LABEL[v]}</span>
      {withWhy && why && <span className="text-muted">: {why}</span>}
    </span>
  );
}
