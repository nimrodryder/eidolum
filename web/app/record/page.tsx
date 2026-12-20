import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Note, Section } from "@/components/Section";
import { Stat, StatGrid } from "@/components/Stat";
import { getRecordStatus } from "@/lib/api";
import { day, n } from "@/lib/format";
import { OLD_SITE, PUBLIC_API } from "@/lib/site";
import { isOn } from "@/lib/switches";

// The sealed record, brought over from the old site's /record (frontend/src/pages/RecordPage.jsx)
// in the approved brand words: "sealed", "correction", and the limits stated first.
export const revalidate = 300;

export const metadata: Metadata = {
  title: "The sealed record",
  description:
    "Since Dec 9, 2026 every call on Eidolum is sealed with a public timestamp, so a later change would show. What is sealed, what it proves, and every correction.",
  alternates: { canonical: "/record" },
};

const LINK = "font-semibold text-ink underline decoration-1 underline-offset-4 hover:decoration-2";

function utc(iso: string | null | undefined) {
  if (!iso) return "";
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return "";
  return `${day(iso)}, ${new Date(t).toISOString().slice(11, 16)} UTC`;
}

function Step({ n: num, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <li className="flex gap-4 border-b border-line py-5 lg:gap-8">
      <p aria-hidden="true" className="w-8 shrink-0 text-number font-extrabold text-ink">
        {num}
      </p>
      <div className="min-w-0 flex-1">
        <h3 className="text-lead font-extrabold text-ink">{title}</h3>
        <p className="mt-2 max-w-note text-body text-muted">{children}</p>
      </div>
    </li>
  );
}

