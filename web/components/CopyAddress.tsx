"use client";

import { useState } from "react";

// The plug-in address in a read-only box with a Copy button. The address is
// real text, so it can also be selected by hand when the clipboard is blocked.
export function CopyAddress({ value }: { value: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setState("copied");
    } catch {
      setState("failed");
    }
    window.setTimeout(() => setState("idle"), 4000);
  }

  return (
    <div>
      <div className="flex flex-wrap gap-2">
        <label htmlFor="plugin-address" className="sr-only">
          Eidolum address for Claude
        </label>
        <input
          id="plugin-address"
          readOnly
          value={value}
          onFocus={(e) => e.currentTarget.select()}
          translate="no"
          className="h-tap min-w-0 flex-1 basis-64 rounded-control border-2 border-ink bg-page px-3 text-small text-ink sm:text-body"
        />
        <button
          type="button"
          onClick={copy}
          className="h-tap shrink-0 rounded-control bg-ink px-4 text-body font-semibold text-page hover:opacity-90"
        >
          {state === "copied" ? "Copied" : "Copy address"}
        </button>
      </div>
      <p role="status" aria-live="polite" className="mt-2 min-h-6 text-small text-muted">
        {state === "copied" && "Copied. Now paste it in Claude (step 2)."}
        {state === "failed" && "Your browser blocked copying. Tap the address, select all, and copy it."}
      </p>
    </div>
  );
}
