"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { type Saved, readSaved, writeSaved } from "@/lib/saved";

/** Save or remove a forecaster from "Your forecasters" (this device only). */
export function SaveForecaster({ id, name }: Saved) {
  const [saved, setSaved] = useState<boolean | null>(null);
  const [failed, setFailed] = useState(false);
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    const sync = () => setSaved(readSaved().some((s) => s.id === id));
    sync();
    window.addEventListener("eidolum-saved", sync);
    return () => window.removeEventListener("eidolum-saved", sync);
  }, [id]);
  if (saved === null) return null; // nothing to show before the browser says what is saved
  return (
    <p className="flex flex-wrap items-center gap-x-4 text-body">
      <button
        type="button"
        aria-pressed={saved}
        onClick={() => {
          const list = readSaved().filter((s) => s.id !== id);
          writeSaved(saved ? list : [{ id, name }, ...list]);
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
        Your forecasters
      </Link>
      <span role="status" className="basis-full text-small text-muted">
        {failed ? "This browser does not let us save. Private mode can block it." : saved ? `${name} is on your list, on this device only. Press again to remove.` : touched ? `${name} is off your list.` : ""}
      </span>
    </p>
  );
}
