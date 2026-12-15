"use client";

import Link from "next/link";
import { day } from "@/lib/format";
import { useEffect, useState } from "react";
import { type Saved, readSaved, writeSaved } from "@/lib/saved";

/**
 * The forecasters saved on this device. With `pick`, each row picks a person to
 * compare (the second one when `pickFor` is set); otherwise rows open the person,
 * compare, or remove.
 */
export function SavedList({
  pick = false,
  pickFor,
  empty,
  emptyOther,
}: {
  pick?: boolean;
  pickFor?: number;
  empty?: React.ReactNode;
  /** Shown instead of `empty` when the only saved person is the one already picked. */
  emptyOther?: React.ReactNode;
}) {
  const [list, setList] = useState<Saved[] | null>(null);
  const [removed, setRemoved] = useState<{ item: Saved; at: number } | null>(null);
  useEffect(() => {
    const sync = () => setList(readSaved());
    sync();
    window.addEventListener("eidolum-saved", sync);
    return () => window.removeEventListener("eidolum-saved", sync);
  }, []);
  if (list === null) return null;
  const rows = pick && pickFor ? list.filter((s) => s.id !== pickFor) : list;
  // Removing says so, with a way back.
  const undo = removed && (
    <p role="status" className="flex flex-wrap items-center gap-x-4 py-1 text-body text-ink">
      Removed {removed.item.name}.
      <button
        type="button"
        onClick={() => {
          const now = readSaved().filter((r) => r.id !== removed.item.id);
          now.splice(removed.at, 0, removed.item);
          writeSaved(now);
          setRemoved(null);
        }}
        className="min-h-tap font-semibold underline underline-offset-4 hover:decoration-2"
      >
        Undo
      </button>
    </p>
  );
  if (rows.length === 0) return <>{undo}{list.length > 0 && emptyOther ? emptyOther : (empty ?? null)}</>;
  return (
    <>
    {undo}
    <ul className="divide-y divide-line border-b border-t-2 border-t-ink border-b-line">
      {rows.map((s) => (
        <li key={s.id} className="flex flex-wrap items-center justify-between gap-x-4 py-1.5 sm:px-2">
          <Link
            href={pick ? (pickFor ? `/compare?a=${pickFor}&b=${s.id}` : `/compare?a=${s.id}`) : `/forecaster/${s.id}`}
            className="inline-flex min-h-tap min-w-0 items-center truncate text-body font-extrabold text-ink underline underline-offset-4 hover:decoration-2"
          >
            {s.name}
          </Link>
          {s.record && (
            <span className="num order-last basis-full pb-1.5 text-small text-muted">
              {s.record}{s.at ? `, when saved on ${day(s.at)}` : ""}
            </span>
          )}
          {!pick && (
            <span className="flex gap-x-4 text-small">
              <Link href={`/compare?a=${s.id}`} className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
                Compare
              </Link>
              <button
                type="button"
                onClick={() => {
                  const all = readSaved();
                  setRemoved({ item: s, at: Math.max(0, all.findIndex((r) => r.id === s.id)) });
                  writeSaved(all.filter((r) => r.id !== s.id));
                }}
                className="min-h-tap font-semibold text-ink underline underline-offset-4 hover:decoration-2"
              >
                Remove<span className="sr-only"> {s.name}</span>
              </button>
            </span>
          )}
        </li>
      ))}
    </ul>
    </>
  );
}
