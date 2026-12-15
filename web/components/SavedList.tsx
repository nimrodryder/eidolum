"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { type Saved, readSaved, writeSaved } from "@/lib/saved";

/**
 * The forecasters saved on this device. With `pickFor`, each row picks the second
 * person to compare with; otherwise rows open the person, compare, or remove.
 */
export function SavedList({ pickFor, empty }: { pickFor?: number; empty?: React.ReactNode }) {
  const [list, setList] = useState<Saved[] | null>(null);
  useEffect(() => {
    const sync = () => setList(readSaved());
    sync();
    window.addEventListener("eidolum-saved", sync);
    return () => window.removeEventListener("eidolum-saved", sync);
  }, []);
  if (list === null) return null;
  const rows = pickFor ? list.filter((s) => s.id !== pickFor) : list;
  if (rows.length === 0) return <>{empty ?? null}</>;
  return (
    <ul className="divide-y divide-line border-b border-t-2 border-t-ink border-b-line">
      {rows.map((s) => (
        <li key={s.id} className="flex flex-wrap items-center justify-between gap-x-4 py-1.5 sm:px-2">
          <Link
            href={pickFor ? `/compare?a=${pickFor}&b=${s.id}` : `/forecaster/${s.id}`}
            className="inline-flex min-h-tap min-w-0 items-center truncate text-body font-extrabold text-ink underline-offset-4 hover:underline"
          >
            {s.name}
          </Link>
          {!pickFor && (
            <span className="flex gap-x-4 text-small">
              <Link href={`/compare?a=${s.id}`} className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
                Compare
              </Link>
              <button
                type="button"
                onClick={() => writeSaved(readSaved().filter((r) => r.id !== s.id))}
                className="min-h-tap font-semibold text-ink underline underline-offset-4 hover:decoration-2"
              >
                Remove<span className="sr-only"> {s.name}</span>
              </button>
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}
