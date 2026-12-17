import Link from "next/link";
import type { Call } from "@/lib/api";
import { company, day } from "@/lib/format";
import { proofLink } from "@/lib/proof";
import { TickerLogo } from "./TickerLogo";
import { OLD_SITE, stockHref } from "@/lib/site";
import { isOn } from "@/lib/switches";
import { WORDS, dirKey } from "@/lib/words";
import { OlderTag } from "./Links";
import { Move, Outcome, Said } from "./Marks";

/**
 * One call, set as an entry in a register (DESIGN.md > Components > Entry):
 * the date in the margin; then who or which stock, what they said, what the
 * stock did, the result word, a link to where they said it, and "Sealed" only
 * when the sealed record (since 2026-12-09) holds this call.
 */
export function CallRow({
  c,
  lock,
  who,
  showStock = false,
}: {
  c: Call;
  lock?: "locked" | "corrected";
  who?: { name: string; href: string };
  /** With `who`: also name the stock ("Said Up on NVDA"). */
  showStock?: boolean;
}) {
  const proof = proofLink(c);
  // The API stores actual_return in the call's own frame: a winning "down" call is
  // positive. The reader needs what the STOCK did, so a down call's value is flipped.
  // (backend/jobs/evaluator.py: signed_return = -raw_move for bearish.)
  const move = c.actual_return == null ? null : dirKey(c.direction) === "down" ? -c.actual_return : c.actual_return;
  // Price on the check day, worked out from the price that day and the move. Only when
  // the move is well inside the server's caps (50% is the smallest), so it is never a clipped value.
  const checkPrice = move != null && c.entry_price && Math.abs(move) < 50 ? c.entry_price * (1 + move / 100) : null;
  const open = !c.outcome || c.outcome === "pending";
  if (isOn("docketEntries")) return <DocketRow c={c} lock={lock} who={who} showStock={showStock} move={move} checkPrice={checkPrice} open={open} />;
  return (
    <li className="entry py-2.5">
      <time dateTime={c.prediction_date?.slice(0, 10)} className="num pt-3.5 text-small text-muted">
        {day(c.prediction_date)}
      </time>
      <div className="min-w-0">
        <div className="flex items-center justify-between gap-4">
          {who ? (
            <Link href={who.href} className="inline-flex min-h-tap min-w-0 items-center truncate text-body font-extrabold text-ink underline-offset-4 hover:underline">
              {who.name}
            </Link>
          ) : (
            <Link href={stockHref(c.ticker)} className="inline-flex min-h-tap min-w-0 items-center gap-2 truncate text-body text-ink">
              <TickerLogo ticker={c.ticker} />
              <span translate="no" className="font-extrabold underline decoration-1 underline-offset-4 hover:decoration-2">{c.ticker}</span>
              {c.company_name && <span className="ml-2 text-muted">{company(c.company_name)}</span>}
            </Link>
          )}
          <span className="shrink-0">
            <Outcome outcome={c.outcome} />
          </span>
        </div>
        <p className="mt-0.5 text-body text-ink">
          Said <Said direction={c.direction} />
          {who && showStock && (
            <>
              {" "}on{" "}
              <Link href={stockHref(c.ticker)} className="font-semibold underline underline-offset-4 hover:decoration-2">
                <span translate="no">{c.ticker}</span>
              </Link>
              {c.company_name ? <span className="text-muted">, {company(c.company_name)}</span> : null}
            </>
          )}
        </p>
        {(c.entry_price || c.target_price) && (
          <p className="num text-small text-muted">
            {c.entry_price ? `Price that day $${c.entry_price.toFixed(2)}.` : null}
            {c.entry_price && c.target_price ? " " : null}
            {c.target_price ? `Target $${c.target_price.toFixed(2)}.` : null}
          </p>
        )}
        <p className="text-small text-muted">
          {open ? (
            c.evaluation_date ? (
              `We check it on ${day(c.evaluation_date)}.`
            ) : (
              "Not checked yet."
            )
          ) : (
            <>
              {move != null && (
                <>
                  Then the stock moved <Move value={move} />
                  {checkPrice != null && <>, to about <span className="num text-ink">${checkPrice.toFixed(2)}</span></>}.{" "}
                </>
              )}
              {c.evaluation_date ? `Checked ${day(c.evaluation_date)}.` : "Checked."}
            </>
          )}
        </p>
        {(proof || lock) && (
          <p className="flex flex-wrap gap-x-5 text-small">
            {proof && (
              <a
                href={proof.href}
                rel="nofollow noopener"
                target="_blank"
                className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2"
              >
                {proof.label}
                <span className="sr-only"> (opens in a new tab)</span>
              </a>
            )}
            {lock === "locked" && (
              <a
                href={`${OLD_SITE}/record`}
                title="Timestamped in public when we recorded it, so a later change would show."
                className="inline-flex min-h-tap items-center text-muted underline decoration-dotted underline-offset-4 hover:text-ink"
              >
                {WORDS.sealed}
                <span className="sr-only">: what this means</span>
                <OlderTag />
              </a>
            )}
            {lock === "corrected" && (
              <a href={`${OLD_SITE}/record#fixes`} className="inline-block min-h-tap py-2.5 text-ink underline underline-offset-4" title="This call was corrected after it was sealed. The correction is listed.">
                {WORDS.corrected}, see the correction
                <OlderTag />
              </a>
            )}
          </p>
        )}
      </div>
    </li>
  );
}

const money = (v: number | null | undefined) => (v ? `$${v.toFixed(2)}` : "–");
/** Field value: whole dollars from $10 up, so four fields fit a phone row without cutting. */
const short = (v: number | null | undefined) =>
  v ? (v >= 10 ? `$${Math.round(v).toLocaleString("en-US")}` : `$${v.toFixed(2)}`) : "–";

