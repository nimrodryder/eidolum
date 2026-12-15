import { useState } from 'react';
import { Link } from 'react-router-dom';
import { GOOD_PCT, OUTCOME_WORD, wp } from '../../constants/plainWords';

// Stock page answer (2026-12-14): "who was right about this stock before,
// and what are they saying now?" in one box at the top of the page.
//
// Data comes from /api/asset/{ticker}/consensus (already loaded by the page):
//   top    = most accurate on this stock. The API lists people with 10+
//            checked calls here, or 5+ when fewer than 3 reach 10 (decided
//            2026-12-11). Under 10 we add "few calls, could be luck".
//   few    = when nobody reaches 5: who has the most checked calls, shown
//            as counts only ("right 2 of 3"), never a percentage.
//   latest = each person's newest call on this stock (open = what they say now).
//   upBase = how often "up" calls on this stock were right: the yardstick
//            that stops "always said up on a stock that only rose" reading
//            as skill.
// It reports what people said and how it turned out; it never says what to buy.

const CAUTION_BELOW = 10;
// Rows shown before "Show N more", so the answer fits one phone screen.
const FIRST_ROWS = 3;
const YEAR_MS = 365 * 24 * 3600 * 1000;

const SOURCE_WORD = { wallst: 'Wall St analyst', youtube: 'YouTube', x: 'X' };

function when(iso, withDay = false) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleDateString('en-US', withDay
    ? { month: 'short', day: 'numeric', year: 'numeric' }
    : { month: 'short', year: 'numeric' });
}

function Dir({ d }) {
  if (d === 'bullish') return <span className="text-positive font-semibold">↑ Up</span>;
  if (d === 'bearish') return <span className="text-negative font-semibold">↓ Down</span>;
  return <span className="text-text-secondary font-semibold">→ Hold</span>;
}

function isOpen(call) {
  return call?.outcome === 'pending';
}

// "Says now: ↑ Up (since Nov 11, 2026)" or what they said last, and how it went.
export function NowLine({ call }) {
  if (!call) return <span className="text-muted">No call found</span>;
  if (isOpen(call)) {
    return (
      <span>
        <span className="text-text-secondary">Says now: </span><Dir d={call.direction} />
        <span className="text-muted"> · {when(call.prediction_date, true)}</span>
      </span>
    );
  }
  const old = Date.now() - new Date(call.prediction_date).getTime() > YEAR_MS;
  const result = OUTCOME_WORD[call.outcome];
  return (
    <span>
      <span className="text-text-secondary">
        {old ? `No call since ${new Date(call.prediction_date).getFullYear()}. Last: ` : 'No open call. Last: '}
      </span>
      <Dir d={call.direction} />
      <span className="text-muted"> · {when(call.prediction_date)}{result ? ` · ${result}` : ''}</span>
    </span>
  );
}

function who(f) {
  const bits = [SOURCE_WORD[f.source], f.firm].filter(Boolean);
  return bits.join(' · ');
}

function RecordRow({ f, ticker }) {
  const n = f.ticker_predictions || 0;
  const pct = wp(f.ticker_accuracy);
  return (
    <li className="py-3 border-b border-border last:border-b-0">
      <div className="flex items-start justify-between gap-3">
        <Link to={`/forecaster/${f.id}`} className="min-w-0 hover:underline">
          <div className="text-[15px] font-semibold text-text-primary truncate">{f.name}</div>
          {who(f) && <div className="text-[12px] text-muted truncate">{who(f)}</div>}
        </Link>
        <div className="text-right shrink-0">
          <div className={`text-[17px] font-bold tabular-nums ${pct >= GOOD_PCT ? 'text-positive' : 'text-negative'}`}>{pct}% right</div>
          <div className="text-[12px] text-muted" title={`${n} of their calls on ${ticker} were checked`}>
            on {n} {ticker} call{n === 1 ? '' : 's'}{n < CAUTION_BELOW ? ' · few, could be luck' : ''}
          </div>
        </div>
      </div>
      <div className="mt-1 text-[13px]"><NowLine call={f.latest_call} /></div>
    </li>
  );
}

