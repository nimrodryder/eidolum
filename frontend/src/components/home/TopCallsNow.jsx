import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getSimpleTopPicks } from '../../api';
import { Direction, expertHref } from '../simple/SimpleBits';

// Homepage block: "what are the most accurate experts calling right now?"
// It is the question people actually ask ("what's the best stock to buy?"),
// answered the only way Eidolum can: what the top-ranked experts are saying,
// how many of them agree, and who they are. Never a recommendation.
// Data: GET /api/simple/top-picks (backend/routers/simple_views.py): experts
// on the leaderboard whose picks beat the S&P 500, their open calls from the
// last 6 months, stocks where 2+ of them made the same call.
// Hidden when there is nothing to show or the request fails.
export default function TopCallsNow() {
  const [picks, setPicks] = useState(null);

  useEffect(() => {
    let alive = true;
    getSimpleTopPicks()
      .then(r => { if (alive) setPicks(Array.isArray(r?.picks) ? r.picks : []); })
      .catch(() => { if (alive) setPicks([]); });
    return () => { alive = false; };
  }, []);

  if (!picks || picks.length === 0) return null;

  return (
    <section className="max-w-2xl mx-auto mt-2 mb-8 text-left" data-testid="top-calls-now">
      <h2 className="text-[17px] font-semibold text-text-primary">What the top-ranked forecasters are calling now</h2>
      <p className="mt-1 text-[13px] text-text-secondary">
        Stocks where 2 or more forecasters from the top of our leaderboard made the same call in the last 6 months.
      </p>
      <div className="mt-3 border-t border-border">
        {picks.slice(0, 5).map(p => {
          const names = (p.experts || []).filter(e => e && e.name).slice(0, 2);
          return (
            <div key={p.ticker} className="flex items-center gap-3 py-3 border-b border-border min-h-[60px]">
              <div className="flex-1 min-w-0">
                <Link to={`/asset/${p.ticker}`} className="block text-[15px] font-semibold text-text-primary hover:text-accent">
                  {p.ticker}
                  {p.company_name ? <span className="text-[13px] font-normal text-text-secondary"> · {p.company_name}</span> : null}
                </Link>
                {names.length > 0 && (
                  <div className="text-[13px] text-text-secondary truncate">
                    {names.map((e, i) => (
                      <span key={e.id ?? e.name}>
                        {i > 0 ? ', ' : ''}
                        <Link to={expertHref(e)} className="hover:text-accent">{e.name}</Link>
                      </span>
                    ))}
                    {p.agree > names.length ? ` +${p.agree - names.length} more` : ''}
                  </div>
                )}
              </div>
              <Link to={`/asset/${p.ticker}`} className="text-right shrink-0">
                <div className="text-[15px]"><Direction dir={p.verdict} /></div>
                <div className="text-[13px] text-text-secondary">{p.agree} of {p.total} top forecasters</div>
              </Link>
            </div>
          );
        })}
      </div>
      <p className="mt-2 text-[12px] text-text-secondary">
        This is what they are saying, not advice. A good track record does not make the next call right.
      </p>
    </section>
  );
}