/** The person's own words, short. Only verbatim quotes: analyst ratings have none. */
function quoteOf(c: Call): string | null {
  const q = c.source_verbatim_quote?.replace(/\s+/g, " ").trim();
  if (!q || q.length < 12) return null;
  return q.length > 180 ? `${q.slice(0, 177).replace(/\s+\S*$/, "")}…` : q;
}

/**
 * The register line: who or which stock and the result word on top; then the same
 * four fields in the same places on every entry (said, from, target, moved or
 * check day), like a stat line; their own words when we have them; then when it
 * was checked and where they said it.
 */
function DocketRow({
  c,
  lock,
  who,
  showStock,
  move,
  checkPrice,
  open,
}: {
  c: Call;
  lock?: "locked" | "corrected";
  who?: { name: string; href: string };
  showStock: boolean;
  move: number | null;
  checkPrice: number | null;
  open: boolean;
}) {
  const proof = proofLink(c);
  const quote = quoteOf(c);
  const fields: [string, React.ReactNode][] = [
    ["Said", <Said key="s" direction={c.direction} />],
    ["From", short(c.entry_price)],
    ["Target", short(c.target_price)],
    ...(open ? [] : [["Moved", move == null ? "–" : <Move key="m" value={move} />] as [string, React.ReactNode]]),
  ];
  // Big prices (a $46,867 coin, a $7,000 share) do not fit four columns on a phone: two rows then.
  const wide = [c.entry_price, c.target_price].some((v) => v != null && v >= 10000);
  const checkedLine = (
    <span>
      {open ? (c.evaluation_date ? `We check it on ${day(c.evaluation_date)}` : "Not checked yet") : c.evaluation_date ? `Checked ${day(c.evaluation_date)}` : "Checked"}
      {!open && checkPrice != null && <>, at about {short(checkPrice)}</>}
    </span>
  );
  return (
    <li className="entry entry-wide py-5 lg:py-6">
      <time dateTime={c.prediction_date?.slice(0, 10)} className="num pt-2.5 text-small text-muted lg:pt-1.5">
        {day(c.prediction_date)}
      </time>
      <div className="min-w-0">
        <div className="flex items-center justify-between gap-4">
          <span className="flex min-w-0 flex-wrap items-baseline gap-x-3">
            {who && (
              <Link href={who.href} className="inline-flex min-h-tap min-w-0 items-center text-lead font-extrabold text-ink underline-offset-4 [overflow-wrap:anywhere] hover:underline lg:min-h-0">
                {who.name}
              </Link>
            )}
            {(!who || showStock) && (
              <Link href={stockHref(c.ticker)} className="inline-flex min-h-tap min-w-0 items-center gap-2 truncate text-lead text-ink underline-offset-4 hover:underline lg:min-h-0">
                <TickerLogo ticker={c.ticker} />
                <span translate="no" className={who ? "font-semibold" : "font-extrabold"}>{c.ticker}</span>
                {c.company_name && !who && <span className="truncate text-body text-muted">{company(c.company_name)}</span>}
              </Link>
            )}
          </span>
          {/* Phones: the verdict at the right of the first line. Desktop: its own column. */}
          <span className="shrink-0 lg:sr-only">
            <Outcome outcome={c.outcome} big />
          </span>
        </div>
        {quote && (
          <blockquote className="mt-3 max-w-text border-l-2 border-ink pl-4 text-quote text-ink lg:text-quote-wide">
            <p>&ldquo;{quote}&rdquo;</p>
          </blockquote>
        )}
        <dl className={`num grid max-w-text gap-x-3 text-body ${wide ? "grid-cols-2 gap-y-2 sm:grid-cols-4" : "grid-cols-4"} ${quote ? "mt-4" : "mt-2"}`}>
          {fields.map(([label, value]) => (
            <div key={label} className="min-w-0">
              <dt className="text-small text-muted">{label}</dt>
              <dd className="font-semibold text-ink">{value}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-2 flex flex-wrap items-center gap-x-5 text-small text-muted">
          <span className="lg:sr-only">{checkedLine}</span>
          {proof && (
            <a href={proof.href} rel="nofollow noopener" target="_blank" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
              {proof.label}
              <span className="sr-only"> (opens in a new tab)</span>
            </a>
          )}
          {lock === "locked" && (
            <a
              href={`${OLD_SITE}/record`}
              title="Timestamped in public when we recorded it, so a later change would show."
              className="inline-flex min-h-tap items-center gap-1 text-muted underline decoration-dotted underline-offset-4 hover:text-ink"
            >
              {WORDS.sealed}
              <span className="sr-only">: what this means</span>
              <OlderTag />
            </a>
          )}
          {lock === "corrected" && (
            <a href={`${OLD_SITE}/record#fixes`} className="inline-block min-h-tap py-2.5 text-ink underline underline-offset-4" title="This call was corrected after it was sealed. The correction is listed.">
              {WORDS.corrected}, see the correction
              <OlderTag />
            </a>
          )}
        </p>
      </div>
      {/* Desktop: the verdict column, with when it was checked under it. Hidden from
          screen readers: the phone copy above carries the same words. */}
      <div aria-hidden="true" className="hidden text-right lg:block">
        <Outcome outcome={c.outcome} big />
        <p className="num mt-2 text-small text-muted">{checkedLine}</p>
      </div>
    </li>
  );
}

/** A list of entries, under a 2 px rule from the section heading. */
export function CallList({ children }: { children: React.ReactNode }) {
  return <ul className="divide-y divide-line border-b border-line">{children}</ul>;
}
