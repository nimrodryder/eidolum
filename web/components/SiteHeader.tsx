import Link from "next/link";
import { OLD_SITE } from "@/lib/site";
import { Logo } from "./Logo";

// Top bar. On phones the main places are in the bottom tabs, so the top bar is the logo and Search.
export function SiteHeader() {
  return (
    <header className="border-b border-line bg-page">
      <div className="mx-auto flex max-w-page items-center justify-between gap-4 px-4 sm:px-6">
        <Link href="/" className="flex min-h-tap items-center py-2" aria-label="Eidolum home">
          <Logo className="h-6 w-auto" />
        </Link>
        <nav aria-label="Main" className="hidden items-center gap-1 text-body sm:flex">
          <NavLink href="/leaderboard">Forecasters</NavLink>
          <NavLink href={`${OLD_SITE}/consensus`} external>
            Stocks
          </NavLink>
          <NavLink href={`${OLD_SITE}/how-it-works`} external>
            How calls are checked
          </NavLink>
          <NavLink href="/search">Search</NavLink>
          <NavLink href={`${OLD_SITE}/login`} external>
            Log in
          </NavLink>
        </nav>
        <Link href="/search" className="flex min-h-tap items-center px-2 text-body font-semibold text-ink underline underline-offset-4 sm:hidden">
          Search
        </Link>
      </div>
    </header>
  );
}

function NavLink({ href, children, external = false }: { href: string; children: React.ReactNode; external?: boolean }) {
  const cls = "flex min-h-tap items-center px-3 font-semibold text-ink underline-offset-4 hover:underline";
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
