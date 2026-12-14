import type { Metadata, Viewport } from "next";
import { BottomTabs } from "@/components/BottomTabs";
import { SiteFooter } from "@/components/SiteFooter";
import { SiteHeader } from "@/components/SiteHeader";
import { SITE } from "@/lib/site";
import { isOn } from "@/lib/switches";
import { publicSans } from "./fonts";
import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL(SITE),
  title: { default: "Eidolum: who is actually right about stocks?", template: "%s | Eidolum" },
  description:
    "Eidolum saves public stock calls from Wall Street analysts, YouTubers and X accounts, checks each one against what the stock really did, and ranks people by results.",
  openGraph: { siteName: "Eidolum", type: "website", images: ["/share-default.png"] },
  twitter: { card: "summary_large_image" },
  icons: { icon: [{ url: "/favicon.svg", type: "image/svg+xml" }, { url: "/favicon.ico", sizes: "48x48" }], apple: "/apple-touch-icon.png" },
};

// Browser bar color, same as --color-page (light and dark) in design/tokens.css.
export const viewport: Viewport = {
  themeColor: isOn("darkMode")
    ? [
        { media: "(prefers-color-scheme: light)", color: "#ffffff" }, // design-ok: same as --color-page
        { media: "(prefers-color-scheme: dark)", color: "#121417" }, // design-ok: same as dark --color-page
      ]
    : "#ffffff", // design-ok: same as --color-page
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={publicSans.variable} data-dark={isOn("darkMode") ? "auto" : undefined}>
      <body className="min-h-dvh antialiased">
        <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:bg-page focus:p-2">
          Skip to content
        </a>
        <SiteHeader />
        <main id="main" className="mx-auto max-w-page px-4 sm:px-6">
          {children}
        </main>
        <SiteFooter />
        {isOn("bottomTabs") && <BottomTabs />}
      </body>
    </html>
  );
}
