"use client";

// Closes the <details> it sits in when Escape is pressed or on a tap outside it (the page behind does not scroll while it is open), and puts focus back on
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
    // A tap outside, or on the dimmed page behind it, closes it.
    const onTap = (ev: Event) => {
      const t = ev.target as Element;
      if (details.open && (!details.contains(t) || t.closest?.("[data-scrim]"))) details.open = false;
    };
    // While it is open the page behind it stays still.
    const onToggle = () => {
      document.documentElement.style.overflow = details.open ? "hidden" : "";
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onTap);
    details.addEventListener("toggle", onToggle);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onTap);
      details.removeEventListener("toggle", onToggle);
      document.documentElement.style.overflow = "";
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
