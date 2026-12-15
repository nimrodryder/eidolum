import Link from "next/link";
import { OLD_SITE } from "@/lib/site";
import { CurrentLink } from "./CurrentLink";
import { Logo } from "./Logo";

// Top bar. On phones the main places are in the bottom tabs, so the top bar is only the logo.
export function SiteHeader() {
  return (
    <header className="border-b border-line bg-page">
      <div className="mx-auto flex max-w-list items-center justify-between gap-4 px-4 sm:px-6">
        <Link href="/" className="flex min-h-tap items-center py-2" aria-label="Eidolum home">
          <Logo className="h-6 w-auto" />
        </Link>
        <nav aria-label="Main" className="hidden items-center gap-1 text-body sm:flex">
          <NavLink href="/leaderboard" also={["/forecaster"]}>Forecasters</NavLink>
          <NavLink href="/search">Search</NavLink>
          {/* Pages not moved yet: said once, in words, so nobody wonders why the look changes. */}
          <span className="ml-2 hidden whitespace-nowrap border-l border-line pl-3 text-small text-muted lg:inline">On the older site:</span>
          <span className="hidden text-small lg:contents">
            <NavLink href={`${OLD_SITE}/consensus`} external>
              What analysts say
            </NavLink>
            <NavLink href={`${OLD_SITE}/how-it-works`} external>
              How calls are checked
            </NavLink>
            <NavLink href={`${OLD_SITE}/login`} external>
              Log in
            </NavLink>
          </span>
        </nav>
      </div>
    </header>
  );
}

function NavLink({ href, children, external = false, also }: { href: string; children: React.ReactNode; external?: boolean; also?: string[] }) {
  const cls = "flex min-h-tap items-center whitespace-nowrap px-3 font-semibold text-ink underline-offset-4 hover:underline";
  return external ? (
    <a href={href} className={cls}>
      {children}
    </a>
  ) : (
    <CurrentLink href={href} className={cls} also={also}>
      {children}
    </CurrentLink>
  );
}
