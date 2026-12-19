import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { ButtonLink } from "@/components/Links";
import { Said } from "@/components/Marks";
import { Note, Section } from "@/components/Section";
import { SEAL_START } from "@/components/SealLink";
import { getRecordCheck, getRecordStatus } from "@/lib/api";
import { day, n } from "@/lib/format";
import { OLD_SITE, PUBLIC_API, stockHref } from "@/lib/site";
import { isOn } from "@/lib/switches";

// One call's live seal check, in plain words: the page a "Sealed ..." line under a
// call opens. The verdict comes from the server's check (/record/check/{id});
// the page only puts it into sentences.

export const revalidate = 300;
export async function generateStaticParams() {
  return [];
}

const LINK = "font-semibold text-ink underline decoration-1 underline-offset-4 hover:decoration-2";

function parse(raw: string): number {
  if (!/^\d{1,9}$/.test(raw)) notFound();
  return Number(raw);
}

function utc(iso: string | null | undefined) {
  if (!iso) return "";
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return "";
  return `${day(iso)}, ${new Date(t).toISOString().slice(11, 16)} UTC`;
}

async function load(rawId: string) {
  if (!isOn("sealedRecord")) redirect(`${OLD_SITE}/record`);
  const id = parse(rawId);
  const [check, status] = await Promise.all([getRecordCheck(id).catch(() => null), getRecordStatus().catch(() => null)]);
  if (!check) return { id, check: null, status };
  // No call with this id (newer API), or inside the sealed range but in no group (older API).
  if (check.status === "unknown") notFound();
  if (check.status === "not_yet" && status?.locked_through_id && id <= status.locked_through_id) notFound();
  return { id, check, status };
}

export async function generateMetadata({ params }: PageProps<"/record/check/[id]">): Promise<Metadata> {
  const { id } = await params;
  return {
    title: `Check call ${id} against its seal`,
    alternates: { canonical: `/record/check/${id}` },
    robots: { index: false, follow: true },
  };
}

const HEADLINE: Record<string, string> = {
  locked: "No change since it was sealed.",
  changed: "Changed after it was sealed.",
  deleted: "Removed after it was sealed.",
  not_yet: "Not sealed yet.",
  unavailable: "The check cannot run right now.",
};

