import Link from "next/link";
import type { SealTag } from "@/lib/api";
import { day } from "@/lib/format";
import { WORDS } from "@/lib/words";

/** The day the record was first sealed. Calls made before it were sealed after they were made. */
export const SEAL_START = "2026-12-09";

/**
 * The seal line under a call. It always says when the call was sealed, so a call made
 * before 9 Dec 2026 never reads as sealed from the start (BRAND.md), and "before its
 * check day" only when the server says the seal is older than the check day.
 * Links to the call's own live check (/record/check/[id]).
 */
export function SealLink({ id, tag, said }: { id: number; tag?: SealTag; said?: string | null }) {
  if (!tag) return null;
  if (tag.label === "corrected") {
    return (
      <Link href={`/record/check/${id}`} className="inline-flex min-h-tap items-center text-ink underline underline-offset-4 hover:decoration-2">
        {WORDS.corrected} after it was sealed: see what changed
      </Link>
    );
  }
  return (
    <Link
      href={`/record/check/${id}`}
      className="inline-flex min-h-tap items-center text-muted underline decoration-dotted underline-offset-4 hover:text-ink"
    >
      {sealWords(tag, said)}
      <span className="sr-only">: check this call</span>
    </Link>
  );
}

export function sealWords(tag: SealTag, said?: string | null): string {
  if (tag.sealedAt) {
    const when = `${WORDS.sealed} ${day(tag.sealedAt)}`;
    if (tag.beforeCheckDay === true) return `${when}, before its check day`;
    if (tag.beforeCheckDay === false) return `${when}, after its check day`;
    return when;
  }
  // Older API without seal dates: what is certain from the call's own date.
  if (said && said.slice(0, 10) < SEAL_START) return `${WORDS.sealed} after it was made`;
  return WORDS.sealed;
}
