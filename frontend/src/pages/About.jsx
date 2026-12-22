import { Link } from 'react-router-dom';
import { Play, CheckCircle2, Lock, RefreshCw, ExternalLink } from 'lucide-react';
import Footer from '../components/Footer';
import DataFreshness from '../components/DataFreshness';
import useSEO from '../hooks/useSEO';
import { FOUNDER } from '../constants/about';

// "Who we are": who runs Eidolum and how anyone can check our numbers.
// Founder photo and bio come from constants/about.js and are left out while
// they are empty.

function Point({ icon: Icon, title, children }) {
  return (
    <div className="card py-4">
      <div className="flex items-start gap-3">
        <Icon className="w-5 h-5 text-accent shrink-0 mt-0.5" aria-hidden="true" />
        <div>
          <h3 className="font-semibold text-sm mb-1">{title}</h3>
          <p className="text-sm text-text-secondary leading-relaxed">{children}</p>
        </div>
      </div>
    </div>
  );
}

export default function About() {
  useSEO({
    title: 'Who We Are | Eidolum',
    description: 'Who runs Eidolum, and how you can check every number: a link to where each call was made, results checked against real prices, and a sealed record.',
  });

  return (
    <div>
      <div className="max-w-3xl mx-auto px-4 sm:px-6 py-10 sm:py-16">

        <section className="mb-10">
          <h1 className="font-bold text-2xl sm:text-3xl mb-4">Who we are</h1>
          <p className="text-text-secondary text-base leading-relaxed">
            Eidolum checks what stock experts say against what the stock really did.
            Wall Street analysts, YouTube channels and X accounts are all checked the same way,
            so you can see who is usually right before you listen to them.
          </p>
        </section>

        <section className="mb-10">
          <div className="card py-5">
            <div className="flex items-start gap-4">
              {FOUNDER.photo && (
                <img
                  src={FOUNDER.photo}
                  alt={FOUNDER.name}
                  className="w-20 h-20 rounded-full object-cover shrink-0"
                  loading="lazy"
                />
              )}
              <div className="min-w-0">
                <div className="text-[11px] text-muted uppercase tracking-wider mb-1">{FOUNDER.role}</div>
                <h2 className="font-semibold text-lg mb-2">{FOUNDER.name}</h2>
                {FOUNDER.bio && (
                  <p className="text-sm text-text-secondary leading-relaxed mb-3">{FOUNDER.bio}</p>
                )}
                <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
                  {FOUNDER.links.map(l => (
                    <a
                      key={l.href}
                      href={l.href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-accent hover:underline"
                    >
                      <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" /> {l.label}
                    </a>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </section>

        <section className="mb-10">
          <h2 className="font-bold text-xl sm:text-2xl mb-4" style={{ color: '#D4A843' }}>
            Don&apos;t trust us. Check us.
          </h2>
          <div className="space-y-3">
            <Point icon={Play} title="See where each call was made">
              Next to a call you&apos;ll find a link to the video at the exact second, the post on X,
              or the article. If we have no link to that exact call, we don&apos;t show one.
            </Point>
            <Point icon={CheckCircle2} title="Checked against real prices">
              When a call&apos;s time is up, we compare it with the real stock price and mark it
              right, close or wrong. <Link to="/how-it-works" className="text-accent hover:underline">How we check</Link>
            </Point>
            {/* 2026-12-15: the seal started on 9 Dec 2026. It shows any change
                made after that date; it cannot show that older calls were saved
                on the day they were made, so the page must not say so. */}
            <Point icon={Lock} title="Sealed since 9 December 2026">
              On 9 December 2026 we sealed every call we had. New calls are sealed in groups,
              sometimes days after they come in. Since then, nobody, including us, can change a
              sealed call without it showing. The seal does not prove when older calls were first
              saved. Calls corrected after sealing are counted in public. <Link to="/record" className="text-accent hover:underline">See the sealed record</Link>
            </Point>
            <Point icon={RefreshCw} title="You can see how fresh the data is">
              We show when results were last checked and the date of the newest call from each source.
            </Point>
          </div>
          <DataFreshness align="left" className="mt-4" />
        </section>

        <section className="mb-4">
          <p className="text-xs text-muted leading-relaxed">
            Eidolum reports how past calls turned out. It is not investment advice and does not
            tell you what to buy or sell.
          </p>
        </section>
      </div>

      <Footer />
    </div>
  );
}
