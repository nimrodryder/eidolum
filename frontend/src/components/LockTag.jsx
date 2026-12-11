import { Link } from 'react-router-dom';
import { Lock, PenLine } from 'lucide-react';

/**
 * Small tag next to a call: "Locked" when the call has not changed since we
 * locked it, "Fixed" when we changed it after locking (listed on /record).
 * Renders nothing for calls that are not locked yet.
 */
export default function LockTag({ label }) {
  if (label === 'locked') {
    return (
      <Link
        to="/record"
        onClick={e => e.stopPropagation()}
        title="Locked: this call has not changed since we saved it. Tap to see how."
        className="inline-flex items-center gap-0.5 text-[10px] font-medium text-text-secondary hover:text-accent transition-colors"
      >
        <Lock className="w-3 h-3" /> Locked
      </Link>
    );
  }
  if (label === 'corrected') {
    return (
      <Link
        to="/record#fixes"
        onClick={e => e.stopPropagation()}
        title="We fixed this call after locking it. Tap to see what changed."
        className="inline-flex items-center gap-0.5 text-[10px] font-medium text-warning hover:underline"
      >
        <PenLine className="w-3 h-3" /> Fixed
      </Link>
    );
  }
  return null;
}
