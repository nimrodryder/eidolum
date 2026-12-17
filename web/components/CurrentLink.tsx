"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

/** A site link that says when it is the page you are on (aria-current + a thicker underline). */
export function CurrentLink({
  href,
  className,
  children,
  also = [],
}: {
  href: string;
  className: string;
  children: React.ReactNode;
  /** Other address starts that belong to the same place, e.g. /forecaster under Forecasters. */
  also?: string[];
}) {
  const path = usePathname() ?? "";
  const here = href === "/" ? path === "/" : [href, ...also].some((p) => path === p || path.startsWith(`${p}/`));
  return (
    <Link href={href} aria-current={here ? "page" : undefined} className={`${className} ${here ? "underline decoration-2" : ""}`}>
      {children}
    </Link>
  );
}