export default async function RecordPage() {
  if (!isOn("sealedRecord")) redirect(`${OLD_SITE}/record`);
  const s = await getRecordStatus().catch(() => null);
  const since = s?.first_locked_at ? day(s.first_locked_at) : "Dec 9, 2026";
  const changed = (s?.changed ?? 0) + (s?.deleted ?? 0);
  const unexplained = Math.max(0, changed - (s?.explained ?? 0));
  const groups = s?.groups ?? [];
  const latest = groups.length ? groups[groups.length - 1].batch_no : s?.batches;
  const first = s?.first_stamped_batch ?? 1;

  return (
    <>
      <section className="max-w-list pt-8 sm:pt-12">
        <h1 className="text-display font-extrabold text-ink lg:text-display-wide">Sealed since December 2026.</h1>
        <p className="mt-4 max-w-text text-lead text-ink">
          Since Dec 9, 2026 we seal the record with public timestamps, so any later change to a
          sealed call shows. When we correct a sealed call, it says Corrected and the correction is listed on this page.
        </p>
      </section>

      {!s?.available ? (
        <p className="mt-8 max-w-note text-body text-ink">The sealed record cannot be read right now. Please try again in a few minutes.</p>
      ) : (
        <>
          <StatGrid>
            <Stat
              label="Entries sealed"
              value={n(s.calls_locked)}
              note="Includes entries we keep but do not count as calls (for example hedged words), so it is more than the calls on the site."
            />
            <Stat label="Sealing since" value={since} note={s.last_locked_at ? `Newest group sealed ${utc(s.last_locked_at)}.` : undefined} />
            <Stat
              label="Groups with a public timestamp"
              value={`${n(s.batches_stamped)} of ${n(s.batches)}`}
              note={s.verified_at ? `Last full check ${utc(s.verified_at)}.` : undefined}
            />
          </StatGrid>

          <Section id="how" title="How it works">
            <ol className="max-w-list">
              <Step n={1} title="A fingerprint for every call">
                The parts that define a call (who said it, the stock, up or down, the price target, the date, the time
                frame and the link to the source) are turned into a short code. Change any of them and the code changes.
                The result is not part of it, because it fills in later.
              </Step>
              <Step n={2} title="Sealed in groups, stamped in public">
                New calls are sealed in groups of up to 5,000. A partial group waits until its newest call is a day
                old, so sealing can take a few days. Each seal also covers every group before it. The seal is stamped with
                OpenTimestamps, a free public service whose stamps are written into the Bitcoin blockchain, so the
                stamp&rsquo;s date cannot be moved back, by us or anyone.
              </Step>
              <Step n={3} title="Rechecked twice a day">
                We compare every sealed call with what the site shows. A call that no longer matches its seal is counted
                below, and once we explain it, it says Corrected.
              </Step>
            </ol>
          </Section>

          <Section id="limits" title="What it shows, and what it doesn't">
            <p className="max-w-note text-body text-ink">
              A call that changed after it was sealed is counted on this page. For a call sealed before its check day, it
              shows the call was on our record before that day.
            </p>
            <p className="mt-3 max-w-note text-body text-ink">
              It does not show when calls made before {since} were first saved: they were sealed on that day or later. For
              those, where a source link exists (the video, post or report), it carries the date.
            </p>
          </Section>

          <Section id="corrections" title="Corrections">
            <span id="fixes" />
            <p className="max-w-note text-body text-ink">
              {changed === 0
                ? "No sealed call has changed."
                : `${n(changed)} sealed calls have changed or been removed since they were sealed. ${n(s.explained)} of them are explained below.`}
            </p>
            {(s.broken_batches?.length ?? 0) > 0 && (
              <p className="mt-3 max-w-note text-body font-semibold text-ink">
                Our last check found a problem with {n(s.broken_batches?.length)} sealed group(s). We are looking into it.
              </p>
            )}
            <ul className="mt-4 max-w-note divide-y divide-line border-y border-line">
              {(s.corrections ?? []).map((c) => (
                <li key={`${c.date}-${c.title}`} className="py-4">
                  <p className="text-body text-ink">
                    <span className="font-extrabold">{day(c.date)}.</span> {c.title}
                    {c.calls ? <span className="num text-muted"> ({n(c.calls)} calls)</span> : null}
                  </p>
                  <p className="mt-1 text-small text-muted">{c.what}</p>
                  {c.unchanged && <p className="mt-1 text-small text-muted">{c.unchanged}</p>}
                </li>
              ))}
            </ul>
            {unexplained > 0 && (
              <Note>
                {n(unexplained)} more changed calls are not explained above yet. We are looking into them and will list
                them here.
              </Note>
            )}
          </Section>

          <Section id="check" title="Check it yourself">
            <p className="max-w-note text-body text-ink">
              Every sealed call on the site has a line saying when it was sealed. Tap it to see that call&rsquo;s live
              check: its group, its fingerprint, and whether it still matches.
            </p>
            <p className="mt-3 max-w-note text-body text-ink">To check without us, download a group&rsquo;s public timestamp:</p>
            <ul className="mt-2 max-w-note text-body">
              <li>
                <a href={`${PUBLIC_API}/record/proof/${first}.ots`} className={`inline-flex min-h-tap items-center ${LINK}`}>
                  The first group&rsquo;s timestamp (group {first})
                </a>
              </li>
              {latest && latest !== first ? (
                <li>
                  <a href={`${PUBLIC_API}/record/proof/${latest}.ots`} className={`inline-flex min-h-tap items-center ${LINK}`}>
                    The newest group&rsquo;s timestamp (group {latest})
                  </a>
                </li>
              ) : null}
            </ul>
            {groups.length > 0 && (
              <Note>
                Each group&rsquo;s list of calls and fingerprints is at {PUBLIC_API}/record/group/{"{number}"}.json.
                Hash it the way the file explains, and the result must equal the stamped seal.
              </Note>
            )}
            <Note>
              Open the .ots file with the free OpenTimestamps tool (opentimestamps.org): it shows the date by which the
              seal existed.
            </Note>
          </Section>
        </>
      )}
    </>
  );
}
