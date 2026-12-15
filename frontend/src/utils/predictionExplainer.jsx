import { wp } from '../constants/plainWords';
/**
 * Translates analyst jargon into plain English and adds glossary tooltips.
 * Used by PredictionCard, EvidenceCard, and PredictionRow.
 */
import { SIMPLE_MODE } from '../config/uiSwitches';
import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getTickerPrice } from '../api';

// ── Glossary: analyst terms → plain-English tooltips ────────────────────────
const GLOSSARY = [
  { pattern: /\bunderweight\b/gi, label: 'Underweight', tip: 'The analyst thinks this stock will do worse than the market. Close to "Sell".' },
  { pattern: /\boverweight\b/gi, label: 'Overweight', tip: 'The analyst thinks this stock will do better than the market. Close to "Buy".' },
  { pattern: /\boutperform\b/gi, label: 'Outperform', tip: 'The analyst thinks this stock will do better than the market.' },
  { pattern: /\bunderperform\b/gi, label: 'Underperform', tip: 'The analyst thinks this stock will do worse than the market. Close to "Sell".' },
  { pattern: /\bequal[\s-]?weight\b/gi, label: 'Equal-Weight', tip: 'The analyst thinks this stock will do about as well as the market. Close to "Hold".' },
  { pattern: /\bmarket[\s-]?perform\b/gi, label: 'Market Perform', tip: 'The analyst thinks this stock will do about as well as the market. Close to "Hold".' },
  { pattern: /\bsector[\s-]?perform\b/gi, label: 'Sector Perform', tip: 'The analyst thinks this stock will do about as well as similar companies. Close to "Hold".' },
  { pattern: /\bstrong buy\b/gi, label: 'Strong Buy', tip: 'The analyst is very sure the stock will go up, much more than the market.' },
  { pattern: /\bstrong sell\b/gi, label: 'Strong Sell', tip: 'The analyst is very sure the stock will do much worse than the market.' },
  { pattern: /\binitiates?[\s_]coverage[\s_]?on\b/gi, label: 'Initiates Coverage', tip: 'The analyst gives an opinion on this stock for the first time.' },
  { pattern: /\binitiates?[\s_]coverage\b/gi, label: 'Initiates Coverage', tip: 'The analyst gives an opinion on this stock for the first time.' },
  { pattern: /\bstarted coverage\b/gi, label: 'Started Coverage', tip: 'The analyst gives an opinion on this stock for the first time.' },
  { pattern: /\bmaintains\b/gi, label: 'Maintains', tip: 'The analyst still says the same thing as before.' },
  { pattern: /\breiterates?\b/gi, label: 'Reiterates', tip: 'The analyst still says the same thing as before. Nothing changed.' },
  { pattern: /\breaffirms?\b/gi, label: 'Reaffirms', tip: 'The analyst still says the same thing as before. Nothing changed.' },
  { pattern: /\bdowngrades?\b/gi, label: 'Downgrades', tip: 'The analyst lowered their rating. They became more negative.' },
  { pattern: /\bupgrades?\b/gi, label: 'Upgrades', tip: 'The analyst raised their rating. They became more positive.' },
  { pattern: /\bPT\b/g, label: 'PT', tip: 'The price the analyst thinks the stock will reach.' },
  { pattern: /\bprice target\b/gi, label: 'Price Target', tip: 'The price the analyst thinks the stock will reach.' },
  { pattern: /\btarget:\s?\$/gi, label: 'Target: $', tip: 'The price the analyst thinks the stock will reach.' },
];

/**
 * Wrap glossary terms in the text with tooltip spans.
 * Returns an array of React elements.
 */
