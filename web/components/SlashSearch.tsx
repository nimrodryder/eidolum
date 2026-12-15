"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

/**
 * "/" opens search from any page. Pages with a search box in view handle the key
 * themselves (SearchBox focuses its input and marks the key as handled); everywhere
 * else it goes to the search page, whose box takes the focus.
 */
export function SlashSearch() {
  const router = useRouter();
  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key !== "/" || ev.defaultPrevented || ev.metaKey || ev.ctrlKey || ev.altKey) return;
      const el = ev.target as HTMLElement | null;
      if (el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName))) return;
      // A search box in view takes the key itself (listener order changes after client moves).
      const box = document.querySelector<HTMLElement>("[data-slash-target]");
      if (box && box.offsetParent !== null) return;
      ev.preventDefault();
      router.push("/search");
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [router]);
  return null;
}
