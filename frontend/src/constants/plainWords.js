import { SIMPLE_MODE } from '../config/uiSwitches';

// Plain words for call results and directions (simple mode, 2026-12).
// Trader jargon (HIT / MISS / BULL / BEAR) becomes everyday words, and every
// colored label also carries a symbol, so meaning never depends on color.
//
// OUTCOME_TEXT is for spots that already draw their own check / x icon;
// OUTCOME_WORD carries the symbol in the text itself.

export const OUTCOME_TEXT = SIMPLE_MODE
  ? { hit: 'Right', correct: 'Right', near: 'Close', miss: 'Wrong', incorrect: 'Wrong', pending: 'Open' }
  : { hit: 'HIT', correct: 'HIT', near: 'NEAR', miss: 'MISS', incorrect: 'MISS', pending: 'PENDING' };

export const OUTCOME_WORD = SIMPLE_MODE
  ? { hit: '✓ Right', correct: '✓ Right', near: '≈ Close', miss: '✗ Wrong', incorrect: '✗ Wrong', pending: 'Open' }
  : OUTCOME_TEXT;

export const DIRECTION_WORD = SIMPLE_MODE
  ? { bullish: '↑ Up', bearish: '↓ Down', neutral: '→ Hold' }
  : { bullish: 'BULL', bearish: 'BEAR', neutral: 'HOLD' };

// Long form used in headlines ("BULLISH" before).
export const DIRECTION_LONG = SIMPLE_MODE
  ? { bullish: '↑ Says up', bearish: '↓ Says down', neutral: '→ Says hold' }
  : { bullish: 'BULLISH', bearish: 'BEARISH', neutral: 'NEUTRAL' };

export const directionWord = (d) => DIRECTION_WORD[d] || DIRECTION_WORD.bearish;

// Title-case text for spots that already draw an up/down icon.
export const DIRECTION_PLAIN = SIMPLE_MODE
  ? { bullish: 'Up', bearish: 'Down', neutral: 'Hold' }
  : { bullish: 'Bullish', bearish: 'Bearish', neutral: 'Hold' };

// One symbol for round result chips (onboarding, how-it-works).
export const OUTCOME_SHORT = SIMPLE_MODE
  ? { hit: '✓', correct: '✓', near: '≈', miss: '✗', incorrect: '✗' }
  : { hit: 'HIT', correct: 'HIT', near: 'NEAR', miss: 'MISS', incorrect: 'MISS' };

// Calls kept on the site but left out of every score (evaluation_deferred with
// one of these reasons). Any other deferred reason keeps the long-term label.
export const UNSCORED_LABEL = {
  no_date: 'No date given, not scored',
  fair_value: 'Fair value, not scored',
};
export const unscoredLabel = (p) =>
  (p && p.evaluation_deferred && UNSCORED_LABEL[p.evaluation_deferred_reason]) || null;

// Plain-words sweep (2026-12): pick the everyday wording in simple mode.
export const pw = (simple, original) => (SIMPLE_MODE ? simple : original);

// "365d window" -> "1 year". Used where a call's checking period is shown.
export function plainDays(days) {
  const d = Number(days);
  if (!Number.isFinite(d) || d <= 0) return '';
  if (d % 365 === 0) return `${d / 365} year${d === 365 ? '' : 's'}`;
  if (d >= 28 && d % 30 === 0) return `${d / 30} month${d === 30 ? '' : 's'}`;
  if (d % 7 === 0 && d < 28) return `${d / 7} week${d === 7 ? '' : 's'}`;
  return `${d} days`;
}

// A percent "right" is good from 50% up in simple mode (was 60%).
export const GOOD_PCT = SIMPLE_MODE ? 50 : 60;

// Percent shown as an exact whole number (Nimrod, 2026-12-09): 53.6 -> 54,
// -0.3 -> 0. Leaves non-numbers (null, '—') as they are.
export function wp(v) {
  const n = Number(v);
  if (v == null || v === '' || !Number.isFinite(n)) return v;
  const r = Math.round(n);
  return Object.is(r, -0) ? 0 : r;
}

// Percent text as a whole number with "%": 4.6 -> "5%", -0.3 -> "<1%" (a tiny
// move never reads as "0%"). sign=true adds "+" for gains.
export function pctWhole(v, sign = false) {
  const n = Number(v);
  if (v == null || v === '' || !Number.isFinite(n)) return '\u2014';
  const a = Math.abs(n);
  const s = n < 0 ? '-' : (sign && n > 0 ? '+' : '');
  if (a > 0 && a < 0.5) return `${s}<1%`;
  return `${s}${Math.round(a)}%`;
}
