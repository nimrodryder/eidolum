// The Eidolum mark, "Scoreboard" (brand kit, picked 2026-12-14): an E made of
// three ranked bars, longest on top. The top bar is gold because it is the winner;
// the rest is ink, so it follows dark mode on its own.
// Same shapes as /mnt/project-files/brand/kit/mark-on-light.svg (48 grid).
export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true" className="shrink-0 text-ink">
      <rect x="8" y="8" width="6.5" height="32" fill="currentColor" />
      <path d="M8 8H38a3 3 0 0 1 3 3v.5a3 3 0 0 1-3 3H8Z" className="fill-brand" />
      <path d="M8 20.75H31a3 3 0 0 1 3 3v.5a3 3 0 0 1-3 3H8Z" fill="currentColor" />
      <path d="M8 33.5H25a3 3 0 0 1 3 3v.5a3 3 0 0 1-3 3H8Z" fill="currentColor" />
    </svg>
  );
}

export function Logo() {
  return (
    <span className="inline-flex items-center gap-1.5">
      <LogoMark />
      <span className="text-lead font-bold tracking-tight text-ink">Eidolum</span>
    </span>
  );
}
