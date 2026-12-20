import { getFreshness } from "@/lib/api";
import { shortDay } from "@/lib/format";
import { OLD_SITE } from "@/lib/site";
import { isOn } from "@/lib/switches";
import { WORDS } from "@/lib/words";

const SOURCES: [string, string][] = [
  ["wallst", "Wall St"],
  ["youtube", "YouTube"],
  ["x", "X"],
];

const checkedFmt = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
  timeZone: "UTC",
});

// Every page ends with: not advice, when results were last checked, how to reach a person.
export async function SiteFooter() {
  const f = await getFreshness().catch(() => null);
  const checked = f?.last_checked_at ? Date.parse(f.last_checked_at.endsWith("Z") ? f.last_checked_at : `${f.last_checked_at}Z`) : NaN;
  const newest = SOURCES.map(([k, label]) => {
    const d = f?.freshness?.[k]?.latest_call_date;
    return d ? `${label} ${shortDay(d)}` : null;
  }).filter(Boolean);

  return (
    <footer className="mt-16 border-t-2 border-ink bg-wash pb-20 sm:pb-0">
      <div className="mx-auto max-w-page px-4 py-8 sm:px-6 lg:px-8">
        <p className="max-w-note text-small text-ink">{WORDS.notAdvice}</p>
        {(Number.isFinite(checked) || newest.length > 0) && (
          <p className="mt-3 max-w-note text-small text-muted">
            {Number.isFinite(checked) && <>Results last checked {checkedFmt.format(checked)} UTC. </>}
            {f?.scored?.scored ? <>{f.scored.scored.toLocaleString("en-US")} calls checked in the last 7 days. </> : null}
            {newest.length > 0 && <>Newest calls: {newest.join(", ")}.</>}
          </p>
        )}
        <p className="mt-5 text-small text-muted">These pages are still on the older Eidolum site while pages move over:</p>
        <ul className="flex flex-wrap gap-x-5 text-small">
          {[
            ["/about", "Who we are"],
            ["/how-it-works", "How calls are checked"],
            ...(isOn("sealedRecord") ? [] : [["/record", "Sealed record and corrections"]]),
            ["/terms", "Terms"],
            ["/privacy", "Privacy"],
          ].map(([href, label]) => (
            <li key={href}>
              <a href={`${OLD_SITE}${href}`} className="inline-flex min-h-tap min-w-tap items-center text-ink underline underline-offset-4 hover:decoration-2">
                {label}
              </a>
            </li>
          ))}
        </ul>
        {isOn("sealedRecord") && (
          <p className="mt-3 text-small text-ink">
            <a href="/record" className="inline-flex min-h-tap items-center text-ink underline underline-offset-4 hover:decoration-2">
              Sealed since December 2026: the record and its corrections
            </a>
          </p>
        )}
        <p className="mt-3 text-small text-ink">
          <a href="/claude" className="inline-flex min-h-tap items-center text-ink underline underline-offset-4 hover:decoration-2">
            Use Eidolum inside Claude
          </a>
        </p>
        {isOn("agentsPage") && (
          <p className="mt-3 text-small text-ink">
            <a href="/agents" className="inline-flex min-h-tap items-center text-ink underline underline-offset-4 hover:decoration-2">
              Eidolum for AI agents
            </a>
          </p>
        )}
        <p className="mt-2 text-small text-muted">
          Built by{" "}
          <a href="https://nimrodryder.com" className="inline-flex min-h-tap items-center text-ink underline underline-offset-4 hover:decoration-2">
            Nimrod Ryder
          </a>
          .{" "}
          <a href="mailto:nimrodryder@gmail.com" className="inline-flex min-h-tap items-center text-ink underline underline-offset-4 hover:decoration-2">
            Contact
          </a>
        </p>
      </div>
    </footer>
  );
}
