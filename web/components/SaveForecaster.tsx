"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { type Saved, readSaved, writeSaved } from "@/lib/saved";

/** Save or remove a forecaster from "Your list" (this device only). */
export function SaveForecaster({ id, name, record }: Omit<Saved, "at">) {
  const [saved, setSaved] = useState<boolean | null>(null);
  const [failed, setFailed] = useState(false);
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    const sync = () => setSaved(readSaved().some((s) => s.id === id));
    sync();
    window.addEventListener("eidolum-saved", sync);
    return () => window.removeEventListener("eidolum-saved", sync);
  }, [id]);
  // Before the browser says what is saved: the same button, inactive, so nothing jumps.
  if (saved === null)
    return (
      <p className="flex flex-wrap items-center gap-x-4 text-body">
        <button type="button" disabled className="min-h-tap rounded-control border-2 border-ink px-4 font-semibold text-ink opacity-60">
          Save to your list
        </button>
      </p>
    );
  return (
    <p className="flex flex-wrap items-center gap-x-4 text-body">
      <button
        type="button"
        aria-pressed={saved}
        onClick={() => {
          const list = readSaved().filter((s) => s.id !== id);
          writeSaved(saved ? list : [{ id, name, record, at: new Date().toISOString().slice(0, 10) }, ...list]);
          const now = readSaved().some((s) => s.id === id);
          setFailed(now === saved);
          setSaved(now);
          setTouched(true);
        }}
        className={`min-h-tap rounded-control border-2 border-ink px-4 font-semibold ${saved ? "bg-ink text-page" : "text-ink hover:bg-wash"}`}
      >
        {saved ? "Saved to your list" : "Save to your list"}
      </button>
      <Link href="/saved" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
        Your list
      </Link>
      <span role="status" className="basis-full text-small text-muted">
        {failed ? "This browser does not let us save. Private mode can block it." : saved ? `${name} is on your list, on this device only. Press again to remove.` : touched ? `${name} is off your list.` : ""}
      </span>
    </p>
  );
}
