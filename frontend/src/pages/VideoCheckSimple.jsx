import { useState } from 'react';
import { Link } from 'react-router-dom';
import { checkVideoLink, getForecasterTrackRecord } from '../api';
import useSEO from '../hooks/useSEO';
import Footer from '../components/Footer';
import LoadingSpinner from '../components/LoadingSpinner';
import { Direction, ExpertAvatar, expertHref, money, signedPct, plainReturns } from '../components/simple/SimpleBits';
import { OUTCOME_WORD } from '../constants/plainWords';

// Simple-mode "paste a video link": should I listen to the person in this
// video? Looks the video up in what we already track (no new analysis).

function Score({ track, first }) {
  if (!track) return <div className="h-16 rounded-xl bg-surface-2 animate-pulse" />;
  const plain = track.ranked ? plainReturns(track.stock_return_pct, track.sp500_return_pct) : null;
  if (plain) {
    return (
      <div>
        <p className="text-[15px] text-text-primary">Stocks {first} said would rise, 3 months later:</p>
        <div className={`text-4xl font-bold tabular-nums ${plain.stock >= plain.sp ? 'text-positive' : 'text-negative'}`}>{signedPct(plain.stock)} <span className="text-lg font-semibold">on average</span></div>
        <p className="text-[15px] text-text-primary">The S&amp;P 500: {signedPct(plain.sp)} in the same 3 months.</p>
        <p className="text-sm text-text-secondary">Based on {track.recent_calls} picks from the last 2 years.</p>
      </div>
    );
  }
  if (track.ranked && track.beat_market_pct != null) {
    const beat = track.beat_market_pct;
    return (
      <div>
        <p className="text-[15px] text-text-primary">Buying every stock {first} picked {beat >= 0 ? 'beat' : 'trailed'} the S&amp;P 500 by</p>
        <div className={`text-4xl font-bold tabular-nums ${beat >= 0 ? 'text-positive' : 'text-negative'}`}>{signedPct(beat)} <span className="text-lg font-semibold">per pick</span></div>
        <p className="text-sm text-text-secondary">Over {track.recent_calls} picks from the last 2 years, 3 months after each.</p>
      </div>
    );
  }
  return (
    <div>
      <div className="text-lg font-semibold text-text-primary">Not enough checked calls yet</div>
      <p className="text-sm text-text-secondary">Treat {first}&apos;s calls as unproven for now.</p>
    </div>
  );
}

export default function VideoCheckSimple() {
  useSEO({
    title: 'Check a video | Eidolum',
    description: 'Paste a YouTube link and see if the person in it actually beats the market.',
  });
  const [url, setUrl] = useState('');
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const [track, setTrack] = useState(null);

  const submit = (e) => {
    e.preventDefault();
    if (!url.trim()) return;
    setBusy(true); setRes(null); setTrack(null);
    checkVideoLink(url.trim())
      .then(r => {
        setRes(r);
        if (r?.status === 'found') getForecasterTrackRecord(r.expert.id).then(setTrack).catch(() => setTrack({}));
      })
      .catch(() => setRes({ status: 'error' }))
      .finally(() => setBusy(false));
  };

  const first = (res?.expert?.name || '').split(/\s+/)[0] || 'this person';

  return (
    <div>
      <div className="max-w-2xl mx-auto px-4 pt-8 pb-16">
        <h1 className="font-serif text-[30px] leading-tight text-text-primary">Should you listen to this video?</h1>
        <p className="mt-2 text-[15px] text-text-secondary">Paste a YouTube link. We show how the person in it has really done.</p>

        <form onSubmit={submit} className="mt-6 flex gap-2">
          <label htmlFor="video-url" className="sr-only">YouTube link</label>
          <input id="video-url" type="url" inputMode="url" value={url} onChange={(e) => setUrl(e.target.value)}
            placeholder="https://youtube.com/watch?v=..."
            className="flex-1 min-w-0 min-h-[52px] bg-surface border border-border rounded-xl px-4 text-base text-text-primary" />
          <button type="submit" disabled={busy} className="min-h-[52px] px-5 rounded-xl btn-primary text-[15px] font-semibold">Check</button>
        </form>

        <div className="mt-8">
          {busy && <div className="py-8 flex justify-center"><LoadingSpinner /></div>}
          {res?.status === 'bad_link' && <p className="text-[15px] text-text-secondary">That doesn&apos;t look like a YouTube link. Try copying it again from the Share button.</p>}
          {res?.status === 'error' && <p className="text-[15px] text-text-secondary">Couldn&apos;t check this right now. Try again in a minute.</p>}
          {res?.status === 'not_tracked' && (
            <div className="rounded-2xl bg-surface-2 border border-border p-5">
              <div className="text-[17px] font-semibold text-text-primary">We don&apos;t track this video yet</div>
              {res.requested && (
                <p className="mt-1 text-sm text-text-secondary">We added it to our list of requested videos. It isn&apos;t checked right away, so try again in a few days.</p>
              )}
              <p className="mt-1 text-sm text-text-secondary">Search for the channel or the stock instead, or see the <Link to="/leaderboard" className="text-accent font-medium">best experts</Link>.</p>
            </div>
          )}
          {res?.status === 'found' && (
            <div>
              <Link to={expertHref(res.expert)} className="flex items-center gap-3 mb-4">
                <ExpertAvatar expert={res.expert} size="w-12 h-12" />
                <div className="min-w-0">
                  <div className="text-[17px] font-semibold text-text-primary truncate">{res.expert.name}</div>
                  {res.title && <div className="text-[13px] text-text-secondary truncate">{res.title}</div>}
                </div>
              </Link>
              <div className="rounded-2xl bg-surface border border-border p-5"><Score track={track} first={first} /></div>
              {res.calls.length > 0 && (
                <section className="mt-8">
                  <h2 className="text-[17px] font-semibold text-text-primary">Calls in this video</h2>
                  <div className="mt-3 border-t border-border">
                    {res.calls.map(c => (
                      <div key={c.id} className="flex items-center justify-between py-3.5 border-b border-border last:border-b-0 min-h-[56px]">
                        <Link to={`/asset/${c.ticker}`} className="text-[15px] font-semibold text-text-primary">{c.ticker}</Link>
                        <div className="text-right text-[15px]">
                          <Direction dir={c.direction} />{money(c.target_price) ? <span className="text-text-secondary"> to {money(c.target_price)}</span> : null}
                          {c.outcome && c.outcome !== 'pending' && OUTCOME_WORD[c.outcome] && (
                            <div className={`text-[13px] font-semibold ${['hit', 'correct'].includes(c.outcome) ? 'text-positive' : c.outcome === 'near' ? 'text-text-secondary' : 'text-negative'}`}>{OUTCOME_WORD[c.outcome]}</div>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </section>
              )}
              <Link to={expertHref(res.expert)} className="inline-block mt-6 text-[15px] font-medium text-accent min-h-[44px] leading-[44px]">See {first}&apos;s full record</Link>
            </div>
          )}
        </div>
      </div>
      <Footer />
    </div>
  );
}
