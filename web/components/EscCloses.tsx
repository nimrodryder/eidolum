"use client";

// Closes the <details> it sits in when Escape is pressed, and puts focus back on
// its summary (the "More" tab). Without JavaScript the menu still opens and closes by tapping.
import { useEffect, useRef } from "react";

export function EscCloses() {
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
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  return <span ref={ref} hidden />;
}
