"use client";

import { usePathname } from "next/navigation";

/** Underlines a label (e.g. the "More" tab) when the page you are on lives under it. */
export function HereMark({ paths, children }: { paths: string[]; children: React.ReactNode }) {
  const path = usePathname() ?? "";
  const here = paths.some((p) => path === p || path.startsWith(`${p}/`));
  return (
    <span className={here ? "underline decoration-2 underline-offset-4" : undefined}>
      {children}
      {here && <span className="sr-only"> (you are on a page in here)</span>}
    </span>
  );
}
