import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Mail } from 'lucide-react';
import { getGlobalStats } from '../../api';

// Top of the homepage (simple mode): say in one breath what the site gives you.
// Wording approved by Nimrod 2026-12-09. The count is live (/api/stats/global)
// and rounded DOWN (to 10,000 from 100,000 up, e.g. 730,530 -> 730,000), so
// the claim is never larger than the real number.
// It reports what others recommend; it never tells the reader what to buy.
export default function WhatYouGet() {
  const [total, setTotal] = useState(null);

  useEffect(() => {
    let alive = true;
    getGlobalStats()
      .then(s => { if (alive) setTotal(s?.total_predictions || null); })
      .catch(() => {});
    return () => { alive = false; };
  }, []);

  const step = total >= 100000 ? 10000 : total >= 10000 ? 1000 : 100;
  const count = total ? `${(Math.floor(total / step) * step).toLocaleString('en-US')} ` : '';

  return (
    <section className="pt-6 sm:pt-14 pb-2 sm:pb-6 text-center" data-testid="what-you-get">
      <h1
        className="headline-serif text-accent mb-4"
        style={{ fontSize: 'clamp(2.1rem, 6vw, 3.8rem)', lineHeight: 1.08 }}
      >
        Who&rsquo;s actually right about stocks?
      </h1>
      <p className="text-text-secondary text-base sm:text-lg leading-relaxed max-w-2xl mx-auto">
        We track {count}predictions from Wall Street analysts, YouTubers and X, and score every one
        against the real market. See who to trust, and what the best ones are buying.
      </p>
      {/* 2026-12-15 review: this was the page's only big button, so on a
          phone it pushed the search (the main action) off the first screen.
          It stays, as a plain link; the search now comes right after. */}
      <Link
        to="/investor#weekly-email"
        className="inline-flex items-center gap-1.5 mt-4 min-h-[44px] text-sm text-text-secondary underline underline-offset-4 hover:text-accent"
      >
        <Mail className="w-4 h-4" aria-hidden="true" /> Weekly email: calls from the forecasters with the best record
      </Link>
    </section>
  );
}
