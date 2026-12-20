import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { CopyAddress } from "@/components/CopyAddress";
import { OldLink } from "@/components/Links";
import { Section } from "@/components/Section";
import { MCP_URL } from "@/lib/site";
import { isOn } from "@/lib/switches";

// For people who build AI agents: what an Eidolum answer carries so an agent
// can say how sure it is and since when, and how to connect. Static: no API
// call. Every number here is dated, and comes from the record or from the
// published evaluation (llm-classifier-eval, commit 8e20685).
export const metadata: Metadata = {
  title: "Eidolum for AI agents",
  description:
    "Connect an AI agent to the record of public stock calls. Every answer says when it was built and how far its data reaches, and every call it lists says whether it is sealed.",
  alternates: { canonical: "/agents" },
};

const LINK = "font-semibold text-ink underline decoration-1 underline-offset-4 hover:decoration-2";

// One real answer from the plug-in's check-one-call tool, read on Dec 20, 2026
// (live sweep, run 50588931879), shortened to the fields this page explains,
// with the seal in the one-phrase form every listed call carries.
const SAMPLE: [string, string][] = [
  ["as_of", "2026-12-20T06:05:05Z"],
  ["data_through", "Wall St 2026-12-18, YouTube 2026-12-17, X 2026-12-17"],
  ["who", "Roth Capital"],
  ["stock", "AAPL"],
  ["direction", "up"],
  ["call_date", "2026-08-17"],
  ["check_date", "2026-11-15"],
  ["result", "right"],
  ["seal", "sealed 2026-12-13, after its check day"],
  ["seal_check_url", "www.eidolum.com/record/check/781045"],
];

function Row({ term, children }: { term: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="border-b border-line py-4 sm:grid sm:term-cols sm:gap-8">
      <dt className="text-body font-extrabold text-ink">{term}</dt>
      <dd className="mt-1 max-w-text text-body text-ink sm:mt-0">{children}</dd>
    </div>
  );
}

