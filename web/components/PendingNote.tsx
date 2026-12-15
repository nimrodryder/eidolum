"use client";

// Inside a filter form: once a choice changes, says it is not applied yet,
// so the list below is never mistaken for the new choice. The list itself only
// changes when the button is pressed (no surprise reloads, WCAG 3.2.2).
import { useEffect, useRef, useState } from "react";

export function PendingNote() {
  const ref = useRef<HTMLParagraphElement>(null);
  const [changed, setChanged] = useState(false);
  useEffect(() => {
    const form = ref.current?.closest("form");
    if (!form) return;
    const on = () => setChanged(true);
    form.addEventListener("change", on);
    return () => form.removeEventListener("change", on);
  }, []);
  return (
    <p ref={ref} role="status" className="mt-2 text-small text-ink">
      {changed ? "Not applied yet: press Show the list." : ""}
    </p>
  );
}
