import Link from "next/link";
import { OLD_SITE } from "@/lib/site";

// Phone-only tab bar: the three places people need, plus "More" for everything
// else the site has (it opens without JavaScript, using <details>).
const MORE = [
  { href: "/consensus", label: "What analysts say about each stock" },
  { href: "/smart-money", label: "Calls from the most accurate experts" },
  { href: "/discover", label: "Industries, themes and heat map" },
  { href: "/check", label: "Check a YouTube video" },
  { href: "/how-it-works", label: "How we check every call" },
  { href: "/about", label: "Who we are" },
  { href: "/login", label: "Log in" },
];

export function BottomTabs() {
  return (
    <nav
      aria-label="Tabs"
      className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-page pb-[env(safe-area-inset-bottom)] sm:hidden"
    >
      <ul className="grid grid-cols-4">
        <Tab href="/" label="Home" icon="M3 10.5 12 3l9 7.5V21h-6v-6H9v6H3z" />
        <Tab href="/leaderboard" label="Experts" icon="M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0zM7 6H4v1a3 3 0 0 0 3 3M17 6h3v1a3 3 0 0 1-3 3" />
        <Tab href="/search" label="Search" icon="M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM21 21l-5-5" />
        <li>
          <details className="group">
            <summary className="flex h-14 cursor-pointer list-none flex-col items-center justify-center gap-0.5 text-small text-muted [&::-webkit-details-marker]:hidden">
              <Icon d="M4 6h16M4 12h16M4 18h16" />
              More
            </summary>
            <ul className="absolute inset-x-0 bottom-full border-t border-line bg-page shadow-lg">
              {MORE.map((m) => (
                <li key={m.href}>
                  <a href={`${OLD_SITE}${m.href}`} className="flex min-h-14 items-center border-b border-line px-5 text-body text-ink">
                    {m.label}
                  </a>
                </li>
              ))}
            </ul>
          </details>
        </li>
      </ul>
    </nav>
  );
}

function Tab({ href, label, icon }: { href: string; label: string; icon: string }) {
  return (
    <li>
      <Link href={href} className="flex h-14 flex-col items-center justify-center gap-0.5 text-small text-muted hover:text-ink">
        <Icon d={icon} />
        {label}
      </Link>
    </li>
  );
}

function Icon({ d }: { d: string }) {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}
