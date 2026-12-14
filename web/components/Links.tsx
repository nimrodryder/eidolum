import Link from "next/link";
import { OLD_SITE } from "@/lib/site";

// Links and buttons. Every one is at least 44 px tall where it is the main
// target, so it is easy to hit with a thumb.

export function TextLink({ href, children, className = "" }: { href: string; children: React.ReactNode; className?: string }) {
  return (
    <Link href={href} className={`font-semibold text-ink underline decoration-line decoration-2 underline-offset-4 hover:decoration-brand ${className}`}>
      {children}
    </Link>
  );
}

/** A link to a page that still lives on the old site (same address until the switch-over). */
export function OldLink({ path, children, className = "" }: { path: string; children: React.ReactNode; className?: string }) {
  return (
    <a href={`${OLD_SITE}${path}`} className={`font-semibold text-ink underline decoration-line decoration-2 underline-offset-4 hover:decoration-brand ${className}`}>
      {children}
    </a>
  );
}

export function MoreLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <Link href={href} className="mt-2 inline-flex min-h-tap items-center gap-1 font-semibold text-ink underline decoration-line decoration-2 underline-offset-4 hover:decoration-brand">
      {children} <span aria-hidden="true">→</span>
    </Link>
  );
}

export function ButtonLink({ href, children, external = false }: { href: string; children: React.ReactNode; external?: boolean }) {
  const cls =
    "inline-flex min-h-tap items-center justify-center rounded-control bg-ink px-5 text-body font-semibold text-page hover:bg-brand-ink";
  return external ? (
    <a href={href} className={cls}>
      {children}
    </a>
  ) : (
    <Link href={href} className={cls}>
      {children}
    </Link>
  );
}
