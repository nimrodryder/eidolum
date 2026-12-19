"use client";

import { useId, useState, type ReactNode } from "react";
import type { Proof } from "@/lib/proof";
import { isOn } from "@/lib/switches";

/**
 * The line under a call with the link to where it was said. For a YouTube call the
 * link plays the video inside the page, at the second the call was made, the way
 * the old site did (frontend/src/components/EvidenceCard.jsx, InlinePlayer).
 * Nothing loads from YouTube until it is tapped, so pages stay fast. A long press,
 * a middle click or Ctrl/Cmd-click still opens YouTube itself.
 */
export function ProofLine({
  proof,
  before,
  after,
  title,
  className,
}: {
  proof: Proof | null;
  /** Shown before the link on the same line (for example "Checked Dec 17"). */
  before?: ReactNode;
  /** Shown after the link on the same line (the seal line). */
  after?: ReactNode;
  /** Names the video for screen readers: "Meet Kevin on BTC". */
  title?: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const playerId = useId();
  const inline = isOn("inlineVideo") && !!proof?.videoId;
  return (
    <>
      <p className={className}>
        {before}
        {proof &&
          (inline ? (
            <a
              href={proof.href}
              rel="nofollow noopener"
              target="_blank"
              aria-expanded={open}
              aria-controls={playerId}
              onClick={(e) => {
                if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
                e.preventDefault();
                setOpen((o) => !o);
              }}
              className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2"
            >
              {open ? "Close video" : proof.label}
            </a>
          ) : (
            <a
              href={proof.href}
              rel="nofollow noopener"
              target="_blank"
              className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2"
            >
              {proof.label}
              <span className="sr-only"> (opens in a new tab)</span>
            </a>
          ))}
        {after}
      </p>
      {inline && (
        <div id={playerId} hidden={!open} className="mt-2 max-w-text">
          {open && proof?.videoId && (
            <>
              <div className="relative aspect-video w-full overflow-hidden rounded-control bg-ink">
                <iframe
                  className="absolute inset-0 h-full w-full"
                  src={`https://www.youtube-nocookie.com/embed/${proof.videoId}?autoplay=1&rel=0&playsinline=1${proof.start != null ? `&start=${proof.start}` : ""}`}
                  title={title ? `Video: ${title}` : "Video"}
                  allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
                  allowFullScreen
                  referrerPolicy="strict-origin-when-cross-origin"
                />
              </div>
              <p className="mt-1 flex flex-wrap gap-x-5 text-small">
                <a
                  href={proof.href}
                  rel="nofollow noopener"
                  target="_blank"
                  className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2"
                >
                  Open on YouTube<span className="sr-only"> (opens in a new tab)</span>
                </a>
                <button
                  type="button"
                  onClick={() => setOpen(false)}
                  className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2"
                >
                  Close video
                </button>
              </p>
            </>
          )}
        </div>
      )}
    </>
  );
}
