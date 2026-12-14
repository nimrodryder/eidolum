import Link from "next/link";
import { OLD_SITE } from "@/lib/site";
import { Logo } from "./Logo";

// Top bar. On phones the main places are in the bottom tabs, so the top bar is just the logo and search.
export function SiteHeader() {
  return (
    <header className="border-b border-line bg-page">
      <div className="mx-auto flex max-w-page items-center justify-between gap-4 px-4 sm:px-6">
        <Link href="/" className="flex min-h-tap items-center py-2" aria-label="Eidolum home">
          <Logo />
        </Link>
        <nav aria-label="Main" className="hidden items-center gap-1 text-body sm:flex">
          <NavLink href="/leaderboard">Experts</NavLink>
          <NavLink href={`${OLD_SITE}/consensus`} external>
            Stocks
          </NavLink>
          <NavLink href={`${OLD_SITE}/how-it-works`} external>
            How it works
          </NavLink>
          <NavLink href="/search">Search</NavLink>
          <NavLink href={`${OLD_SITE}/login`} external>
            Log in
          </NavLink>
        </nav>
        <Link href="/search" className="flex min-h-tap items-center px-2 text-body font-semibold text-ink sm:hidden">
          Search
        </Link>
      </div>
    </header>
  );
}

function NavLink({ href, children, external = false }: { href: string; children: React.ReactNode; external?: boolean }) {
  const cls = "flex min-h-tap items-center rounded-control px-3 font-semibold text-ink hover:bg-wash";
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
