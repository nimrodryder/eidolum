import Link from "next/link";
import { OLD_SITE } from "@/lib/site";
import { navGroups } from "@/lib/nav";
import { isOn } from "@/lib/switches";
import { CurrentLink } from "./CurrentLink";
import { EscCloses } from "./EscCloses";
import { Logo } from "./Logo";

// Every page still on the older site, grouped as in the phone "More" sheet (lib/nav.ts).
const OLDER = navGroups().filter((g) => g.older && g.items.length > 0);

// Top bar. On phones and small tablets (under 768px) the main places are in the
// bottom tabs, so the top bar is only the logo. From 768px the six places sit
// here, set small and close until 1024px so they fit on one line.
export function SiteHeader() {
  return (
    <header className="border-b border-line bg-page">
      <div className="mx-auto flex max-w-page items-center justify-between gap-4 px-4 py-1 sm:px-6 lg:px-8">
        <Link href="/" className="flex min-h-tap items-center py-2" aria-label="Eidolum home">
          <Logo className="h-6 w-auto" />
        </Link>
        <nav aria-label="Main" className="hidden items-center text-small md:flex lg:gap-1 lg:text-body">
          <NavLink href="/leaderboard" also={["/forecaster"]}>Forecasters</NavLink>
          {isOn("stocksList") && <NavLink href="/consensus" also={["/asset"]}>Stocks</NavLink>}
          <NavLink href="/search">
            Search
            <kbd aria-hidden="true" title="Press / on any page" className="ml-1.5 hidden rounded-control border border-line px-1.5 text-small font-normal text-muted lg:inline">
              /
            </kbd>
          </NavLink>
          {isOn("savedList") && <NavLink href="/saved">Your list</NavLink>}
          {isOn("compare") && <NavLink href="/compare">Compare</NavLink>}
          {/* Pages not moved yet: one fold, named in words, so nobody wonders why the look changes. */}
          <details className="group relative">
            <summary className="flex min-h-tap cursor-pointer list-none items-center gap-1 whitespace-nowrap px-2 font-semibold lg:px-3 text-ink [&::-webkit-details-marker]:hidden">
              Older site <span aria-hidden="true" className="group-open:rotate-180">▾</span>
            </summary>
            <EscCloses />
            <div className="absolute right-0 top-full z-30 max-h-sheet w-80 overflow-y-auto border-2 border-ink bg-page text-small shadow-lg">
              {OLDER.map((g) => (
                <div key={g.group}>
                  <p className="px-4 pt-3 pb-1 font-semibold text-muted">{g.group}</p>
                  <ul>
                    {g.items.map(({ href, label }) => (
                      <li key={href}>
                        <a href={`${OLD_SITE}${href}`} className="flex min-h-tap items-center border-b border-line px-4 text-ink hover:bg-wash">
                          {label}
                        </a>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </details>
        </nav>
      </div>
    </header>
  );
}

function NavLink({ href, children, external = false, also }: { href: string; children: React.ReactNode; external?: boolean; also?: string[] }) {
  const cls = "flex min-h-tap items-center whitespace-nowrap px-2 font-semibold lg:px-3 text-ink underline-offset-4 hover:underline";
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
