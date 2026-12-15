import Link from "next/link";
import type { Call } from "@/lib/api";
import { company, day } from "@/lib/format";
import { proofLink } from "@/lib/proof";
import { OLD_SITE, stockHref } from "@/lib/site";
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
            <Link href={stockHref(c.ticker)} className="inline-flex min-h-tap min-w-0 items-center truncate text-body text-ink">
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

/** A list of entries, under a 2 px rule from the section heading. */
export function CallList({ children }: { children: React.ReactNode }) {
  return <ul className="divide-y divide-line border-b border-line">{children}</ul>;
}
