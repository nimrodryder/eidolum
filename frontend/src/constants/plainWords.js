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