export function annotateContext(text, ticker = null) {
  if (!text) return null;

  // Find all glossary matches with their positions
  const matches = [];
  for (const entry of GLOSSARY) {
    let m;
    const regex = new RegExp(entry.pattern.source, entry.pattern.flags);
    while ((m = regex.exec(text)) !== null) {
      const overlaps = matches.some(
        (existing) => m.index < existing.end && m.index + m[0].length > existing.start
      );
      if (!overlaps) {
        matches.push({ start: m.index, end: m.index + m[0].length, original: m[0], type: 'glossary', tip: entry.tip });
      }
    }
  }

  // Also match the ticker symbol as a link
  if (ticker) {
    const tickerRegex = new RegExp(`\\b${ticker}\\b`, 'g');
    let m;
    while ((m = tickerRegex.exec(text)) !== null) {
      const overlaps = matches.some(
        (existing) => m.index < existing.end && m.index + m[0].length > existing.start
      );
      if (!overlaps) {
        matches.push({ start: m.index, end: m.index + m[0].length, original: m[0], type: 'ticker' });
      }
    }
  }

  if (matches.length === 0) return text;

  matches.sort((a, b) => a.start - b.start);

  const parts = [];
  let cursor = 0;
  for (const match of matches) {
    if (match.start > cursor) {
      parts.push(text.slice(cursor, match.start));
    }
    if (match.type === 'ticker') {
      parts.push(
        <Link key={`t${match.start}`} to={`/ticker/${match.original}`}
          className="font-semibold hover:underline" style={{ color: '#D4A843' }}>
          {match.original}
        </Link>
      );
    } else {
      parts.push(
        <span key={match.start} className="glossary-term" data-tip={match.tip}>
          {match.original}
        </span>
      );
    }
    cursor = match.end;
  }
  if (cursor < text.length) {
    parts.push(text.slice(cursor));
  }

  return parts;
}

/**
 * Generate a simple one-line explanation of what the prediction means.
 * Handles the nuance of rating action vs price target direction.
 *
 * The "(currently $X, +Y%)" parenthetical MUST be computed from the
 * live price, not the entry price — otherwise it shows stale prose
 * like "Target $31 (currently $25)" while the stock is actually at
 * $17.85. If no live price is available, we omit the parenthetical
 * entirely rather than fabricating a fake "current" from entry.
 */