function NowSummary({ rows }) {
  const open = rows.map(r => r.latest_call).filter(isOpen);
  const up = open.filter(c => c.direction === 'bullish').length;
  const down = open.filter(c => c.direction === 'bearish').length;
  const hold = open.length - up - down;
  const none = rows.length - open.length;
  const parts = [];
  const say = (k) => (k === 1 ? 'says' : 'say');
  if (up) parts.push(<span key="u" className="text-positive font-semibold">{up} {say(up)} ↑ up</span>);
  if (down) parts.push(<span key="d" className="text-negative font-semibold">{down} {say(down)} ↓ down</span>);
  if (hold) parts.push(<span key="h" className="font-semibold">{hold} {say(hold)} → hold</span>);
  if (none) parts.push(<span key="n">{none} {none === 1 ? 'has' : 'have'} no open call</span>);
  return (
    <p className="text-[15px] text-text-primary">
      <span className="text-text-secondary">Right now: </span>
      {parts.map((p, i) => <span key={i}>{i ? ', ' : ''}{p}</span>)}.
    </p>
  );
}

function Yardstick({ base, ticker }) {
  if (!base || base.checked < CAUTION_BELOW) return null;
  return (
    <p className="mt-3 text-[13px] text-text-secondary">
      For comparison: calls that said &ldquo;up&rdquo; on {ticker} were right {wp(base.right_pct)}% of the time
      ({base.checked.toLocaleString('en-US')} checked). A record close to that may just mean the stock went up.
    </p>
  );
}

const FOOTNOTE = 'A close call counts as half right. A good record on one stock does not mean the next call will be right. This is not investment advice.';

export default function WhoWasRight({ ticker, data }) {
  const [all, setAll] = useState(false);
  if (!data) return null;
  const top = data.top_accurate || [];
  const few = data.few_calls || [];

  if (top.length === 0) {
    return (
      <section id="who-was-right" data-testid="who-was-right" className="rounded-2xl bg-surface-2 border border-border p-5">
        <h2 className="text-[17px] font-semibold text-text-secondary">Not enough checked calls on {ticker} yet to say who is right</h2>
        <p className="mt-1 text-[13px] text-text-secondary">We name the people with the best record on a stock only after 5 or more of their calls on it were checked.</p>
        {few.length > 0 && (
          <ul className="mt-3">
            {few.map(f => (
              <li key={f.id} className="py-2 border-t border-border/60 text-[13px]">
                <Link to={`/forecaster/${f.id}`} className="font-semibold text-text-primary hover:underline">{f.name}</Link>
                <span className="text-text-secondary">: right {f.ticker_right} of {f.ticker_predictions}{f.ticker_close ? `, close ${f.ticker_close}` : ''}</span>
                <div className="mt-0.5"><NowLine call={f.latest_call} /></div>
              </li>
            ))}
          </ul>
        )}
        <p className="mt-3 text-[12px] text-muted">{FOOTNOTE}</p>
      </section>
    );
  }

  return (
    <section id="who-was-right" data-testid="who-was-right" className="rounded-2xl bg-surface border border-border p-5">
      <h2 className="text-[17px] font-semibold text-text-primary">Who was right about {ticker} before</h2>
      <p className="mt-0.5 mb-2 text-[13px] text-text-secondary">Best record on this stock, and what they say now.</p>
      <NowSummary rows={top} />
      <ul className="mt-2">
        {(all ? top : top.slice(0, FIRST_ROWS)).map(f => <RecordRow key={f.id} f={f} ticker={ticker} />)}
      </ul>
      {!all && top.length > FIRST_ROWS && (
        <button type="button" onClick={() => setAll(true)} className="mt-1 text-[14px] text-accent font-medium min-h-[44px] hover:underline">
          Show {top.length - FIRST_ROWS} more
        </button>
      )}
      {data.top_min_used > 0 && data.top_min_used < CAUTION_BELOW && (
        <p className="mt-2 text-[12px] text-muted">
          Few people have {CAUTION_BELOW}+ checked calls on {ticker}, so this list includes people with {data.top_min_used}+.
        </p>
      )}
      <Yardstick base={data.up_call_baseline} ticker={ticker} />
      <p className="mt-2 text-[12px] text-muted">{FOOTNOTE}</p>
    </section>
  );
}
