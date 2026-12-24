// The one verdict on a forecaster's whole record (backend/services/
// whole_record.py, the same one the Claude plug-in shows): Proven record,
// Weak record or Not proven yet. About the record, never about a stock.
// Rows and profiles carry it as `whole_record` ({record, record_reason}).
// Nothing is drawn when the API sends no verdict.

const LABEL = {
  proven: '\u2713 Proven record',
  weak: 'Weak record',
  not_proven: 'Not proven yet',
};

// Why a record is not proven, in plain words (mcp shape._REASON_WHY).
const WHY = {
  few_checked: 'fewer than 30 checked calls',
  few_up_calls: 'fewer than 30 calls to rise with a 3-month result',
  short_history: 'their calls to rise with a 3-month result span less than a year',
  low_accuracy: 'right under half the time',
  behind_sp500: 'the stocks they said would rise trailed the S&P 500',
  most_calls_behind: 'most of the stocks they said would rise trailed the S&P 500',
  rests_on_few_calls: 'their lead over the S&P 500 comes from a few calls',
  videos_rechecking: 'most of their calls come from videos we are still re-checking',
};

export function recordOf(block) {
  const v = block && block.record;
  return LABEL[v] ? v : null;
}

export default function RecordTag({ block, withWhy = false, className = '' }) {
  const v = recordOf(block);
  if (!v) return null;
  const tone = v === 'proven'
    ? 'text-positive border-positive/30 bg-positive/10'
    : 'text-text-secondary border-border';
  const why = v !== 'proven' ? WHY[block.record_reason] : null;
  return (
    <span className={`inline-flex items-center gap-1.5 flex-wrap ${className}`}>
      <span className={`inline-flex items-center whitespace-nowrap px-1.5 py-0.5 rounded border text-[11px] font-medium leading-none ${tone}`}
        data-testid="record-tag" data-record={v}>
        {LABEL[v]}
      </span>
      {withWhy && why && <span className="text-xs text-muted">{why}</span>}
    </span>
  );
}
