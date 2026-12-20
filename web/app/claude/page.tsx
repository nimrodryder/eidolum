import type { Metadata } from "next";
import { getImageProps } from "next/image";
import { notFound } from "next/navigation";
import { ConnectorSketch } from "@/components/ConnectorSketch";
import { CopyAddress } from "@/components/CopyAddress";
import { OldLink } from "@/components/Links";
import { Section } from "@/components/Section";
import { MCP_URL } from "@/lib/site";
import { isOn } from "@/lib/switches";

// One page to send a friend: how to add the Eidolum plug-in to Claude.
// Static: no API call, so it never waits on the data server.
export const metadata: Metadata = {
  title: "Use Eidolum inside Claude",
  description:
    "Add Eidolum to Claude in three steps: copy one address, paste it under Connectors, ask about any analyst, bank or YouTuber. Free, no account.",
  alternates: { canonical: "/claude" },
};

const CONNECTORS_PAGE = "https://claude.ai/customize/connectors";

const QUESTIONS = [
  "Is UBS usually right about stocks?",
  "Who has been most right about Nvidia?",
  "Who is better, Goldman Sachs or Morgan Stanley?",
  "I own Apple, Tesla and SPY. Who called them well?",
];

const LINK = "font-semibold text-ink underline decoration-1 underline-offset-4 hover:decoration-2";

function Step({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <li className="flex gap-4 border-b border-line py-6 lg:gap-8">
      <p aria-hidden="true" className="w-8 shrink-0 text-figure font-extrabold text-ink sm:w-margin lg:w-margin-wide lg:text-figure-wide">
        {n}
      </p>
      <div className="min-w-0 flex-1">
        <h3 className="text-title font-extrabold text-ink">{title}</h3>
        <div className="mt-3 max-w-text text-body text-ink">{children}</div>
      </div>
    </li>
  );
}

function Answer() {
  // A real answer card from the plug-in (live data, Dec 17, 2026), light and dark.
  const common = { alt: "", width: 1200, height: 1800, sizes: "(min-width: 640px) 400px, 100vw" };
  const { props: dark } = getImageProps({ ...common, src: "/claude/answer-dark.png" });
  const { props: light } = getImageProps({ ...common, src: "/claude/answer-light.png" });
  return (
    <figure className="mt-5 max-w-sm">
      <picture>
        {isOn("darkMode") && <source media="(prefers-color-scheme: dark)" srcSet={dark.srcSet} sizes={dark.sizes} />}
        <img
          {...light}
          alt="Claude's answer card for Asiya Merchant: proven record, 70.9% right over 74 checked calls, the stocks she said would rise gained 33.9% on average in 3 months while the S&P 500 gained 4.9%."
          loading="lazy"
          className="h-auto w-full border border-line"
        />
      </picture>
      <figcaption className="mt-2 text-small text-muted">
        A real answer to &ldquo;Is Asiya Merchant usually right?&rdquo;, Dec 17, 2026. Numbers change as calls are checked.
      </figcaption>
    </figure>
  );
}

export default function ClaudePage() {
  if (!isOn("claudeInstall")) notFound();
  return (
    <>
      <section className="max-w-list pt-8 sm:pt-12">
        <h1 className="text-display font-extrabold text-ink lg:text-display-wide">Use Eidolum inside Claude</h1>
        <p className="mt-4 max-w-text text-lead text-ink">
          Ask Claude whether an analyst, a bank or a YouTuber is usually right, and it answers with their checked record
          from Eidolum: how many calls were right, and how their stocks did against the S&amp;P 500.
        </p>
        <p className="mt-2 max-w-note text-small text-muted">Free. No Eidolum account. It only reads public records.</p>
      </section>

      <Section title="Three steps" id="steps">
        <ol>
          <Step n={1} title="Copy this address">
            <CopyAddress value={MCP_URL} />
          </Step>
          <Step n={2} title="Add it to Claude">
            <p>
              On claude.ai or the Claude desktop app, open{" "}
              <a href={CONNECTORS_PAGE} className={LINK}>
                Customize, then Connectors
              </a>
              . Press <strong>Add custom connector</strong>, name it <strong>Eidolum</strong>, paste the address, and press{" "}
              <strong>Add</strong>. There is nothing to sign in to.
            </p>
            <div className="mt-5">
              <ConnectorSketch url={MCP_URL} />
            </div>
          </Step>
          <Step n={3} title="Ask about anyone who calls stocks">
            <p>
              Start a new chat and ask in your own words, for example &ldquo;Is UBS usually right about stocks?&rdquo; If
              Claude doesn&rsquo;t use Eidolum, press <strong>+</strong> in the chat box, open <strong>Connectors</strong>,
              and turn Eidolum on.
            </p>
            <Answer />
          </Step>
        </ol>
      </Section>

      <Section title="Questions to try" id="questions">
        <ul>
          {QUESTIONS.map((q) => (
            <li key={q} className="border-b border-line py-3 text-quote text-ink">
              &ldquo;{q}&rdquo;
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Good to know" id="good-to-know">
        <ul className="max-w-text list-disc space-y-2 pl-5 text-body text-ink">
          <li>Add it once on the web or the desktop app, and it also works in the Claude app on your phone.</li>
          <li>On Claude&rsquo;s free plan you can add one custom connector. This can be it.</li>
          <li>
            Other apps that take an MCP server address, such as Claude Code, can use the same address:{" "}
            <span translate="no" className="break-all">
              {MCP_URL}
            </span>
            {isOn("agentsPage") && (
              <>
                {" "}
                <a href="/agents" className={LINK}>
                  Building an AI agent?
                </a>
              </>
            )}
          </li>
          <li>
            Claude sends Eidolum only what it looks up, such as a name or a stock symbol, not your chat.{" "}
            <OldLink path="/privacy#ai-plugin">Privacy</OldLink>
          </li>
          <li>Eidolum reports what was said and what happened. It is not investment advice.</li>
        </ul>
      </Section>
    </>
  );
}
