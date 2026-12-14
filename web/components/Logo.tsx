// The existing Eidolum mark (the "E" with fading dots), drawn in the brand color.
export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true" className="shrink-0 text-brand">
      <circle cx="24" cy="24" r="21" fill="none" stroke="currentColor" strokeWidth="2.5" />
      <g transform="translate(9.5 8.5) scale(0.72)" stroke="currentColor" strokeWidth="4.5" strokeLinecap="round">
        <line x1="5" y1="6" x2="5" y2="42" />
        <line x1="5" y1="6" x2="26" y2="6" />
        <line x1="5" y1="24" x2="20" y2="24" />
        <line x1="5" y1="42" x2="26" y2="42" />
      </g>
      <g fill="currentColor" transform="translate(9.5 8.5) scale(0.72)">
        <circle cx="31" cy="6" r="2.2" />
        <circle cx="36" cy="6" r="1.5" opacity="0.6" />
        <circle cx="25" cy="24" r="2.2" />
        <circle cx="30" cy="24" r="1.5" opacity="0.6" />
        <circle cx="31" cy="42" r="2.2" />
        <circle cx="36" cy="42" r="1.5" opacity="0.6" />
      </g>
    </svg>
  );
}

export function Logo() {
  return (
    <span className="inline-flex items-center gap-2">
      <LogoMark />
      <span className="text-lead font-semibold tracking-tight text-ink">Eidolum</span>
    </span>
  );
}