export default async function CheckPage({ params }: PageProps<"/record/check/[id]">) {
  const { id: raw } = await params;
  const { id, check, status } = await load(raw);
  const st = check?.status ?? "unavailable";
  const call = check?.call;
  const said = call?.prediction_date ?? null;
  const madeBeforeSeal = !!said && said.slice(0, 10) < SEAL_START;
  const sealed = st === "locked" || st === "changed" || st === "deleted";
  const before = check?.sealed_before_check_day;

  return (
    <>
      <section className="max-w-list pt-8 sm:pt-12">
        <p className="text-small text-muted">Check one call against the sealed record</p>
        <h1 className="mt-2 text-display font-extrabold text-ink lg:text-display-wide">{HEADLINE[st]}</h1>

        {sealed && check?.locked_at && (
          <p className="mt-4 max-w-text text-lead text-ink">
            Sealed on {utc(check.locked_at)}
            {before === true && check.check_day ? `, before its check day of ${day(check.check_day)}` : ""}
            {before === false && check.check_day ? `, after its check day of ${day(check.check_day)}` : ""}. The seal does
            not cover the result, which fills in later.
          </p>
        )}
        {st === "changed" && (
          <p className="mt-3 max-w-note text-body text-ink">
            This call no longer matches its seal. Corrections we have explained are listed on the{" "}
            <Link href="/record#corrections" className={LINK}>sealed record page</Link>.
          </p>
        )}
        {st === "deleted" && (
          <p className="mt-3 max-w-note text-body text-ink">
            This call was sealed and later removed. The{" "}
            <Link href="/record#corrections" className={LINK}>sealed record page</Link> lists our corrections.
          </p>
        )}
        {st === "not_yet" && (
          <p className="mt-4 max-w-note text-body text-ink">
            New calls are sealed in groups, sometimes a few days after they come in. Check back later.
          </p>
        )}
        {st === "unavailable" && (
          <p className="mt-4 max-w-note text-body text-ink">Please try again in a few minutes.</p>
        )}
        {sealed && madeBeforeSeal && (
          <p className="mt-3 max-w-note text-body text-muted">
            This call was made on {day(said)}, before sealing began on Dec 9, 2026, so the seal does not show when it was
            first saved. Where it has a source link, that link carries the date.
          </p>
        )}
      </section>

      {sealed && (
        <Section id="details" title="This call and its seal">
          <dl className="max-w-note text-body">
            {call && (
              <div className="grid grid-cols-1 gap-x-6 border-b border-line py-3 sm:grid-cols-3">
                <dt className="text-muted">The call</dt>
                <dd className="text-ink sm:col-span-2">
                  {call.forecaster_name && call.forecaster_id ? (
                    <Link href={`/forecaster/${call.forecaster_id}`} className={LINK}>{call.forecaster_name}</Link>
                  ) : null}{" "}
                  said <Said direction={call.direction} /> on{" "}
                  {call.ticker ? (
                    <Link href={stockHref(call.ticker)} className={LINK}><span translate="no">{call.ticker}</span></Link>
                  ) : null}
                  {call.target_price != null ? <>, target ${n(call.target_price)}</> : null}
                  {said ? <>, on {day(said)}</> : null}.
                </dd>
              </div>
            )}
            <div className="grid grid-cols-1 gap-x-6 border-b border-line py-3 sm:grid-cols-3">
              <dt className="text-muted">Sealed</dt>
              <dd className="num text-ink sm:col-span-2">{utc(check?.locked_at)}, group {check?.batch_no}</dd>
            </div>
            {check?.check_day && (
              <div className="grid grid-cols-1 gap-x-6 border-b border-line py-3 sm:grid-cols-3">
                <dt className="text-muted">Check day</dt>
                <dd className="num text-ink sm:col-span-2">{day(check.check_day)}</dd>
              </div>
            )}
            <div className="grid grid-cols-1 gap-x-6 border-b border-line py-3 sm:grid-cols-3">
              <dt className="text-muted">The seal covers</dt>
              <dd className="text-ink sm:col-span-2">who, the stock, up or down, the target, the date, the time frame and the source link</dd>
            </div>
            <div className="grid grid-cols-1 gap-x-6 border-b border-line py-3 sm:grid-cols-3">
              <dt className="text-muted">Fingerprint</dt>
              <dd className="num break-all text-small text-ink sm:col-span-2">{check?.fingerprint}</dd>
            </div>
            {status?.verified_at && (
              <div className="grid grid-cols-1 gap-x-6 border-b border-line py-3 sm:grid-cols-3">
                <dt className="text-muted">Last full check</dt>
                <dd className="num text-ink sm:col-span-2">{utc(status.verified_at)}</dd>
              </div>
            )}
          </dl>
        </Section>
      )}

      {sealed && check?.batch_no && (
        <Section id="yourself" title="Check it without us">
          <ol className="max-w-text list-decimal pl-5 text-body text-ink">
            <li className="mt-1">Download this group&rsquo;s public timestamp{"check_day" in check ? " and its list of calls" : ""}.</li>
            <li className="mt-1">Open the timestamp with the free OpenTimestamps tool (opentimestamps.org). It shows the seal existed by that date.</li>
            <li className="mt-1">
              {"check_day" in check
                ? "Hash the list the way the file explains: the result must equal the seal, and this call's fingerprint must be in it."
                : "A change to this call's sealed parts would no longer match the seal."}
            </li>
          </ol>
          <div className="mt-5 flex flex-wrap gap-3">
            <ButtonLink href={`${PUBLIC_API}/record/proof/${check.batch_no}.ots`} external>
              Download the public timestamp
            </ButtonLink>
            {"check_day" in check && (
              <ButtonLink href={`${PUBLIC_API}/record/group/${check.batch_no}.json`} external quiet>
                Download the group&rsquo;s list
              </ButtonLink>
            )}
          </div>
          <Note>
            <Link href="/record" className={LINK}>The sealed record and its corrections</Link>
          </Note>
        </Section>
      )}

      {!sealed && (
        <p className="mt-8 text-body">
          <Link href="/record" className={`inline-flex min-h-tap items-center ${LINK}`}>The sealed record and its corrections</Link>
        </p>
      )}
      <p className="sr-only">Call number {id}</p>
    </>
  );
}
