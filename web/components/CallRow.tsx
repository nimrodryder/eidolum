import Link from "next/link";
import type { Call } from "@/lib/api";
import { day } from "@/lib/format";
import { proofLink } from "@/lib/proof";
import { stockHref } from "@/lib/site";
import { Outcome, Said } from "./Marks";

/**
 * One call: the stock, what they said and when, the price that day, how it turned
 * out, a link to where they said it, and the locked-record tag.
 */
export function CallRow({
  c,
  lock,
  who,
}: {
  c: Call;
  lock?: "locked" | "corrected";
  who?: { name: string; href: string };
}) {
  const proof = proofLink(c);
  const open = !c.outcome || c.outcome === "pending";
  return (
    <li className="py-3.5">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          {who ? (
            <Link href={who.href} className="inline-flex min-h-tap items-center text-lead font-semibold text-ink hover:underline hover:decoration-brand hover:underline-offset-4">
              {who.name}
            </Link>
          ) : (
            <Link href={stockHref(c.ticker)} className="inline-flex min-h-tap items-center text-lead font-semibold text-ink hover:underline hover:decoration-brand hover:underline-offset-4">
              {c.ticker}
              {c.company_name && <span className="ml-2 text-body font-normal text-muted">{c.company_name}</span>}
            </Link>
          )}
          <p className="text-small text-muted">
            Said <Said direction={c.direction} /> on {day(c.prediction_date)}
            {c.entry_price ? <>. Price then ${c.entry_price.toFixed(2)}</> : null}
            {c.target_price ? <>. Target ${c.target_price.toFixed(2)}</> : null}
          </p>
          <p className="text-small text-muted">
            {open
              ? c.evaluation_date
                ? `We check it on ${day(c.evaluation_date)}`
                : "Not checked yet"
              : c.evaluation_date
                ? `Checked ${day(c.evaluation_date)}`
                : "Checked"}
            {!open && c.actual_return != null && (
              <>
                {". "}Stock moved{" "}
                <span className={`num font-semibold ${c.actual_return >= 0 ? "text-up" : "text-down"}`}>
                  {c.actual_return >= 0 ? "+" : ""}
                  {Math.round(c.actual_return)}%
                </span>
              </>
            )}
          </p>
        </div>
        <div className="shrink-0 pt-1 text-right">
          <Outcome outcome={c.outcome} />
        </div>
      </div>
      {(proof || lock) && (
        <p className="mt-1 flex flex-wrap gap-x-4 text-small">
          {proof && (
            <a
              href={proof.href}
              rel="nofollow noopener"
              target="_blank"
              className="inline-flex min-h-tap items-center font-semibold text-ink underline decoration-line underline-offset-4 hover:decoration-brand sm:min-h-0"
            >
              {proof.label}
            </a>
          )}
          {lock === "locked" && (
            <a href="/record" className="inline-flex min-h-tap items-center text-muted underline decoration-line underline-offset-4 sm:min-h-0" title="This call has not changed since we saved it.">
              Locked
            </a>
          )}
          {lock === "corrected" && (
            <a href="/record#fixes" className="inline-flex min-h-tap items-center text-down underline decoration-line underline-offset-4 sm:min-h-0" title="We fixed this call after locking it.">
              Fixed after locking
            </a>
          )}
        </p>
      )}
    </li>
  );
}
