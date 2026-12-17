"use client";

import { useEffect, useRef, useState } from "react";
import { isOn } from "@/lib/switches";

// A company's logo next to its ticker (old site: components/TickerLogo.jsx).
// Served by the API (/api/logo/NVDA.png, cached a month). Logos come in every
// colour and some are white or black on clear, so each sits on a small white
// tile in light and dark mode alike. No logo on file (404): nothing is shown,
// the ticker in words is always there.
export function TickerLogo({ ticker, size = "sm" }: { ticker: string; size?: "sm" | "lg" }) {
  const ref = useRef<HTMLImageElement>(null);
  const [failed, setFailed] = useState(false);
  // An image that failed before this script ran never fires onError, so look once.
  useEffect(() => {
    const img = ref.current;
    if (img && img.complete && img.naturalWidth === 0) setFailed(true);
  }, []);
  if (!isOn("logos") || !ticker || failed) return null;
  const box = size === "lg" ? "size-logo-lg" : "size-logo";
  return (
    <span aria-hidden="true" className={`inline-flex shrink-0 items-center justify-center overflow-hidden rounded-control bg-logo-tile ring-1 ring-line ${box}`}>
      {/* A plain img: logos are tiny, already cached by the API, and next/image would count them against the image quota. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        ref={ref}
        src={`/api/logo/${encodeURIComponent(ticker.toUpperCase())}.png`}
        alt=""
        loading="lazy"
        decoding="async"
        className="size-full object-contain p-0.5"
        onError={() => setFailed(true)}
      />
    </span>
  );
}
