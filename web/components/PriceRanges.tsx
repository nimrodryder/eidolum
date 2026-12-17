import { type ChartCall, PriceChart } from "./PriceChart";

// The price chart with a choice of time span: 1 month, 6 months, 1 year, everything
// we have (the old stock page had 1M / 3M / 6M / 1Y / ALL). No JavaScript: one
// radio button per span, and CSS shows the chart whose button is checked, so the
// page stays a cached server page. Each span is cut from one price series the API
// sends; a span with the same days as a shorter one is left out.

type Price = { date: string; close: number };

const SPANS = [
  { key: "1m", label: "1 month", long: "the last month", months: 1 },
  { key: "6m", label: "6 months", long: "the last 6 months", months: 6 },
  { key: "1y", label: "1 year", long: "the last year", months: 12 },
  { key: "all", label: "All", long: "every day we have", months: 0 },
] as const;

// Tailwind only sees whole class names, so each position has its own written out.
const INPUT = ["peer/s0", "peer/s1", "peer/s2", "peer/s3"];
const LABEL_ON = [
  "peer-checked/s0:border-ink peer-checked/s0:bg-ink peer-checked/s0:text-page peer-focus-visible/s0:outline-2 peer-focus-visible/s0:outline-offset-2 peer-focus-visible/s0:outline-ink",
  "peer-checked/s1:border-ink peer-checked/s1:bg-ink peer-checked/s1:text-page peer-focus-visible/s1:outline-2 peer-focus-visible/s1:outline-offset-2 peer-focus-visible/s1:outline-ink",
  "peer-checked/s2:border-ink peer-checked/s2:bg-ink peer-checked/s2:text-page peer-focus-visible/s2:outline-2 peer-focus-visible/s2:outline-offset-2 peer-focus-visible/s2:outline-ink",
  "peer-checked/s3:border-ink peer-checked/s3:bg-ink peer-checked/s3:text-page peer-focus-visible/s3:outline-2 peer-focus-visible/s3:outline-offset-2 peer-focus-visible/s3:outline-ink",
];
const CHART_ON = ["peer-checked/s0:block", "peer-checked/s1:block", "peer-checked/s2:block", "peer-checked/s3:block"];

function since(prices: Price[], months: number): Price[] {
  if (!months) return prices;
  const last = new Date(`${prices[prices.length - 1].date}T00:00:00Z`);
  last.setUTCMonth(last.getUTCMonth() - months);
  const from = last.toISOString().slice(0, 10);
  return prices.filter((p) => p.date >= from);
}

export function PriceRanges({ ticker, prices, calls }: { ticker: string; prices: Price[]; calls: ChartCall[] }) {
  const spans = SPANS.map((s) => ({ ...s, data: since(prices, s.months) }))
    .filter((s) => s.data.length > 1)
    // Two spans with the same days: keep the shorter name (a stock with one year of prices shows "1 year", not "All").
    .filter((s, i, all) => i === 0 || s.data.length !== all[i - 1].data.length);
  if (spans.length === 0) return null;
  // Open on one year, as before; a younger stock opens on all it has.
  const start = Math.max(0, spans.findIndex((s) => s.key === "1y") >= 0 ? spans.findIndex((s) => s.key === "1y") : spans.length - 1);
  const name = `span-${ticker}`;
  return (
    <div>
      {/* Inputs and their labels first, then the charts: each chart is a later sibling of its input. */}
      <p className="sr-only">Choose how much time the {ticker} price chart shows:</p>
      <div className="flex flex-wrap items-start gap-2">
        {spans.map((s, i) => (
          <SpanButton key={s.key} id={`${name}-${s.key}`} name={name} i={i} checked={i === start} label={s.label} />
        ))}
        {spans.map((s, i) => (
          <div key={s.key} className={`hidden w-full pt-3 ${CHART_ON[i]}`}>
            <PriceChart
              prices={s.data}
              label={`${ticker} closing price over ${s.long}${calls.length ? ", with a mark where each of the newest checked calls was made" : ""}`}
              calls={calls}
            />
          </div>
        ))}
      </div>
    </div>
  );
}

function SpanButton({ id, name, i, checked, label }: { id: string; name: string; i: number; checked: boolean; label: string }) {
  return (
    <>
      <input type="radio" id={id} name={name} defaultChecked={checked} className={`${INPUT[i]} sr-only`} />
      <label
        htmlFor={id}
        className={`inline-flex min-h-tap min-w-tap cursor-pointer items-center justify-center rounded-control border-2 border-line px-3 text-small font-semibold text-ink hover:border-ink ${LABEL_ON[i]}`}
      >
        {label}
      </label>
    </>
  );
}
