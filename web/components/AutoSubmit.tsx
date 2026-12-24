"use client";

// Makes the filter form above it apply a choice right away (no "Show" click).
// Without JavaScript the form still works with its button.
import { useEffect, useRef } from "react";

export function AutoSubmit() {
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const form = ref.current?.closest("form");
    if (!form) return;
    const onChange = () => form.requestSubmit();
    form.addEventListener("change", onChange);
    form.querySelector<HTMLElement>("[data-nojs]")?.setAttribute("hidden", "");
    return () => form.removeEventListener("change", onChange);
  }, []);
  return <span ref={ref} hidden />;
}
