import { OLD_SITE } from "@/lib/site";
import { isOn } from "@/lib/switches";
import { CurrentLink } from "./CurrentLink";
import { EscCloses } from "./EscCloses";
import { HereMark } from "./HereMark";

// Phone-only tab bar: the three places people need, plus "More" for everything
// else the site has (it opens without JavaScript, using <details>).
const MORE: { group: string; older: boolean; items: { href: string; label: string }[] }[] = [
  {
    group: "Yours",
    older: false,
    items: [
      ...(isOn("savedList") ? [{ href: "/saved", label: "Your saved forecasters" }] : []),
      ...(isOn("compare") ? [{ href: "/compare", label: "Compare two forecasters" }] : []),
    ],
  },
  {
    group: "Explore",
    older: true,
    items: [
      { href: "/consensus", label: "What analysts say about each stock" },
      { href: "/smart-money", label: "Open calls, with each forecaster's record" },
      { href: "/discover", label: "Industries and themes" },
      { href: "/check", label: "Check a YouTube video" },
    ],
  },
  {
    group: "About and account",
    older: true,
    items: [
      { href: "/how-it-works", label: "How calls are checked" },
      { href: "/about", label: "Who we are" },
      { href: "/login", label: "Log in" },
    ],
  },
];

export function BottomTabs() {
  return (
    <nav
      aria-label="Tabs"
      className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-page pb-[env(safe-area-inset-bottom)] sm:hidden"
    >
      <ul className="grid grid-cols-4">
        <Tab href="/" label="Home" icon="M3 10.5 12 3l9 7.5V21h-6v-6H9v6H3z" />
        <Tab
          href="/leaderboard"
          also={["/forecaster"]}
          label="Forecasters"
          icon="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"
        />
        <Tab
          href="/search"
          also={["/asset"]}
          label="Search"
          icon="M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM21 21l-5-5"
        />
        <li>
          <details className="group">
            <summary className="flex h-14 cursor-pointer list-none flex-col items-center justify-center gap-0.5 text-small text-ink decoration-2 underline-offset-4 group-open:font-semibold [&::-webkit-details-marker]:hidden">
              <Icon d="M4 6h16M4 12h16M4 18h16" />
              <HereMark paths={MORE[0].items.map((m) => m.href)}>More</HereMark>
            </summary>
            {/* Dims the page while the sheet is open; a tap on it closes the sheet. */}
            <div data-scrim aria-hidden="true" className="fixed inset-x-0 top-0 bottom-14 bg-scrim" />
            <div className="absolute inset-x-0 bottom-full max-h-sheet overflow-y-auto overscroll-contain border-t-2 border-ink bg-page shadow-lg">
              {MORE.map((g) => (
                <div key={g.group}>
                  <p className="px-5 pt-3 text-small font-semibold text-muted">
                    {g.group}
                    {g.older && <span className="font-normal"> (older site)</span>}
                  </p>
                  <ul>
                    {g.items.map((m) => (
                      <li key={m.href}>
                        <a
                          href={g.older ? `${OLD_SITE}${m.href}` : m.href}
                          className="flex min-h-tap items-center border-b border-line px-5 text-body text-ink"
                        >
                          {m.label}
                        </a>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
              <EscCloses closeButton />
            </div>
          </details>
        </li>
      </ul>
    </nav>
  );
}

function Tab({
  href,
  label,
  icon,
  also,
}: {
  href: string;
  label: string;
  icon: string;
  also?: string[];
}) {
  return (
    <li>
      <CurrentLink
        href={href}
        also={also}
        className="flex h-14 flex-col items-center justify-center gap-0.5 text-small text-ink"
      >
        <Icon d={icon} />
        {label}
      </CurrentLink>
    </li>
  );
}

function Icon({ d }: { d: string }) {
  return (
    <svg
      width="22"
      height="22"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={d} />
    </svg>
  );
}
