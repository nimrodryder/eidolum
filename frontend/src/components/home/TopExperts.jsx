import { Link } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import RankNumber from '../RankNumber';
import PlatformBadge from '../PlatformBadge';
import InfoTip from '../InfoTip';
import { pctWhole } from '../../constants/plainWords';

// Homepage "Top experts" (simple mode, 2026-12-14 trust fixes).
//
// One number per expert, the same one the Experts list ranks by: how much
// their up calls beat the S&P 500. "Right N of M" sits under it in plain
// gray, as a fact, never in red. The API already leaves out anyone right on
// half their checked calls or fewer (routers/leaderboard.homepage_top_experts).
// When the API had to fall back to the accuracy ranking, the main number is
// how often they were right instead.
export default function TopExperts({ experts }) {
  if (!experts || experts.length === 0) return null;
  const byAlpha = experts[0]?.ranked_by === 'alpha';

  return (
    <section className="mb-6" data-testid="top-experts">
      <div className="mb-4">
        <h2 className="text-sm sm:text-base font-bold text-text-primary">Top experts</h2>
        <p className="text-xs sm:text-sm text-text-secondary mt-1">
          {byAlpha
            ? 'Ranked by how much their up calls beat the S&P 500, 3 months after each call, over the last 2 years.'
            : 'Ranked by how often their calls came true.'}
        </p>
      </div>
      <ol className="card p-0 divide-y divide-border overflow-hidden">
        {experts.map((f) => {
          const checked = f.evaluated_predictions || f.scored_count || 0;
          const right = f.correct_predictions || 0;
          const url = f.slug ? `/analyst/${f.slug}` : `/forecaster/${f.id}`;
          const beat = Number(f.alpha);
          return (
            <li key={f.id}>
              <Link to={url} className="flex items-center gap-3 px-4 py-3 hover:bg-surface-2/30 transition-colors">
                <RankNumber rank={f.rank} />
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="font-medium text-sm text-text-primary truncate">{f.name}</span>
                    <PlatformBadge platform={f.platform || 'institutional'} />
                  </div>
                  <div className="text-xs text-muted">
                    {f.firm ? `${f.firm} · ` : ''}Right on {right} of {checked} checked calls
                  </div>
                </div>
                <div className="text-right shrink-0">
                  {byAlpha && Number.isFinite(beat) ? (
                    <>
                      <div className={`font-mono tnum text-base font-semibold ${beat >= 0 ? 'text-positive' : 'text-negative'}`}>
                        {pctWhole(beat, true)}
                      </div>
                      <div className="text-[11px] text-muted">vs S&amp;P 500</div>
                    </>
                  ) : (
                    <>
                      <div className="font-mono tnum text-base font-semibold text-text-primary">
                        {pctWhole(f.accuracy_rate)}
                      </div>
                      <div className="text-[11px] text-muted">right</div>
                    </>
                  )}
                </div>
              </Link>
            </li>
          );
        })}
      </ol>
      <div className="flex items-center justify-center gap-1 mt-3">
        <Link to="/leaderboard" className="text-accent text-sm font-medium inline-flex items-center gap-1">
          See all experts <ArrowRight className="w-3.5 h-3.5" />
        </Link>
        <InfoTip term="alpha" size={12} />
      </div>
    </section>
  );
}
