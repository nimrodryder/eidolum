import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Info } from 'lucide-react';
import { getGlossary } from '../constants/glossary';

/**
 * Small "i" icon that explains a term in plain language.
 *
 * Desktop: shows on hover or keyboard focus.
 * Mobile: tap to open, tap again or tap anywhere else to close.
 *
 * The bubble renders in a portal on document.body so it is never clipped
 * by overflow:hidden tables/cards, and never trapped by a parent with
 * transform or backdrop-filter.
 *
 * Usage: <InfoTip term="alpha" />  (terms live in constants/glossary.js)
 *    or: <InfoTip title="Foo" text="Explanation" />
 */
export default function InfoTip({ term, title, text, size = 12, className = '' }) {
  const entry = term ? getGlossary(term) : null;
  const tipTitle = title ?? entry?.title;
  const tipText = text ?? entry?.text;

  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false); // opened by tap/click
  const [pos, setPos] = useState(null);
  const btnRef = useRef(null);
  const bubbleRef = useRef(null);
  const id = useId();

  const place = useCallback(() => {
    const btn = btnRef.current;
    const bubble = bubbleRef.current;
    if (!btn || !bubble) return;
    const r = btn.getBoundingClientRect();
    const bw = bubble.offsetWidth;
    const bh = bubble.offsetHeight;
    const vw = window.innerWidth;
    const margin = 8;
    let left = r.left + r.width / 2 - bw / 2;
    left = Math.max(margin, Math.min(left, vw - bw - margin));
    // Prefer above the icon; flip below if there is no room.
    let top = r.top - bh - 8;
    if (top < margin) top = r.bottom + 8;
    setPos({ top, left });
  }, []);

  useLayoutEffect(() => {
    if (open) place();
  }, [open, place]);

  useEffect(() => {
    if (!open) return undefined;
    const close = () => { setOpen(false); setPinned(false); };
    const onDown = (e) => {
      if (btnRef.current?.contains(e.target) || bubbleRef.current?.contains(e.target)) return;
      close();
    };
    const onKey = (e) => { if (e.key === 'Escape') close(); };
    document.addEventListener('pointerdown', onDown);
    document.addEventListener('keydown', onKey);
    window.addEventListener('scroll', close, true);
    window.addEventListener('resize', close);
    return () => {
      document.removeEventListener('pointerdown', onDown);
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('scroll', close, true);
      window.removeEventListener('resize', close);
    };
  }, [open]);

  if (!tipText) return null;

  // Hover only applies to real mouse pointers, so a tap on a phone does not
  // fire enter/leave and then immediately close the bubble again.
  const onEnter = (e) => { if (e.pointerType === 'mouse' && !pinned) setOpen(true); };
  const onLeave = (e) => { if (e.pointerType === 'mouse' && !pinned) setOpen(false); };
  const onClick = (e) => {
    // Tooltips often sit inside sortable headers, links or rows.
    e.preventDefault();
    e.stopPropagation();
    if (open && pinned) { setOpen(false); setPinned(false); }
    else { setOpen(true); setPinned(true); }
  };

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        aria-label={`What is ${tipTitle || 'this'}?`}
        aria-describedby={open ? id : undefined}
        aria-expanded={open}
        onPointerEnter={onEnter}
        onPointerLeave={onLeave}
        onFocus={() => setOpen(true)}
        onBlur={() => { if (!pinned) setOpen(false); }}
        onClick={onClick}
        className={`info-tip-btn inline-flex items-center justify-center align-middle shrink-0 rounded-full text-muted hover:text-accent focus:text-accent focus:outline-none transition-colors ${className}`}
        style={{ padding: 3, margin: -3, marginLeft: 1, lineHeight: 0, cursor: 'help', textTransform: 'none', letterSpacing: 'normal' }}
      >
        <Info style={{ width: size, height: size }} strokeWidth={2.2} />
      </button>
      {open && createPortal(
        <div
          ref={bubbleRef}
          id={id}
          role="tooltip"
          className="info-tip-bubble"
          style={{
            position: 'fixed',
            top: pos?.top ?? -9999,
            left: pos?.left ?? -9999,
            zIndex: 9999,
            maxWidth: 'min(280px, calc(100vw - 16px))',
          }}
        >
          {tipTitle && <div className="info-tip-title">{tipTitle}</div>}
          <div>{tipText}</div>
        </div>,
        document.body,
      )}
    </>
  );
}
