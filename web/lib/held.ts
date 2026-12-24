// Calls the site shows but counts in no score (the API sends them with
// evaluation_deferred). Same words as the old site (frontend/src/components/
// PredictionBadge.jsx and constants/plainWords.js UNSCORED_LABEL):
// - "rechecking...": old video calls checked again against the whole video
//   (2026-12-23/24); no Right/Wrong until they pass.
// - no_date / fair_value: shown with a plain label, never scored (PR 200).
// - anything else deferred: a long-term call we have not checked yet.
export type HeldFields = { evaluation_deferred?: boolean | null; evaluation_deferred_reason?: string | null };

const LABEL: Record<string, string> = {
  no_date: "No date given, not scored",
  fair_value: "Fair value, not scored",
};

/** The short label for a call held out of every score, or null for a normal call. */
export function heldBack(c: HeldFields | null | undefined): string | null {
  if (!c?.evaluation_deferred) return null;
  const why = c.evaluation_deferred_reason ?? "";
  if (why.startsWith("rechecking")) return "Being re-checked";
  return LABEL[why] ?? "Long-term call, not checked yet";
}

/** One line on why it carries no result. */
export function heldWhy(c: HeldFields | null | undefined): string | null {
  if (!c?.evaluation_deferred) return null;
  const why = c.evaluation_deferred_reason ?? "";
  if (why.startsWith("rechecking")) return "We are checking this call again against the full video. It counts in no score until it passes.";
  if (why in LABEL) return "Shown for the record. It counts in no score.";
  return "A long-term call. We check it when its time is up.";
}
