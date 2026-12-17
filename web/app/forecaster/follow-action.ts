"use server";

import { headers } from "next/headers";
import { apiUrl, siteHeaders } from "@/lib/api/client";

/** error "input": the address itself is wrong (the box is marked invalid); true: sending failed. */
export type FollowState = { ok?: boolean; error?: boolean | "input"; message?: string; email?: string };

// Follow an expert by email (no account): the API sends one confirmation email
// and saves nothing until the link in it is opened. Runs on our server, so it
// works on any address and without JavaScript.
export async function followByEmail(_prev: FollowState, form: FormData): Promise<FollowState> {
  const email = String(form.get("email") ?? "").trim().slice(0, 200);
  const forecasterId = Number(form.get("forecaster_id"));
  if (!email || !Number.isInteger(forecasterId)) return { error: "input", message: "Type your email address, like you@example.com." };
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) return { error: "input", message: "That address is missing a part, like the bit after @. Check it and press the button again.", email };
  // Our own words only: the API's messages are written for developers, not readers.
  const failed = (message: string): FollowState => ({ error: true, message, email });
  // The API limits sign-ups per visitor, so pass along who the visitor is.
  const ip = (await headers()).get("x-forwarded-for")?.split(",")[0]?.trim();
  try {
    const res = await fetch(apiUrl("/follow-email/start"), {
      method: "POST",
      headers: { ...siteHeaders(ip), "content-type": "application/json", ...(ip ? { "x-forwarded-for": ip } : {}) },
      body: JSON.stringify({ email, forecaster_id: forecasterId }),
      cache: "no-store",
      signal: AbortSignal.timeout(15_000),
    });
    if (res.ok) return { ok: true, message: `Sent to ${email}. Open the link in it to confirm. Nothing is saved until you do.`, email };
    if (res.status === 429) return failed("Too many tries from here. Wait a minute, then press the button again.");
    if (res.status === 422 || res.status === 400) return failed("That address does not look right. Check it and press the button again.");
    return failed("We could not send the email just now. Your address is still in the box: press the button again in a minute.");
  } catch {
    return failed("We could not reach our email server. Your address is still in the box: press the button again in a minute.");
  }
}
