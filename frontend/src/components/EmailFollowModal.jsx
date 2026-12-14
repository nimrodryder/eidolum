import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Mail, Check, X } from 'lucide-react';
import { followByEmailStart } from '../api';

/**
 * Follow without an account: type an email, get one confirm link. Rendered
 * in a portal on document.body so a blurred/transformed ancestor (cards,
 * sticky headers) can't trap the fixed overlay.
 */
export default function EmailFollowModal({ forecaster, onClose }) {
  const [email, setEmail] = useState('');
  const [state, setState] = useState('idle'); // idle | busy | sent | error
  const [message, setMessage] = useState('');
  const inputRef = useRef(null);
  const name = forecaster?.name || 'this expert';

  useEffect(() => {
    inputRef.current?.focus();
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  async function submit(e) {
    e.preventDefault();
    e.stopPropagation();
    setState('busy');
    try {
      await followByEmailStart(email, forecaster.id);
      setState('sent');
    } catch (err) {
      const d = err?.response?.data?.detail;
      setMessage(typeof d === 'string' ? d : 'Something went wrong. Please try again.');
      setState('error');
    }
  }

  return createPortal(
    <div
      className="fixed inset-0 z-[100] flex items-end sm:items-center justify-center bg-black/60 p-3"
      onClick={(e) => { e.stopPropagation(); onClose(); }}
      role="dialog" aria-modal="true" aria-label={`Follow ${name}`}
    >
      <div
        className="w-full max-w-sm bg-surface border border-border rounded-xl p-5 text-left"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 mb-2">
          <div className="flex items-center gap-2">
            <Mail className="w-4 h-4 text-accent shrink-0" />
            <h2 className="font-semibold text-base">Follow {name}</h2>
          </div>
          <button type="button" onClick={onClose} aria-label="Close" className="text-muted p-1 -m-1">
            <X className="w-4 h-4" />
          </button>
        </div>

        {state === 'sent' ? (
          <div className="flex items-start gap-2 text-sm">
            <Check className="w-4 h-4 text-positive shrink-0 mt-0.5" />
            <span>Check your inbox and click the link to confirm. Nothing is sent until you do.</span>
          </div>
        ) : (
          <form onSubmit={submit}>
            <p className="text-sm text-text-secondary mb-3">
              Get a short email when {name} makes a new call or one of their calls gets checked.
              At most one a day. Free. Unsubscribe anytime.
            </p>
            <div className="flex flex-col gap-2">
              <input
                ref={inputRef}
                type="email" required value={email} onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com" aria-label="Email address" autoComplete="email"
                className="w-full bg-bg border border-border rounded-lg px-3 py-2.5 text-sm"
              />
              <button
                type="submit" disabled={state === 'busy'}
                className="bg-accent text-black font-semibold rounded-lg px-4 py-2.5 text-sm disabled:opacity-50"
              >
                {state === 'busy' ? 'Sending…' : 'Follow'}
              </button>
            </div>
            {state === 'error' && <p className="text-xs text-negative mt-2">{message}</p>}
          </form>
        )}
      </div>
    </div>,
    document.body,
  );
}
