"use server";

import { headers } from "next/headers";
import { apiUrl, siteHeaders } from "@/lib/api/client";

export type FollowState = { ok?: boolean; message?: string };

// Follow an expert by email (no account): the API sends one confirmation email
// and saves nothing until the link in it is opened. Runs on our server, so it
// works on any address and without JavaScript.
export async function followByEmail(_prev: FollowState, form: FormData): Promise<FollowState> {
  const email = String(form.get("email") ?? "").trim().slice(0, 200);
  const forecasterId = Number(form.get("forecaster_id"));
  if (!email || !Number.isInteger(forecasterId)) return { message: "Please enter your email address." };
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
    if (res.ok) return { ok: true, message: "Check your inbox and open the link to confirm." };
    const detail = (await res.json().catch(() => null))?.detail;
    if (res.status === 429) return { message: "Too many tries. Please wait a minute and try again." };
    return { message: typeof detail === "string" ? detail : "Could not send the email. Please try again later." };
  } catch {
    return { message: "Could not send the email. Please try again later." };
  }
}
