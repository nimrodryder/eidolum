import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Check, AlertTriangle } from 'lucide-react';
import useSEO from '../hooks/useSEO';
import { followByEmailConfirm, followEmailUnsubscribe } from '../api';

/**
 * Landing page for the two links in follow emails:
 *   /follow?confirm=TOKEN      confirms an email-only follow
 *   /follow?unsubscribe=TOKEN  stops every follow email for that address
 */
export default function FollowEmailPage() {
  const [params] = useSearchParams();
  const confirm = params.get('confirm');
  const unsubscribe = params.get('unsubscribe');
  const [state, setState] = useState('busy'); // busy | ok | error
  const [result, setResult] = useState(null);
  const [message, setMessage] = useState('');

  useSEO({ title: 'Follow by email | Eidolum' });

  useEffect(() => {
    let alive = true;
    const run = confirm ? followByEmailConfirm(confirm)
      : unsubscribe ? followEmailUnsubscribe(unsubscribe)
      : Promise.reject(new Error('This link is missing its code.'));
    run.then((r) => { if (alive) { setResult(r); setState('ok'); } })
      .catch((err) => {
        if (!alive) return;
        const d = err?.response?.data?.detail;
        setMessage(typeof d === 'string' ? d : (err?.message || 'Something went wrong.'));
        setState('error');
      });
    return () => { alive = false; };
  }, [confirm, unsubscribe]);

  return (
    <div className="max-w-md mx-auto px-4 py-16">
      <div className="card py-5">
        {state === 'busy' && <p className="text-sm text-text-secondary">One moment…</p>}

        {state === 'ok' && confirm && (
          <>
            <div className="flex items-start gap-2 mb-3">
              <Check className="w-5 h-5 text-positive shrink-0" />
              <h1 className="font-semibold">You now follow {result?.forecaster_name}.</h1>
            </div>
            <p className="text-sm text-text-secondary mb-4">
              You will get a short email on days when they make a new call or one of their calls
              gets checked. Never more than one a day. Every email has an unsubscribe link.
            </p>
            {result?.forecaster_id && (
              <Link to={`/forecaster/${result.forecaster_id}`} className="text-sm text-accent font-semibold">
                See their calls →
              </Link>
            )}
          </>
        )}

        {state === 'ok' && unsubscribe && (
          <>
            <div className="flex items-start gap-2 mb-3">
              <Check className="w-5 h-5 text-positive shrink-0" />
              <h1 className="font-semibold">Unsubscribed.</h1>
            </div>
            <p className="text-sm text-text-secondary mb-4">
              You will not get any more emails about experts you followed.
            </p>
            <Link to="/leaderboard" className="text-sm text-accent font-semibold">See the experts →</Link>
          </>
        )}

        {state === 'error' && (
          <div className="flex items-start gap-2">
            <AlertTriangle className="w-5 h-5 text-negative shrink-0" />
            <p className="text-sm">{message}</p>
          </div>
        )}
      </div>
    </div>
  );
}
