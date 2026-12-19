import { isOn } from "./switches";

// Every place the site has, in one list, so the phone "More" sheet and the
// desktop menu always show the same pages. Pages that are not rebuilt yet live
// on the older site (older: true); they are listed here so no page the old site
// had is ever hard to reach (Nimrod, 2026-12-17: bring back everything that
// dropped out of the menus). When a page is rebuilt, move it to a new-site group.

export type NavItem = { href: string; label: string };
export type NavGroup = { group: string; older: boolean; items: NavItem[] };

export function navGroups(): NavGroup[] {
  return [
    {
      group: "Yours",
      older: false,
      items: [
        ...(isOn("stocksList") ? [{ href: "/consensus", label: "Stocks: what forecasters say about each" }] : []),
        ...(isOn("savedList") ? [{ href: "/saved", label: "Your list" }] : []),
        ...(isOn("compare") ? [{ href: "/compare", label: "Compare two forecasters" }] : []),
        ...(isOn("sealedRecord") ? [{ href: "/record", label: "Sealed record and corrections" }] : []),
      ],
    },
    {
      group: "Explore",
      older: true,
      items: [
        ...(isOn("stocksList") ? [] : [{ href: "/consensus", label: "What analysts say about each stock" }]),
        { href: "/smart-money", label: "Top calls: open calls, with each forecaster's record" },
        { href: "/activity", label: "Latest calls" },
        { href: "/discover", label: "Industries, themes and heat map" },
        { href: "/earnings", label: "Earnings this week" },
        { href: "/check", label: "Check a YouTube video" },
      ],
    },
    {
      group: "About and account",
      older: true,
      items: [
        { href: "/how-it-works", label: "How calls are checked" },
        ...(isOn("sealedRecord") ? [] : [{ href: "/record", label: "Sealed record and corrections" }]),
        { href: "/about", label: "Who we are" },
        { href: "/login", label: "Log in" },
      ],
    },
  ];
}
