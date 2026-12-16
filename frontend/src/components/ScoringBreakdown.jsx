import { useState } from 'react';
import { ChevronDown, Check, X, Minus } from 'lucide-react';
import { formatDate } from '../utils/formatDate';
import { OUTCOME_TEXT, pw, pctWhole } from '../constants/plainWords';

function formatWindowLabel(d) {
  if (d <= 1) return '1-day';
  if (d <= 7) return '1-week';
  if (d <= 14) return '2-week';
  if (d <= 30) return '1-month';
  if (d <= 90) return '3-month';
  if (d <= 180) return '6-month';
  return '1-year';
}

const OUTCOME_STYLES = {
  correct: { label: OUTCOME_TEXT.hit, color: 'text-positive', icon: Check },
  hit: { label: OUTCOME_TEXT.hit, color: 'text-positive', icon: Check },
  near: { label: OUTCOME_TEXT.near, color: 'text-warning', icon: Minus },
  incorrect: { label: OUTCOME_TEXT.miss, color: 'text-negative', icon: X },
  miss: { label: OUTCOME_TEXT.miss, color: 'text-negative', icon: X },
};

export default function ScoringBreakdown({ prediction: p }) {
  const [open, setOpen] = useState(false);

  // Only show for scored predictions
  if (!p.outcome || p.outcome === 'pending') return null;

  const entry = p.entry_price;
  const target = p.target_price;
  const ret = p.actual_return;
  const dir = p.direction || 'bullish';
  const outcome = p.outcome;
  const windowDays = p.window_days || p.evaluation_window_days || 90;
  const spyReturn = p.sp500_return ?? p.spy_return;
  const alpha = p.alpha;

  const style = OUTCOME_STYLES[outcome] || OUTCOME_STYLES.incorrect;
  const Icon = style.icon;

  // actual_return is the call's gain, not the stock's move: a "down" call
  // whose stock fell 10% arrives as +10. `move` is what the stock did.
  // (2026-12-15: this panel said "It went up 10%" for that stock.)
  const move = ret == null ? null : (dir === 'bearish' ? -ret : ret);
  const evalPrice = entry && move != null ? entry * (1 + move / 100) : null;

  return (
    <div className="mt-1.5">
      <button
        onClick={() => setOpen(!open)}
        className="flex items-center gap-1 text-[10px] text-muted hover:text-text-secondary transition-colors"
      >
        <span>{pw('How did we check this?', 'How was this scored?')}</span>
        <ChevronDown className={`w-3 h-3 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>

      {open && (
        <div className="mt-2 bg-surface-2 border border-border/50 rounded-lg p-3 text-xs font-mono space-y-1.5">
          <div className="flex items-center gap-1.5 mb-2">
            <Icon className={`w-3.5 h-3.5 ${style.color}`} />
            <span className={`font-bold ${style.color}`}>{style.label}</span>
            <span className="text-muted font-sans">— How we checked</span>
          </div>

          {/* Direction */}
          <Row label="Direction" value={
            dir === 'bullish' ? 'Up (expects the price to rise)' :
            dir === 'bearish' ? 'Down (expects the price to fall)' :
            'Hold (expects the price to stay about the same)'
          } />

          {/* Entry price */}
          {entry != null && (
            <Row label="Price then" value={`$${entry.toFixed(2)}`} sub={p.prediction_date ? `on ${formatDate(p.prediction_date)}` : null} />
          )}

          {/* Target price */}
          {target != null && (
            <Row label="Expected price" value={`$${target.toFixed(2)}`} sub={
              entry ? `${pctWhole((target - entry) / entry * 100, true)} from price then` : null
            } />
          )}

          {/* Eval price */}
          {evalPrice != null && (
            <Row label="Price at check" value={`$${evalPrice.toFixed(2)}`} sub={
              p.evaluation_date ? `on ${formatDate(p.evaluation_date)}` : null
            } />
          )}

          {/* Window */}
          <Row label="Checked after" value={`${windowDays} days`} />

          {/* Tolerance + scoring logic */}
          <div className="border-t border-border/30 pt-1.5 mt-1.5">
            {(() => {
              const TOLERANCE = { 1: 2, 7: 3, 14: 4, 30: 5, 90: 5, 180: 7, 365: 10 };
              const MIN_MOV = { 1: 0.5, 7: 1, 14: 1.5, 30: 2, 90: 2, 180: 3, 365: 4 };
              const keys = Object.keys(TOLERANCE).map(Number).sort((a, b) => a - b);
              const tol = (() => { for (const k of keys) { if (windowDays <= k) return TOLERANCE[k]; } return 10; })();
              const minMov = (() => { for (const k of keys) { if (windowDays <= k) return MIN_MOV[k]; } return 4; })();

              if (dir === 'neutral') {
                const absRet = Math.abs(ret || 0);
                return (
                  <>
                    <Row label={`${OUTCOME_TEXT.hit} if it moves`} value="less than 5%" />
                    <Row label={`${OUTCOME_TEXT.near} if it moves`} value="5% to 10%" />
                    <Row label="It moved" value={pctWhole(absRet)} className={absRet <= 5 ? 'text-positive' : absRet <= 10 ? 'text-warning' : 'text-negative'} />
                    <div className="pt-1">
                      <span className={`text-xs font-sans font-medium ${style.color}`}>
                        {outcome === 'hit' || outcome === 'correct'
                          ? `It stayed about the same (moved ${pctWhole(absRet)}) → ${OUTCOME_TEXT.hit}`
                          : outcome === 'near'
                          ? `It moved a bit (${pctWhole(absRet)}) → ${OUTCOME_TEXT.near}`
                          : `It moved a lot (${pctWhole(absRet)}) → ${OUTCOME_TEXT.miss}`}
                      </span>
                    </div>
                  </>
                );
              }

              if (target != null && entry != null) {
                const targetLow = target * (1 - tol / 100);
                const targetHigh = target * (1 + tol / 100);
                const targetDist = evalPrice ? Math.abs(evalPrice - target) / target * 100 : null;
                const reached = dir === 'bullish' ? (evalPrice >= target) : (evalPrice <= target);
                const withinTol = targetDist != null && targetDist <= tol;
                const rightDir = ret > 0;          // gain > 0 = moved the way they said
                const enoughMove = ret >= minMov;

                return (
                  <>
                    <Row label={`${OUTCOME_TEXT.hit} if it ends between`} value={`$${targetLow.toFixed(0)} and $${targetHigh.toFixed(0)}`} sub={`${tol}% room around the expected price, for a ${formatWindowLabel(windowDays)} call`} />
                    <Row label={`${OUTCOME_TEXT.near} if it moves the right way`} value={`at least ${minMov}%`} />
                    {evalPrice && <Row label="Price at check" value={`$${evalPrice.toFixed(2)} (${pctWhole(targetDist)} away from $${target.toFixed(0)})`} />}
                    <div className="pt-1">
                      <span className={`text-xs font-sans font-medium ${style.color}`}>
                        {reached
                          ? `Price $${evalPrice?.toFixed(2)} reached the expected $${target.toFixed(0)} → ${OUTCOME_TEXT.hit}`
                          : withinTol
                          ? `Price $${evalPrice?.toFixed(2)} ended between $${targetLow.toFixed(0)} and $${targetHigh.toFixed(0)} → ${OUTCOME_TEXT.hit}`
                          : enoughMove
                          ? `It moved the right way (${pctWhole(Math.abs(move))}) but did not get close enough to $${target.toFixed(0)} → ${OUTCOME_TEXT.near}`
                          : !rightDir
                          ? `It moved the wrong way (${pctWhole(move, true)}) → ${OUTCOME_TEXT.miss}`
                          : `It moved the right way, but less than ${minMov}% → ${OUTCOME_TEXT.miss}`}
                      </span>
                    </div>
                  </>
                );
              }

              // Direction only
              return (
                <>
                  <Row label="Question" value={`Did the stock go ${dir === 'bullish' ? 'up' : 'down'}?`} />
                  {move != null && <Row label="It moved" value={pctWhole(move, true)} className={ret >= 0 ? 'text-positive' : 'text-negative'} />}
                  <div className="pt-1">
                    <span className={`text-xs font-sans font-medium ${style.color}`}>
                      {outcome === 'hit' || outcome === 'correct'
                        ? `It went ${move >= 0 ? 'up' : 'down'} ${pctWhole(Math.abs(move || 0))}, the way they said → ${OUTCOME_TEXT.hit}`
                        : `It went ${move >= 0 ? 'up' : 'down'} ${pctWhole(Math.abs(move || 0))}, the other way → ${OUTCOME_TEXT.miss}`}
                    </span>
                  </div>
                </>
              );
            })()}
          </div>

          {/* Return + Alpha */}
          {ret != null && (
            <div className="border-t border-border/30 pt-1.5 mt-1.5">
              <Row label="Gain for this call" value={pctWhole(ret, true)}
                className={ret >= 0 ? 'text-positive' : 'text-negative'} />
              {spyReturn != null && (
                <Row label="S&P 500 same period" value={pctWhole(spyReturn, true)} className="text-text-secondary" />
              )}
              {alpha != null && (
                <Row label="Beat S&P 500 by" value={pctWhole(alpha, true)}
                  className={alpha >= 0 ? 'text-positive' : 'text-negative'}
                  sub={alpha >= 0 ? 'Did better than the S&P 500' : 'Did worse than the S&P 500'} />
              )}
            </div>
          )}

          <p className="text-[9px] text-muted font-sans italic pt-1">
            {pw('Checked automatically with real market prices.', 'Scored automatically. Entry and evaluation prices from market data.')}
          </p>
        </div>
      )}
    </div>
  );
}

function Row({ label, value, sub, className = 'text-text-primary' }) {
  return (
    <div className="flex items-baseline justify-between gap-2">
      <span className="text-muted font-sans shrink-0">{label}</span>
      <div className="text-right">
        <span className={className}>{value}</span>
        {sub && <span className="text-muted font-sans text-[9px] ml-1">{sub}</span>}
      </div>
    </div>
  );
}