export default function AgentsPage() {
  if (!isOn("agentsPage")) notFound();
  return (
    <>
      <section className="max-w-list pt-8 sm:pt-12">
        <h1 className="text-display font-extrabold text-ink lg:text-display-wide">Eidolum for AI agents</h1>
        <p className="mt-4 max-w-text text-lead text-ink">Others give a score. Eidolum lets you check it.</p>
        <p className="mt-3 max-w-text text-body text-ink">
          Your agent asks who has been right about a stock, or whether an analyst, a YouTuber or an X account is usually
          right. Eidolum answers from its record of public stock calls, each checked against what the stock did. Every
          answer says when it was built and how far its data reaches, and every call it lists says whether it is sealed.
        </p>
        <p className="mt-2 max-w-note text-small text-muted">Free. No account. It only reads public records.</p>
      </section>

      <Section title="Connect" id="connect">
        <div className="max-w-text py-5 text-body text-ink">
          <p>Eidolum is an MCP server. Give your agent, or any app that takes an MCP server address, this address:</p>
          <div className="mt-4">
            <CopyAddress value={MCP_URL} />
          </div>
          {isOn("claudeInstall") && (
            <p className="mt-4">
              Using Claude?{" "}
              <a href="/claude" className={LINK}>
                Three steps to add it
              </a>
              .
            </p>
          )}
        </div>
      </Section>

      <Section
        title="What every answer carries"
        id="every-answer"
        sub="A real answer to “Has call 781045 changed since it was sealed?”, read Dec 20, 2026, shortened."
      >
        <dl className="mt-2 border-t border-line">
          {SAMPLE.map(([k, v]) => (
            <div key={k} className="border-b border-line py-2 text-small sm:grid sm:term-cols sm:gap-4">
              <dt translate="no" className="text-muted">
                {k}
              </dt>
              <dd translate="no" className="text-ink [overflow-wrap:anywhere]">
                {v}
              </dd>
            </div>
          ))}
        </dl>
        <dl className="mt-6">
          <Row term="When it was built">
            Every answer starts with the time it was built and, for each source, the date of the newest call Eidolum
            has. Months when we collected few calls are named as gaps, not shown as quiet months.
          </Row>
          <Row term="A seal on each call">
            Each call an answer lists carries its seal as one finished phrase: sealed on a date, before or after the day
            the call was checked; corrected after sealing; or not sealed yet. A seal made after the check day says so.
          </Row>
          <Row term="A link to check it">
            Answers about one call link to that call&rsquo;s check page, where anyone can download the sealed group and its
            public timestamp proof. Hash the list the way the file explains: the result must equal the seal, and the
            call&rsquo;s fingerprint must be in it. Update the timestamp with the free OpenTimestamps tool, then open it: it
            names a Bitcoin block, and that block on any block explorer must show the same value. That shows the seal
            existed by the block&rsquo;s time.
          </Row>
          <Row term="The count behind every percentage">
            Accuracy always comes with the number of checked calls, the Right, Close and Wrong counts, and how the stocks
            did against the S&amp;P 500 over the same weeks.
          </Row>
        </dl>
      </Section>

      <Section title="What a seal shows" id="seal">
        <div className="max-w-text space-y-3 py-5 text-body text-ink">
          <p>
            We seal calls in groups: each group is fingerprinted, and the fingerprint gets a public timestamp, so a later
            change to a stored call would show. Every day we check every sealed call again.
          </p>
          <p>
            Sealing began on Dec 9, 2026: a call made before then was sealed on that day or later, not when it was made.
          </p>
          <p>
            A seal shows that the stored call has not changed since the seal. It does not show that the call was right,
            or that its date was right, and for a call made before Dec 9, 2026 it says nothing about the time before
            its seal.
          </p>
          {isOn("sealedRecord") && (
            <p>
              <a href="/record" className={LINK}>
                The sealed record and its corrections
              </a>
            </p>
          )}
        </div>
      </Section>

      <Section title="How sure we are" id="error">
        <dl>
          <Row term="Which quotes count as calls">
            A model decides whether a YouTube or X quote is a call that can be checked. On 121 quotes held out for
            testing, it agreed with a person&rsquo;s labels on 87% (between 80% and 93%). On 30 newer quotes it let no
            non-call through, and turned away 8 quotes the person had marked as calls. One person labelled them. It
            decides for YouTube and X calls collected since Dec 10, 2026; earlier calls passed an older filter that was
            not measured this way.
          </Row>
          <Row term="Right, Close or Wrong">
            Arithmetic on the stock&rsquo;s price at the end of the call&rsquo;s window, the same rule for a bank and a
            YouTuber. <OldLink path="/how-it-works">How calls are checked</OldLink>
          </Row>
          <Row term="Not measured">How often a stock symbol or a price target is read wrong from the source.</Row>
        </dl>
        <p className="mt-4 max-w-text text-small text-muted">
          The plug-in gives the same method, error rate and limits to your agent in its overview and as a readable method
          page, each limit with the date it applies from.
        </p>
      </Section>

      <Section title="Limits we know about" id="limits">
        <ul className="max-w-text list-disc space-y-2 py-5 pl-5 text-body text-ink">
          <li>Sealing began on Dec 9, 2026: a call made before then was sealed on that day or later, not when it was made.</li>
          <li>
            Some YouTube call dates are the day we processed the video rather than the day it was published. A correction
            is in progress.
          </li>
          <li>Each source is only as fresh as the date the answer gives for it.</li>
          <li>Some corrections to sealed calls are counted but not written up yet.</li>
        </ul>
      </Section>

      <Section title="What it will not do" id="will-not">
        <ul className="max-w-text list-disc space-y-2 py-5 pl-5 text-body text-ink">
          <li>Tell anyone what to buy or sell, or what a stock will do.</li>
          <li>Return market prices, price targets, quotes from the source, or the name of a data provider.</li>
          <li>Hand over the record in bulk. It answers one question at a time.</li>
          <li>Change anything. It only reads.</li>
          <li>
            Keep your agent&rsquo;s questions. It sends Eidolum only what it looks up, such as a name or a stock symbol.{" "}
            <OldLink path="/privacy#ai-plugin">Privacy</OldLink>
          </li>
        </ul>
      </Section>
    </>
  );
}
