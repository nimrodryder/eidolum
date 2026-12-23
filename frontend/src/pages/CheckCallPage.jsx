import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ShieldCheck, PenLine, Clock, Download } from 'lucide-react';
import Footer from '../components/Footer';
import LoadingSpinner from '../components/LoadingSpinner';
import useSEO from '../hooks/useSEO';
import api, { API_BASE } from '../api';
import { formatDate } from '../utils/formatDate';

// One call's seal: was it changed after it was sealed? Reads
// GET /api/record/check/{id}. The AI plug-in links here ("Check it yourself"),
// so this page must keep working on this site until the new site replaces it.
// Brand words: "sealed" and "corrected" (never "locked" or "fixed"); a call
// made before 9 Dec 2026 was sealed on that day or later, not when it was made.

const SEAL_START = '2026-12-09';
const DIR = { bullish: 'rise', bearish: 'fall', neutral: 'hold' };
const RESULT = { hit: 'Right', correct: 'Right', near: 'Close', miss: 'Wrong', incorrect: 'Wrong', pending: 'Still open' };

function verdict(c) {
  const on = formatDate(c.locked_at);
  if (c.status === 'locked') {
    // Made before sealing began (Dec 9, 2026): sealed after it was made,
    // whatever its check day.
    const made = (c.call?.prediction_date || '').slice(0, 10);
    const early = made ? made < SEAL_START : (c.locked_at || '').slice(0, 10) === SEAL_START;
    const day = c.sealed_before_check_day === true ? 'before its check day' : c.sealed_before_check_day === false ? 'after its check day' : '';
    return {
      icon: ShieldCheck,
      title: 'Not changed since it was sealed',
      text: early
        ? `Sealed on ${on}. Sealing began on December 9, 2026, so this call was sealed after it was made${day ? ` and ${day}` : ''}.`
        : `Sealed on ${on}${day ? `, ${day}` : ''}.`,
    };
  }
  if (c.status === 'changed') return { icon: PenLine, title: 'Corrected after it was sealed', text: `Sealed on ${on} and corrected after that, so the stored call no longer matches its seal. Corrections are listed on the record page once they are written up.` };
  if (c.status === 'deleted') return { icon: PenLine, title: 'Removed after it was sealed', text: `Sealed on ${on} and later removed from Eidolum's calls.` };
  if (c.status === 'not_yet') return { icon: Clock, title: 'Not sealed yet', text: 'Eidolum seals new calls in groups, so a new call waits for its group. Check again in a few days.' };
  return null;
}

