"use client";

// Closes the <details> it sits in when Escape is pressed, on a tap outside it or a scroll, and puts focus back on
// its summary (the "More" tab). Without JavaScript the menu still opens and closes by tapping.
import { useEffect, useRef } from "react";

export function EscCloses({ closeButton = false }: { closeButton?: boolean }) {
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const details = ref.current?.closest("details");
    if (!details) return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape" && details.open) {
        details.open = false;
        details.querySelector("summary")?.focus();
      }
    };
    // A tap outside, or scrolling the page, closes it too (it covers the page).
    const onTap = (ev: Event) => {
      if (details.open && !details.contains(ev.target as Node)) details.open = false;
    };
    const onScroll = () => {
      if (details.open) details.open = false;
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onTap);
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onTap);
      window.removeEventListener("scroll", onScroll);
    };
  }, []);
  if (!closeButton) return <span ref={ref} hidden />;
  return (
    <span ref={ref} className="block">
      <button
        type="button"
        onClick={() => {
          const d = ref.current?.closest("details");
          if (d) {
            d.open = false;
            d.querySelector("summary")?.focus();
          }
        }}
        className="flex min-h-14 w-full items-center px-5 text-body font-semibold text-ink underline underline-offset-4"
      >
        Close
      </button>
    </span>
  );
}
