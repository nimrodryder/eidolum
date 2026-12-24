import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { ButtonLink } from "@/components/Links";
import { Outcome } from "@/components/Marks";
import { ProofLine } from "@/components/ProofLine";
import { Note } from "@/components/Section";
import { SEAL_START } from "@/components/SealLink";
import { getCallEvidence, getRecordCheck, getRecordStatus, type CallEvidence, type RecordCheck } from "@/lib/api";
import { day, n } from "@/lib/format";
import { proofLink } from "@/lib/proof";
import { OLD_SITE, PUBLIC_API, stockHref } from "@/lib/site";
import { isOn } from "@/lib/switches";
import { dirKey, resultKey } from "@/lib/words";

// One call's live seal check, in plain words: the page a "Sealed ..." line under a
// call opens. It leads with the call itself (who said what, when, with the video),
// then one verdict line, then said -> sealed -> result. The technical proof sits in
// a closed "For experts" section (Nimrod 2026-12-19: the page was not clear).
// The verdict comes from the server's check (/record/check/{id}); the page only
// puts it into sentences.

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
  const [check, status, evidence] = await Promise.all([
    getRecordCheck(id).catch(() => null),
    getRecordStatus().catch(() => null),
    getCallEvidence(id),
  ]);
  if (!check) return { id, check: null, status, evidence };
  // No call with this id (newer API), or inside the sealed range but in no group (older API).
  if (check.status === "unknown") notFound();
  if (check.status === "not_yet" && status?.locked_through_id && id <= status.locked_through_id) notFound();
  return { id, check, status, evidence };
}

export async function generateMetadata({ params }: PageProps<"/record/check/[id]">): Promise<Metadata> {
  const { id } = await params;
  return {
    title: `Check call ${id} against its seal`,
    alternates: { canonical: `/record/check/${id}` },
    robots: { index: false, follow: true },
  };
}

/** One plain line: did the call stay the same? */
const VERDICT: Record<string, string> = {
  locked: "Unchanged since we sealed it.",
  changed: "Changed after we sealed it.",
  deleted: "Removed after we sealed it.",
  not_yet: "Not sealed yet.",
  unavailable: "We can\u2019t run the check right now.",
};

/** "Meet Kevin said BTC would go up, to $120,000." as parts, so names can be links. */
function Headline({ id, call, evidence }: { id: number; call: RecordCheck["call"]; evidence: CallEvidence | null }) {
  const who = call?.forecaster_name ?? evidence?.channel_name ?? null;
  const ticker = call?.ticker ?? evidence?.ticker ?? null;
  if (!who || !ticker) return <>Call {id}</>;
  const name =
    call?.forecaster_id && call.forecaster_name ? (
      <Link href={`/forecaster/${call.forecaster_id}`} className="underline decoration-2 underline-offset-4 hover:decoration-4">
        {who}
      </Link>
    ) : (
      who
    );
  const stock = (
    <Link href={stockHref(ticker)} className="underline decoration-2 underline-offset-4 hover:decoration-4">
      <span translate="no">{ticker}</span>
    </Link>
  );
  if (!call?.direction) return <>{name} on {stock}</>;
  const d = dirKey(call.direction);
  const target = call.target_price != null ? <>, to ${n(call.target_price)}</> : null;
  if (d === "neutral") return <>{name} said hold {stock}{target}.</>;
  return (
    <>
      {name} said {stock} would go {d}
      {target}.
    </>
  );
}

