import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { PROTOTYPE_EXPERT_IDS, getExpert, type Call } from "@/lib/data";
import { Outcome, Said, SectionTitle, SourceLabel } from "@/components/ui";
import { SITE, fmtDate, jsonLd, old, pct } from "@/lib/site";

export async function generateStaticParams() {
  return PROTOTYPE_EXPERT_IDS.map((id) => ({ id }));
}

export async function generateMetadata({ params }: PageProps<"/forecaster/[id]">): Promise<Metadata> {
  const { id } = await params;
  const e = await getExpert(id);
  if (!e) return {};
  return {
    title: `${e.name}: stock calls and track record`,
    description: `${e.name} was right on ${e.right} of ${e.checked} checked stock calls. Their up calls beat the S&P 500 by ${pct(e.beatSp)} on average over 13 weeks (${e.upCalls} calls, last 2 years). See every call.`,
    alternates: { canonical: `/forecaster/${e.id}` },
  };
}

function CallRow({ call }: { call: Call }) {
  return (
    <li className="flex items-center gap-3 py-3">
      <div className="min-w-0 flex-1">
        <p className="truncate text-[16px]">
          <Link href={`/asset/${call.ticker}`} className="font-semibold text-link underline-offset-2 hover:underline">
            {call.company}
          </Link>{" "}
          <span className="text-muted">{call.ticker}</span>
        </p>
        <p className="mt-0.5 text-sm text-muted">
          Said <Said direction={call.direction} /> on {fmtDate(call.callDate)} ·{" "}
          {call.result === "open" ? `we check on ${fmtDate(call.checkDate)}` : `checked ${fmtDate(call.checkDate)}`} ·{" "}
          <a href={old(`/prediction/${call.id}`)} className="underline underline-offset-2">
            see the call
          </a>
        </p>
      </div>
      <Outcome result={call.result} />
    </li>
  );
}

export default async function ExpertPage({ params }: PageProps<"/forecaster/[id]">) {
  const { id } = await params;
  const e = await getExpert(id);
  if (!e) notFound();

  const same = Math.round(e.alwaysUp.theirs) === Math.round(e.alwaysUp.baseline);
  const better = e.alwaysUp.theirs > e.alwaysUp.baseline;

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={jsonLd({
          "@context": "https://schema.org",
          "@type": "ProfilePage",
          dateModified: e.checkedCalls[0]?.checkDate,
          mainEntity: { "@type": "Person", name: e.name, url: `${SITE}/forecaster/${e.id}`, jobTitle: e.source === "Wall St" ? "Equity analyst" : undefined },
        })}
      />
      <nav aria-label="Breadcrumb" className="pt-6 text-sm text-muted">
        <Link href="/leaderboard" className="py-2 underline underline-offset-2">
          Experts
        </Link>{" "}
        › {e.name}
      </nav>
      <h1 className="mt-2 text-[30px] font-bold leading-tight tracking-tight">{e.name}</h1>
      <p className="mt-1 text-[16px] text-muted">
        <SourceLabel source={e.source} /> · <span className="num">{e.allCalls}</span> calls saved since{" "}
        {fmtDate(e.firstCall)} · ranked #{e.rank}
      </p>

      <dl className="mt-6 grid grid-cols-2 gap-x-6 border-y border-line py-5">
        <div>
          <dt className="text-sm text-muted">Beat the S&amp;P 500 by</dt>
          <dd className={`num mt-1 text-[34px] font-bold leading-none ${e.beatSp >= 0 ? "text-up" : "text-down"}`}>
            {pct(e.beatSp, true)}
          </dd>
          <dd className="mt-2 text-sm leading-5 text-muted">
            Average over the 13 weeks after each &ldquo;up&rdquo; call. {e.upCalls} calls, last 2 years.
          </dd>
        </div>
        <div>
          <dt className="text-sm text-muted">Right on</dt>
          <dd className="num mt-1 text-[34px] font-bold leading-none">
            {e.right} <span className="text-xl font-semibold text-muted">of {e.checked}</span>
          </dd>
          <dd className="mt-2 text-sm leading-5 text-muted">
            Checked calls. {e.close} more were close, {e.wrong} were wrong.
          </dd>
        </div>
      </dl>

      <p className="mt-4 text-[15px] leading-6">
        <span className="font-semibold">Compared with just saying &ldquo;up&rdquo; every time:</span>{" "}
        {same ? "no better." : better ? "better." : "worse."}{" "}
        <span className="text-muted">
          Their up and down calls went the right way {pct(e.alwaysUp.theirs)} of the time; saying &ldquo;up&rdquo; on the
          same stocks and dates would have been right {pct(e.alwaysUp.baseline)} of the time ({e.alwaysUp.calls} calls).
        </span>
      </p>

      <form action={old("/api/follow")} method="post" className="mt-6 rounded-lg bg-wash p-4">
        <label htmlFor="email" className="block text-[16px] font-semibold">
          Get an email when {e.name} makes a new call
        </label>
        <div className="mt-2 flex gap-2">
          <input
            id="email"
            name="email"
            type="email"
            required
            placeholder="you@example.com"
            autoComplete="email"
            className="h-12 min-w-0 flex-1 rounded-lg border border-line bg-white px-4 text-[16px] placeholder:text-muted"
          />
          <input type="hidden" name="forecaster_id" value={e.id} />
          <button className="h-12 shrink-0 rounded-lg bg-ink px-5 text-[16px] font-semibold text-white">Follow</button>
        </div>
        <p className="mt-2 text-sm text-muted">At most one email a day. Unsubscribe with one tap.</p>
      </form>

      {e.feedPaused && (
        <p className="mt-6 border-l-4 border-line pl-3 text-[15px] leading-6 text-muted">
          Our last saved call from {e.name} is from {fmtDate(e.lastCall)}. Our data feed for this expert paused then, so
          newer calls may be missing.
        </p>
      )}

      <SectionTitle sub="Newest first. Every result links to the original call.">Latest checked calls</SectionTitle>
      <ul className="mt-1 divide-y divide-line">
        {e.checkedCalls.map((call) => (
          <CallRow key={call.id} call={call} />
        ))}
      </ul>

      <SectionTitle sub={`${e.openCalls} calls are still waiting for their check date. These are the newest.`}>
        Open calls
      </SectionTitle>
      <ul className="mt-1 divide-y divide-line">
        {e.open.map((call) => (
          <CallRow key={call.id} call={call} />
        ))}
      </ul>

      <SectionTitle>Where they are strongest</SectionTitle>
      <ul className="mt-2 divide-y divide-line">
        {e.industries.map((s) => (
          <li key={s.name} className="flex items-baseline justify-between py-3 text-[16px]">
            <span>{s.name}</span>
            <span className="num text-muted">
              <span className="font-semibold text-ink">{pct(s.pctRight)}</span> right · {s.checked} calls
              {s.checked < 10 && " · too few to judge"}
            </span>
          </li>
        ))}
      </ul>
    </>
  );
}
