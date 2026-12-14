"use client";

import { useActionState } from "react";
import { type FollowState, followByEmail } from "@/app/forecaster/follow-action";

// "Follow by email": one short email on days this expert makes a new call or
// one of their calls gets checked. Works without JavaScript (plain form post).
export function FollowEmail({ id, name }: { id: number; name: string }) {
  const [state, action, pending] = useActionState<FollowState, FormData>(followByEmail, {});
  return (
    <form action={action} className="max-w-text">
      <input type="hidden" name="forecaster_id" value={id} />
      <label htmlFor="follow-email" className="block text-body text-ink">
        Get one short email on days {name} makes a new call or one of their calls gets checked.
      </label>
      <div className="mt-3 flex gap-2">
        <input
          id="follow-email"
          name="email"
          type="email"
          required
          autoComplete="email"
          placeholder="you@example.com"
          className="h-tap min-w-0 flex-1 rounded-control border border-line bg-page px-4 text-body text-ink placeholder:text-muted focus:border-ink"
        />
        <button disabled={pending} className="h-tap shrink-0 rounded-control bg-ink px-5 text-body font-semibold text-page hover:bg-brand-ink disabled:opacity-60">
          {pending ? "Sending" : "Follow"}
        </button>
      </div>
      <p role="status" className={`mt-2 text-small ${state.ok ? "text-up" : state.message ? "text-down" : "text-muted"}`}>
        {state.message ?? "We send a link first. Nothing is saved until you open it. Unsubscribe in one click."}
      </p>
    </form>
  );
}
