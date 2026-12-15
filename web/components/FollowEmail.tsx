"use client";

import { useActionState } from "react";
import { type FollowState, followByEmail } from "@/app/forecaster/follow-action";

// "Follow by email": one short email on days this expert makes a new call or
// one of their calls gets checked. Works without JavaScript (plain form post).
export function FollowEmail({ id, name }: { id: number; name: string }) {
  const [state, action, pending] = useActionState<FollowState, FormData>(followByEmail, {});
  return (
    <form action={action} noValidate className="max-w-text">
      <input type="hidden" name="forecaster_id" value={id} />
      <p id="follow-email-what" className="text-body text-ink">
        One short email on days {name} makes a new call or one of their calls gets checked.
      </p>
      <label htmlFor="follow-email" className="mt-3 block text-small font-semibold text-ink">
        Your email
      </label>
      <div className="mt-1 flex flex-wrap gap-2">
        <input
          id="follow-email"
          name="email"
          type="email"
          required
          autoComplete="email"
          aria-describedby="follow-email-what follow-email-status"
          aria-invalid={state.error ? true : undefined}
          defaultValue={state.email}
          key={state.email ?? ""}
          placeholder="you@example.com"
          className={`h-tap min-w-48 flex-1 rounded-control border-2 bg-page px-3 ${"border-ink"} text-body text-ink placeholder:text-muted`}
        />
        <button type="submit" disabled={pending} className="h-tap shrink-0 rounded-control bg-ink px-4 text-body font-semibold text-page hover:opacity-90 disabled:opacity-60">
          {pending ? "Sending…" : "Email me their calls"}
        </button>
      </div>
      <p id="follow-email-status" role="status" className={`mt-2 text-small ${state.error ? "font-semibold text-ink" : state.ok ? "font-semibold text-ink" : "text-muted"}`}>
        {state.error ? "Not sent. " : null}
        {state.message ?? "We send a link first. Nothing is saved until you open it. Unsubscribe in one click."}
      </p>
    </form>
  );
}