export default async function CheckPage({ params }: PageProps<"/record/check/[id]">) {
  const { id: raw } = await params;
  const { id, check, status, evidence: rawEvidence } = await load(raw);
  // The evidence endpoint answers for any call with a source id, including analyst
  // calls whose id is not a video ("_CLS_Ruben"). Only a real video counts.
  const evidence =
    rawEvidence &&
    /^[A-Za-z0-9_-]{11}$/.test(rawEvidence.video_id ?? "") &&
    (rawEvidence.channel_name || rawEvidence.video_title || rawEvidence.source_verbatim_quote)
      ? rawEvidence
      : null;
  const st = check?.status ?? "unavailable";
  const call = check?.call;
  const said = call?.prediction_date ?? null;
  const madeBeforeSeal = !!said && said.slice(0, 10) < SEAL_START;
  const sealed = st === "locked" || st === "changed" || st === "deleted";
  const before = check?.sealed_before_check_day;
  const result = resultKey(call?.outcome);

  // Where it was said: the call's own link (newer API), else the video from the evidence.
  const proof = proofLink({
    source_url: call?.source_url ?? evidence?.video_url ?? null,
    url_quality: null,
    source_timestamp_seconds: call?.source_timestamp_seconds ?? evidence?.source_timestamp_seconds ?? null,
    video_timestamp_sec: call?.video_timestamp_sec ?? null,
  });
  const quote = evidence?.source_verbatim_quote?.trim();
  const videoBits = [
    evidence?.video_title ? `\u201c${evidence.video_title}\u201d` : null,
    evidence?.video_publish_date ? `posted ${day(evidence.video_publish_date)}` : null,
  ].filter(Boolean);

  return (
    <>
      {/* 1. The call itself */}
      <section className="max-w-list pt-8 sm:pt-12">
        <p className="text-small text-muted">Checking one call against the sealed record</p>
        <h1 className="mt-2 max-w-text text-title font-extrabold text-ink lg:text-title-wide">
          <Headline id={id} call={call} evidence={evidence} />
        </h1>
        {said && <p className="num mt-2 text-body text-muted">Said on {day(said)}</p>}
        {quote && (
          <blockquote className="mt-4 max-w-text border-l-2 border-ink pl-4 text-quote text-ink">
            &ldquo;{quote.length > 400 ? `${quote.slice(0, 400).trimEnd()}\u2026` : quote}&rdquo;
          </blockquote>
        )}
        {proof && (
          <ProofLine
            proof={proof}
            title={evidence?.video_title ?? `call ${id}`}
            className="mt-2 text-body"
            after={videoBits.length ? <span className="block text-small text-muted">{videoBits.join(", ")}</span> : null}
          />
        )}
      </section>

      {/* 2. One plain verdict */}
      <section aria-labelledby="verdict" className="mt-8 max-w-text border-y border-line py-5">
        <h2 id="verdict" className="text-display font-extrabold text-ink lg:text-display-wide">
          {VERDICT[st]}
        </h2>
        {st === "locked" && (
          <p className="mt-3 text-body text-ink">
            {before === true
              ? "We sealed it before its result was known. Any later edit, even by us, would show up here."
              : "Any later edit, even by us, would show up here."}
          </p>
        )}
        {st === "changed" && (
          <p className="mt-3 text-body text-ink">
            The call no longer matches what we sealed. We list every correction we have explained on the{" "}
            <Link href="/record#corrections" className={LINK}>sealed record page</Link>.
          </p>
        )}
        {st === "deleted" && (
          <p className="mt-3 text-body text-ink">
            We sealed this call and later took it off the site. The{" "}
            <Link href="/record#corrections" className={LINK}>sealed record page</Link> lists our corrections.
          </p>
        )}
        {st === "not_yet" && (
          <p className="mt-3 text-body text-ink">We seal new calls in groups, usually within a few days. Check back later.</p>
        )}
        {st === "unavailable" && <p className="mt-3 text-body text-ink">Please try again in a few minutes.</p>}
        {sealed && (
          <p className="mt-3 text-small text-muted">
            Sealing means we saved a fingerprint of the call in a public timestamp that nobody can back-date.
          </p>
        )}
      </section>

      {/* 3. Said -> sealed -> result */}
      {sealed && (
        <ol className="mt-6 max-w-text text-body">
          {said && (
            <li className="grid grid-cols-3 gap-x-4 border-b border-line py-3">
              <span className="text-muted">Said</span>
              <span className="num col-span-2 text-ink">{day(said)}</span>
            </li>
          )}
          <li className="grid grid-cols-3 gap-x-4 border-b border-line py-3">
            <span className="text-muted">Sealed</span>
            <span className="num col-span-2 text-ink">{day(check?.locked_at)}</span>
          </li>
          {call && (
            <li className="grid grid-cols-3 gap-x-4 border-b border-line py-3">
              <span className="text-muted">Result</span>
              <span className="col-span-2 text-ink">
              {call?.outcome && result !== "open" ? (
                <>
                  <Outcome outcome={call.outcome} />
                  {check?.check_day ? <span className="num text-muted">, checked {day(check.check_day)}</span> : null}
                </>
              ) : check?.check_day ? (
                <span className="num">Due {day(check.check_day)}</span>
              ) : (
                <span className="text-muted">Filled in when the call&rsquo;s time is up</span>
              )}
              </span>
            </li>
          )}
        </ol>
      )}
      {sealed && madeBeforeSeal && (
        <p className="mt-3 max-w-note text-small text-muted">
          This call was made before sealing began on Dec 9, 2026, so the seal does not show when it was first saved.
          {proof ? " Its source link carries the date." : ""}
        </p>
      )}

      {/* 4. For experts */}
      {sealed && check?.batch_no && (
        <details className="group mt-8 max-w-text border-b border-line pb-4">
          <summary className="flex min-h-tap cursor-pointer list-none items-center gap-2 font-semibold text-ink [&::-webkit-details-marker]:hidden">
            <span className="underline underline-offset-4">For experts: check it yourself</span>
            <span aria-hidden="true" className="group-open:rotate-180">&#9662;</span>
          </summary>
          <dl className="mt-2 text-small">
            <div className="grid grid-cols-1 gap-x-6 border-b border-line py-3 sm:grid-cols-3">
              <dt className="text-muted">Sealed at</dt>
              <dd className="num text-ink sm:col-span-2">{utc(check.locked_at)}, group {check.batch_no}</dd>
            </div>
            <div className="grid grid-cols-1 gap-x-6 border-b border-line py-3 sm:grid-cols-3">
              <dt className="text-muted">The seal covers</dt>
              <dd className="text-ink sm:col-span-2">who, the stock, up or down, the target, the date, the time frame and the source link. Not the result, which fills in later.</dd>
            </div>
            <div className="grid grid-cols-1 gap-x-6 border-b border-line py-3 sm:grid-cols-3">
              <dt className="text-muted">Fingerprint</dt>
              <dd className="num break-all text-ink sm:col-span-2">{check.fingerprint}</dd>
            </div>
            {status?.verified_at && (
              <div className="grid grid-cols-1 gap-x-6 border-b border-line py-3 sm:grid-cols-3">
                <dt className="text-muted">Last full check</dt>
                <dd className="num text-ink sm:col-span-2">{utc(status.verified_at)}</dd>
              </div>
            )}
          </dl>
          <ol className="mt-4 list-decimal pl-5 text-small text-ink">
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
        </details>
      )}

      <Note>
        <Link href="/record" className={`inline-flex min-h-tap items-center ${LINK}`}>The sealed record and its corrections</Link>
      </Note>
      <p className="sr-only">Call number {id}</p>
    </>
  );
}
