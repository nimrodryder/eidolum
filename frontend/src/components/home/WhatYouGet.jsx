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
    <section className="pt-8 sm:pt-14 pb-6 sm:pb-10 text-center" data-testid="what-you-get">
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
      <Link
        to="/investor#weekly-email"
        className="btn-primary inline-flex items-center gap-2 mt-6 px-5 py-2.5 text-sm sm:text-base"
      >
        <Mail className="w-4 h-4" /> Get the top analysts&rsquo; picks every week
      </Link>
    </section>
  );
}