export function simpleExplainer(prediction, currentPrice = null) {
  const p = prediction;
  const ticker = p.ticker || '';
  const entry = p.entry_price;
  const target = p.target_price;
  const context = (p.exact_quote || p.context || '').toLowerCase();
  const callType = (p.call_type || '').toLowerCase();

  const isUpgrade = callType === 'upgrade' || /upgrade/i.test(context);
  const isDowngrade = callType === 'downgrade' || /downgrade/i.test(context);
  const isInitiate = callType === 'new_coverage' || /initiat|started coverage/i.test(context);
  const isMaintain = /maintain|reiterat|reaffirm/i.test(context);

  // Extract rating from context (e.g. "downgrades neutral" → "Neutral")
  const ratingMatch = context.match(/(?:to|with)\s+(buy|sell|hold|neutral|outperform|underperform|overweight|underweight|equal[\s-]?weight|market[\s-]?perform|strong buy|strong sell)/i);
  const rating = ratingMatch ? ratingMatch[1].replace(/[\s-]+/g, ' ').trim() : '';
  const ratingCap = rating ? rating.charAt(0).toUpperCase() + rating.slice(1) : '';

  const livePrice = (typeof currentPrice === 'number' && currentPrice > 0) ? currentPrice : null;

  // A hold call with a target is explained as a hold (below), not as up or
  // down from where the target happens to sit.
  if (target && (p.direction || '').toLowerCase() !== 'neutral') {
    // Price math uses the live price when available; we only fall back to
    // entry to decide directional copy (bullish/bearish) — never to claim
    // it's the current price.
    // The "(currently $X, +Y%)" parenthetical was redundant — the current
    // price is already shown at the top of the ticker page. Removing it
    // to keep explainer copy shorter and more scannable.
    let priceInfo = `Expected price $${target.toFixed(0)}`;
    // No price to compare with: fall back to the call's own direction (a down
    // call used to read "Sees upside").
    // Up or down is about the call itself: the target against the price
    // when the call was made (entry), never against today's price. Using
    // today's price turned an Up call whose stock had since passed its
    // target into "will go down" (ELF, 2026-12-15 review). The stored
    // direction wins when there is one, so this line always matches the
    // Up/Down badge next to it.
    const stated = (p.direction || '').toLowerCase();
    const targetAbove = entry && entry > 0 ? target > entry : (livePrice ? target > livePrice : stated !== 'bearish');
    const saysUp = stated === 'bullish' ? true : stated === 'bearish' ? false : targetAbove;

    // CASE 1: Downgrade but target ABOVE current (less optimistic, still sees upside)
    if (isDowngrade && targetAbove) {
      return `In simple terms: Less positive on ${ticker}, but still expects a rise. ${ratingCap ? `Lowered rating to ${ratingCap}. ` : ''}${priceInfo}`;
    }
    // CASE 2: Upgrade but target BELOW current (more positive, but target still below)
    if (isUpgrade && !targetAbove) {
      return `In simple terms: More positive on ${ticker}, but the target is still below the price when the call was made. ${ratingCap ? `Raised rating to ${ratingCap}. ` : ''}${priceInfo}`;
    }
    // CASE 3: Downgrade and target BELOW current (straightforward bearish)
    if (isDowngrade && !targetAbove) {
      return `In simple terms: Expects ${ticker} to go down. Lowered the rating. ${priceInfo}`;
    }
    // CASE 4: Upgrade and target ABOVE current (straightforward bullish)
    if (isUpgrade && targetAbove) {
      return `In simple terms: Expects ${ticker} to go up. Raised the rating. ${priceInfo}`;
    }
    // CASE 5: Maintains with target
    if (isMaintain) {
      return `In simple terms: Still ${saysUp ? 'positive' : 'cautious'} on ${ticker}. Same rating as before. ${priceInfo}`;
    }
    // CASE 6: Initiates coverage
    if (isInitiate) {
      return `In simple terms: First opinion on ${ticker}${ratingCap ? `: ${ratingCap}` : ''}. ${priceInfo}`;
    }
    // Default with target
    return `In simple terms: Expects ${ticker} to go ${saysUp ? 'up' : 'down'}. ${priceInfo}`;
  }

  // No price target — directional only
  const direction = (p.direction || '').toLowerCase();
  if (direction === 'bullish') {
    if (isUpgrade) return `In simple terms: Turned more positive on ${ticker}, expects it to go up`;
    if (isInitiate) return `In simple terms: First opinion on ${ticker}: expects it to go up`;
    if (isMaintain) return `In simple terms: Still positive on ${ticker}, expects it to go up`;
    return `In simple terms: Positive on ${ticker}, expects it to go up`;
  }
  if (direction === 'bearish') {
    if (isDowngrade) return `In simple terms: Turned more negative on ${ticker}, expects it to go down`;
    if (isInitiate) return `In simple terms: First opinion on ${ticker}: expects it to go down`;
    if (isMaintain) return `In simple terms: Still negative on ${ticker}, expects it to go down`;
    return `In simple terms: Negative on ${ticker}, expects it to go down`;
  }
  if (direction === 'neutral') {
    if (target && entry && entry > 0) {
      const pctChange = ((target - entry) / entry * 100).toFixed(1);
      const sign = target >= entry ? '+' : '';
      return `In simple terms: Says hold on ${ticker}. Expected price $${target.toFixed(0)} (${sign}${wp(pctChange)}% from $${entry.toFixed(0)}). Expects little change.`;
    }
    if (isInitiate) {
      return `In simple terms: First opinion on ${ticker}: hold${ratingCap ? ` (${ratingCap})` : ''}. Not sure it will go up or down.`;
    }
    if (isMaintain) {
      return `In simple terms: Still says hold on ${ticker}${ratingCap ? ` (${ratingCap})` : ''}. Not sure it will go up or down.`;
    }
    if (isDowngrade) {
      return `In simple terms: Lowered ${ticker} to hold${ratingCap ? ` (${ratingCap})` : ''}. Less positive than before.`;
    }
    if (isUpgrade) {
      return `In simple terms: Raised ${ticker} to hold${ratingCap ? ` (${ratingCap})` : ''}. A bit more positive than before.`;
    }
    return `In simple terms: Says hold on ${ticker}${ratingCap ? `, rated ${ratingCap}` : ''}. Expects the price to stay about the same.`;
  }

  return null;
}

/**
 * Extract a short rating change description from the context.
 * e.g. "Downgraded to Neutral" or "Upgraded to Buy"
 */
