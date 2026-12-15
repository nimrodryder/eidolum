import Link from "next/link";
import { OLD_SITE } from "@/lib/site";

// Links and buttons. Every one is at least 44 px tall where it is the main
// target, so it is easy to hit with a thumb. Links are ink and underlined.

const LINK = "font-semibold text-ink underline decoration-1 underline-offset-4 hover:decoration-2";

export function TextLink({ href, children, className = "" }: { href: string; children: React.ReactNode; className?: string }) {
  return (
    <Link href={href} className={`${LINK} ${className}`}>
      {children}
    </Link>
  );
}

/**
 * The one mark for "this opens the older Eidolum site", used after every such link
 * text that does not already say so, so nobody lands there by surprise.
 */
export function OlderTag() {
  return (
    <>
      {" "}
      <span className="whitespace-nowrap font-normal text-muted">(older site)</span>
    </>
  );
}

/** A link to a page that still lives on the old site (same address until the switch-over). */
export function OldLink({ path, children, className = "" }: { path: string; children: React.ReactNode; className?: string }) {
  return (
    <a href={`${OLD_SITE}${path}`} className={`${LINK} ${className}`}>
      {children}
      <OlderTag />
    </a>
  );
}

export function MoreLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <Link href={href} className={`mt-3 inline-flex min-h-tap items-center ${LINK}`}>
      {children}
    </Link>
  );
}

const BUTTON = "inline-flex min-h-tap items-center justify-center rounded-control px-5 text-body font-semibold";

export function ButtonLink({
  href,
  children,
  external = false,
  quiet = false,
}: {
  href: string;
  children: React.ReactNode;
  external?: boolean;
  quiet?: boolean;
}) {
  const cls = `${BUTTON} ${quiet ? "border-2 border-ink text-ink hover:bg-wash" : "bg-ink text-page hover:opacity-90"}`;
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
