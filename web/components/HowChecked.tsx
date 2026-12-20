import Link from "next/link";
import { OLD_SITE } from "@/lib/site";
import { isOn } from "@/lib/switches";
import { OlderTag } from "./Links";

/**
 * The checking rules, folded, right next to the numbers they explain.
 * Wording follows the live "How calls are checked" page (frontend/src/pages/HowItWorks.jsx).
 */
export function HowChecked({ open = false, lead }: { open?: boolean; lead?: React.ReactNode }) {
  if (!isOn("methodHelp")) return null;
  return (
    <details className="group mt-4 border-y border-line" open={open}>
      <summary className="flex min-h-tap cursor-pointer list-none items-center justify-between gap-3 text-body font-semibold text-ink [&::-webkit-details-marker]:hidden">
        How these numbers are worked out
        <span aria-hidden="true" className="group-open:rotate-180">
          ▾
        </span>
      </summary>
      {lead && <p className="pb-3 text-small text-ink">{lead}</p>}
      <dl className="pb-4 text-small text-ink">
        <dt className="font-semibold">Right</dt>
        <dd className="text-muted">The stock reached the price they named, or came very close. Counts as 1.</dd>
        <dt className="mt-2 font-semibold">Close</dt>
        <dd className="text-muted">It moved their way, but not far enough. Counts as half.</dd>
        <dt className="mt-2 font-semibold">Wrong</dt>
        <dd className="text-muted">It went the other way or barely moved. Counts as 0.</dd>
        <dt className="mt-2 font-semibold">When a call is checked</dt>
        <dd className="text-muted">
          When its time is up. Longer calls get more room: a 1-week call must land within 3%, a 1-year call within 10%.
        </dd>
        <dt className="mt-2 font-semibold">Sealed</dt>
        <dd className="text-muted">
          Each call is sealed with a public timestamp, so a later change to it would show. Sealing began on Dec 9,
          2026: calls made before then were sealed on that day or later, and the line under each call says when it was sealed. A call
          we had to change says &ldquo;Corrected&rdquo; and links to what changed.{" "}
          {isOn("sealedRecord") ? (
            <Link href="/record" className="inline-block min-h-tap py-2.5 font-semibold text-ink underline underline-offset-4 hover:decoration-2">
              The sealed record and its corrections
            </Link>
          ) : (
            <a href={`${OLD_SITE}/record`} className="inline-block min-h-tap py-2.5 font-semibold text-ink underline underline-offset-4 hover:decoration-2">
              The sealed record and every correction<OlderTag />
            </a>
          )}
        </dd>
        <dt className="mt-2 font-semibold">% right</dt>
        <dd className="text-muted">Right calls plus half the close calls, divided by all checked calls.</dd>
        <dt className="mt-2 font-semibold">vs the S&amp;P 500</dt>
        <dd className="text-muted">
          For each up call: what the stock did in the 13 weeks after it, and what the S&amp;P 500 did in the same 13 weeks.
          Both are averaged over their calls of the last 2 years and shown side by side.
        </dd>
        <dt className="mt-2 font-semibold">The order of the lists</dt>
        <dd className="text-muted">
          By how far their stocks beat the S&amp;P 500, with longer records counting for more: the lead × up calls ÷ (up
          calls + 20). On 20 calls half the lead counts, on 60 three quarters, on 180 nine tenths. So a lucky run on a few
          calls cannot top a long record. This weighted figure only sets the order and is not shown.
        </dd>
      </dl>
      <p className="pb-4 text-small">
        <a href={`${OLD_SITE}/how-it-works`} className="inline-block min-h-tap py-2.5 font-semibold text-ink underline underline-offset-4 hover:decoration-2">
          The full method, with every call length<OlderTag />
        </a>
      </p>
    </details>
  );
}
