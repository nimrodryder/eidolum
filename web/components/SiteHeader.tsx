import Link from "next/link";
import { OLD_SITE } from "@/lib/site";
import { CurrentLink } from "./CurrentLink";
import { EscCloses } from "./EscCloses";
import { Logo } from "./Logo";

const OLDER: [string, string][] = [
  ["/consensus", "What analysts say"],
  ["/how-it-works", "How calls are checked"],
  ["/login", "Log in"],
];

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
          <NavLink href="/search">
            Search
            <kbd aria-hidden="true" title="Press / on any page" className="ml-1.5 hidden rounded-control border border-line px-1.5 text-small font-normal text-muted lg:inline">
              /
            </kbd>
          </NavLink>
          {/* Pages not moved yet: said once, in words, so nobody wonders why the look changes. */}
          <span className="ml-2 hidden whitespace-nowrap border-l border-line pl-3 text-small text-muted lg:inline">On the older site:</span>
          {/* Between phone and wide screens there is no room for them in a row: one fold instead. */}
          <details className="group relative lg:hidden">
            <summary className="flex min-h-tap cursor-pointer list-none items-center gap-1 whitespace-nowrap px-3 font-semibold text-ink [&::-webkit-details-marker]:hidden">
              Older site <span aria-hidden="true" className="group-open:rotate-180">▾</span>
            </summary>
            <EscCloses />
            <ul className="absolute right-0 top-full z-30 w-64 border-2 border-ink bg-page text-small shadow-lg">
              {OLDER.map(([href, label]) => (
                <li key={href}>
                  <a href={`${OLD_SITE}${href}`} className="flex min-h-tap items-center border-b border-line px-4 text-ink hover:bg-wash">
                    {label}
                  </a>
                </li>
              ))}
            </ul>
          </details>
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