export default function CheckCallPage() {
  const { id } = useParams();
  const valid = /^\d{1,12}$/.test(id || '');
  useSEO({
    title: `Has call ${valid ? id : ''} changed since it was sealed? | Eidolum`,
    description: 'Check whether one call on Eidolum changed after it was sealed, and download the public timestamp proof.',
  });
  const [c, setC] = useState(null);
  const [state, setState] = useState(valid ? 'loading' : 'missing');

  useEffect(() => {
    if (!valid) return;
    setState('loading');
    api.get(`/record/check/${id}`)
      .then(r => { setC(r.data); setState(r.data?.status === 'unknown' ? 'missing' : r.data?.status === 'unavailable' ? 'failed' : 'ok'); })
      .catch(e => setState(e?.response?.status === 404 ? 'missing' : 'failed'));
  }, [id, valid]);

  const v = c && state === 'ok' ? verdict(c) : null;
  const call = c?.call || null;
  const batch = Number.isInteger(c?.batch_no) ? c.batch_no : null;

  return (
    <div>
      <div className="max-w-3xl mx-auto px-4 sm:px-6 py-10 sm:py-16">
        <h1 className="font-bold text-2xl sm:text-3xl mb-2">Has this call changed since it was sealed?</h1>
        <p className="text-text-secondary text-sm mb-8">Call number {valid ? id : '?'}</p>

        {state === 'loading' && <div className="flex justify-center py-10"><LoadingSpinner /></div>}
        {state === 'missing' && (
          <div className="card py-6 text-sm text-text-secondary mb-8">
            Eidolum has no call with this number. The number is the one at the end of the call's eidolum.com link.
          </div>
        )}
        {state === 'failed' && (
          <div className="card py-6 text-sm text-text-secondary mb-8">
            The sealed record cannot be read right now. Please try again later.
          </div>
        )}

        {v && (
          <>
            {call && (
              <section className="card py-4 mb-4 text-sm">
                <div className="font-semibold mb-2">
                  {call.forecaster_id
                    ? <Link to={`/forecaster/${call.forecaster_id}`} className="underline">{call.forecaster_name || 'Forecaster'}</Link>
                    : (call.forecaster_name || 'Forecaster')}
                  {call.ticker && <> on <Link to={`/asset/${call.ticker}`} className="font-mono underline">{call.ticker}</Link></>}
                </div>
                <dl className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-text-secondary">
                  <div><dt className="text-xs text-muted">Said</dt><dd>{DIR[call.direction] ? DIR[call.direction][0].toUpperCase() + DIR[call.direction].slice(1) : '—'}</dd></div>
                  <div><dt className="text-xs text-muted">Made</dt><dd>{formatDate(call.prediction_date) || '—'}</dd></div>
                  <div><dt className="text-xs text-muted">Check day</dt><dd>{formatDate(c.check_day) || '—'}</dd></div>
                  <div><dt className="text-xs text-muted">Result</dt><dd>{RESULT[call.outcome] || '—'}</dd></div>
                </dl>
                {c.status !== 'deleted' && <Link to={`/prediction/${id}?source=analyst`} className="inline-block mt-3 text-xs underline">Open the call</Link>}
              </section>
            )}

            <section className="card py-4 mb-8">
              <div className="flex items-start gap-3">
                <v.icon className="w-5 h-5 text-accent shrink-0 mt-0.5" aria-hidden="true" />
                <div>
                  <h2 className="font-semibold text-base mb-1">{v.title}</h2>
                  <p className="text-sm text-text-secondary leading-relaxed">{v.text}</p>
                </div>
              </div>
            </section>

            {batch !== null && (
              <section className="mb-8">
                <h2 className="font-bold text-lg mb-3">Check it yourself</h2>
                <ol className="card py-4 text-sm text-text-secondary space-y-2 list-decimal pl-8 leading-relaxed">
                  <li>
                    Download the file for sealed group {batch}: it lists the fingerprint of every call in the group.{' '}
                    <a className="underline inline-flex items-center gap-1" href={`${API_BASE}/api/record/group/${batch}.json`}>
                      <Download className="w-3.5 h-3.5" aria-hidden="true" />Group file</a>
                  </li>
                  <li>
                    Download the group's public timestamp proof (OpenTimestamps format).{' '}
                    <a className="underline inline-flex items-center gap-1" href={`${API_BASE}/api/record/proof/${batch}.ots`}>
                      <Download className="w-3.5 h-3.5" aria-hidden="true" />Timestamp proof</a>
                  </li>
                  <li>Hash the list the way the file explains: the result must equal the seal, and this call's fingerprint must be in it.</li>
                  <li>
                    Update the timestamp with the free OpenTimestamps tool (<code className="font-mono">ots upgrade</code>), then open it.
                    It names a Bitcoin block, and that block on any block explorer must show the same value
                    (<code className="font-mono">ots --no-bitcoin verify</code> prints both). That shows the seal existed by the block's time.
                  </li>
                </ol>
                {c.fingerprint && (
                  <p className="text-xs text-muted mt-2 break-all">This call's fingerprint: <code className="font-mono">{c.fingerprint}</code></p>
                )}
              </section>
            )}
          </>
        )}

        <p className="text-xs text-muted leading-relaxed">
          A seal shows that the stored call has not changed since the seal. It does not show that the call was right,
          or that its date was right. <Link to="/record" className="underline">How the sealed record works</Link>
        </p>
      </div>
      <Footer />
    </div>
  );
}