export function ratingChangeLabel(prediction) {
  const ctx = (prediction.exact_quote || prediction.context || '');
  const callType = (prediction.call_type || '').toLowerCase();

  if (callType === 'upgrade' || /upgrade/i.test(ctx)) {
    const m = ctx.match(/upgrade[sd]?\s+(?:to\s+)?(\w[\w\s-]*?)(?:\s+on\s|\s*,|\s*\.|\s+rating)/i);
    return m ? (SIMPLE_MODE ? `Raised rating to ${m[1].trim()}` : `Upgraded to ${m[1].trim()}`) : (SIMPLE_MODE ? 'Raised rating' : 'Upgraded');
  }
  if (callType === 'downgrade' || /downgrade/i.test(ctx)) {
    const m = ctx.match(/downgrade[sd]?\s+(?:to\s+)?(\w[\w\s-]*?)(?:\s+on\s|\s*,|\s*\.|\s+rating)/i);
    return m ? (SIMPLE_MODE ? `Lowered rating to ${m[1].trim()}` : `Downgraded to ${m[1].trim()}`) : (SIMPLE_MODE ? 'Lowered rating' : 'Downgraded');
  }
  if (callType === 'new_coverage' || /initiat|started coverage/i.test(ctx)) {
    const m = ctx.match(/(?:with|at)\s+(?:a\s+)?(\w[\w\s-]*?)\s+rating/i);
    return m ? (SIMPLE_MODE ? `First rating: ${m[1].trim()}` : `Initiated: ${m[1].trim()}`) : (SIMPLE_MODE ? 'First rating on this stock' : 'New coverage');
  }
  if (/maintain|reiterat|reaffirm/i.test(ctx)) {
    const m = ctx.match(/(?:maintains?|reiterates?|reaffirms?)\s+(\w[\w\s-]*?)(?:\s+on\s|\s*,|\s*\.|\s+rating)/i);
    return m ? (SIMPLE_MODE ? `Still says ${m[1].trim()}` : `Maintains ${m[1].trim()}`) : (SIMPLE_MODE ? 'Same rating as before' : 'Maintains rating');
  }
  return null;
}

// Module-level cache so that rendering N ExplainerLines for the same
// ticker (e.g. N predictions on /asset/MDWD) shares a single fetch.
// TTL is short so we never serve very-stale prices in user-facing prose.
const LIVE_PRICE_TTL_MS = 60_000;
const _priceCache = new Map(); // ticker -> { value: number|null, at: epoch_ms }
const _inflight = new Map();   // ticker -> Promise<number|null>

function fetchLivePrice(ticker) {
  if (!ticker) return Promise.resolve(null);
  const cached = _priceCache.get(ticker);
  if (cached && (Date.now() - cached.at) < LIVE_PRICE_TTL_MS) {
    return Promise.resolve(cached.value);
  }
  const pending = _inflight.get(ticker);
  if (pending) return pending;
  const p = getTickerPrice(ticker)
    .then(d => {
      const v = (d && typeof d.current_price === 'number') ? d.current_price : null;
      _priceCache.set(ticker, { value: v, at: Date.now() });
      _inflight.delete(ticker);
      return v;
    })
    .catch(() => {
      _priceCache.set(ticker, { value: null, at: Date.now() });
      _inflight.delete(ticker);
      return null;
    });
  _inflight.set(ticker, p);
  return p;
}

/**
 * Render the explainer with styled "In simple terms:" prefix.
 * Ticker symbols in the body become clickable links to /ticker/{TICKER}.
 *
 * If the caller already knows the live price (e.g. TickerDetail), it can
 * pass `currentPrice` as a prop to skip the lazy fetch. Otherwise we
 * resolve it from the shared module-level cache.
 */
export function ExplainerLine({ prediction, className = '', currentPrice = null }) {
  const ticker = prediction?.ticker || '';
  const hasTarget = prediction?.target_price != null;
  const [livePrice, setLivePrice] = useState(currentPrice);

  useEffect(() => {
    if (currentPrice != null) {
      setLivePrice(currentPrice);
      return;
    }
    // Only bother fetching when the explainer is going to render a
    // "(currently $X, +Y%)" parenthetical — i.e. when there IS a target
    // to compare against. Saves needless requests for directional-only
    // predictions.
    if (!hasTarget || !ticker) return;
    let mounted = true;
    fetchLivePrice(ticker).then(v => { if (mounted) setLivePrice(v); });
    return () => { mounted = false; };
  }, [ticker, hasTarget, currentPrice]);

  const text = simpleExplainer(prediction, livePrice);
  if (!text) return null;
  const prefix = 'In simple terms:';
  const body = text.startsWith(prefix) ? text.slice(prefix.length).trim() : text;

  // Split body around the ticker to make it a link
  let bodyEl = body;
  if (ticker && body.includes(ticker)) {
    const idx = body.indexOf(ticker);
    const before = body.slice(0, idx);
    const after = body.slice(idx + ticker.length);
    bodyEl = <>{before}<Link to={`/ticker/${ticker}`} className="font-semibold hover:underline" style={{ color: '#D4A843' }}>{ticker}</Link>{after}</>;
  }

  return (
    <p className={`text-sm leading-relaxed ${className}`} style={{ color: '#D4A843' }}>
      <span className="font-medium">In simple terms:</span>{' '}{bodyEl}
    </p>
  );
}
