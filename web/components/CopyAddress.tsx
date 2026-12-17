"use client";

import { useRef, useState } from "react";

// The plug-in address in a read-only box with a Copy button. The address is
// real text, so it can also be selected by hand when the clipboard is blocked.
export function CopyAddress({ value }: { value: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const box = useRef<HTMLInputElement>(null);

  // The clipboard API first; in-app browsers and embedded views often refuse
  // it, so then select the box and use the older copy command.
  async function copy() {
    let ok = false;
    try {
      await navigator.clipboard.writeText(value);
      ok = true;
    } catch {
      const el = box.current;
      if (el) {
        el.focus();
        el.select();
        el.setSelectionRange(0, value.length);
        try {
          ok = document.execCommand("copy");
        } catch {
          ok = false;
        }
      }
    }
    setState(ok ? "copied" : "failed");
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
          ref={box}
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
        {state === "failed" && "Your browser blocked copying. The address is selected: copy it with your phone or keyboard."}
      </p>
    </div>
  );
}
