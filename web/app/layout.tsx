import type { Metadata, Viewport } from "next";
import { BottomTabs } from "@/components/BottomTabs";
import { SiteFooter } from "@/components/SiteFooter";
import { SiteHeader } from "@/components/SiteHeader";
import { SlashSearch } from "@/components/SlashSearch";
import { SITE } from "@/lib/site";
import { isOn } from "@/lib/switches";
import { overpass } from "./fonts";
import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL(SITE),
  title: { default: "Eidolum: who\u2019s actually right about stocks?", template: "%s | Eidolum" },
  description:
    "Eidolum keeps the public record of stock calls: who said what about a stock, when, and what the stock did next. Analysts, YouTubers and X accounts, one rule for everyone.",
  openGraph: { siteName: "Eidolum", type: "website", images: ["/share-default.png"] },
  twitter: { card: "summary_large_image" },
  icons: { icon: [{ url: "/favicon.svg", type: "image/svg+xml" }, { url: "/favicon.ico", sizes: "48x48" }], apple: "/apple-touch-icon.png" },
};

// Browser bar color, same as --color-page (light and dark) in design/tokens.css.
export const viewport: Viewport = {
  themeColor: isOn("darkMode")
    ? [
        { media: "(prefers-color-scheme: light)", color: "#ffffff" }, // design-ok: same as --color-page
        { media: "(prefers-color-scheme: dark)", color: "#171717" }, // design-ok: same as dark --color-page
      ]
    : "#ffffff", // design-ok: same as --color-page
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={overpass.variable} data-dark={isOn("darkMode") ? "auto" : undefined}>
      <body className="min-h-dvh antialiased">
        <a href="#main" className="absolute left-2 top-2 z-50 -translate-y-24 border-2 border-ink bg-page p-2 font-semibold text-ink focus:translate-y-0">
          Skip to content
        </a>
        <SiteHeader />
        <main id="main" className="mx-auto max-w-page px-4 sm:px-6 lg:px-8">
          {children}
        </main>
        <SiteFooter />
        {isOn("bottomTabs") && <BottomTabs />}
        <SlashSearch />
      </body>
    </html>
  );
}
