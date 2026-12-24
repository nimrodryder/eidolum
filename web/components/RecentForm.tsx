import type { Call } from "@/lib/api";
import { resultKey } from "@/lib/words";
import { Outcome } from "./Marks";
import { heldBack } from "@/lib/held";

/**
 * The last checked calls, newest first, as the result words themselves (the only
 * place the result colours are allowed), with a count line under them and a link
 * down to the entries. Words, not a coloured strip, so it reads as a record and
 * not as a form guide.
 */
export function RecentForm({ calls, max = 10 }: { calls: Call[]; max?: number }) {
  const done = calls.filter((c) => !heldBack(c) && resultKey(c.outcome) !== "open").slice(0, max);
  if (done.length < 5) return null;
  return (
    <div className="mt-4 max-w-text">
      <p className="text-small font-semibold text-ink">
        Last {done.length} checked, newest first
      </p>
      <p className="mt-0.5 text-small">
        {done.map((c, i) => (
          <span key={c.id}>
            {i > 0 && ", "}
            <Outcome outcome={c.outcome} />
          </span>
        ))}
        .{" "}
        <a href="#calls" className="inline-flex min-h-tap items-center font-semibold text-ink underline underline-offset-4 hover:decoration-2">
          See each call
        </a>
      </p>
    </div>
  );
}
