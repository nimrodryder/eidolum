import type { Metadata, Viewport } from "next";
import Link from "next/link";
import "./globals.css";
import { SITE, SNAPSHOT_DATE, fmtDate, old } from "@/lib/site";

export const metadata: Metadata = {
  metadataBase: new URL(SITE),
  title: { default: "Eidolum: who is actually right about stocks?", template: "%s | Eidolum" },
  description:
    "Eidolum checks public stock calls from Wall Street analysts, YouTubers and X accounts against what the stock really did, and ranks people by results.",
  openGraph: { siteName: "Eidolum", type: "website" },
};

export const viewport: Viewport = { themeColor: "#ffffff", width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body className="antialiased">
        <p className="bg-wash px-4 py-1.5 text-center text-sm text-muted">
          Design prototype · real Eidolum numbers from {fmtDate(SNAPSHOT_DATE)}
        </p>
        <header className="border-b border-line">
          <div className="mx-auto flex max-w-2xl items-center justify-between px-4 py-3">
            <Link href="/" className="text-lg font-bold tracking-tight">
              Eidolum
            </Link>
            <nav aria-label="Main" className="flex gap-5 text-[15px]">
              <Link href="/leaderboard" className="py-2 hover:underline">
                Experts
              </Link>
              <a href={old("/consensus")} className="py-2 hover:underline">
                Stocks
              </a>
              <a href={old("/how-it-works")} className="py-2 hover:underline">
                How it works
              </a>
            </nav>
          </div>
        </header>
        <main className="mx-auto max-w-2xl px-4 pb-16">{children}</main>
        <footer className="border-t border-line">
          <div className="mx-auto max-w-2xl px-4 py-6 text-sm leading-6 text-muted">
            <p>
              Eidolum reports what people said in public and how those calls turned out. It is not investment advice, and
              a good record does not promise the next call is right.
            </p>
            <p className="mt-2">Results last checked {fmtDate(SNAPSHOT_DATE)}.</p>
            <p className="mt-3 flex flex-wrap gap-x-5 gap-y-1">
              <a href={old("/about")} className="py-1 underline underline-offset-2">Who we are</a>
              <a href={old("/how-it-works")} className="py-1 underline underline-offset-2">How calls are checked</a>
              <a href={old("/record")} className="py-1 underline underline-offset-2">Locked record</a>
              <a href={old("/privacy")} className="py-1 underline underline-offset-2">Privacy</a>
              <a href={old("/terms")} className="py-1 underline underline-offset-2">Terms</a>
            </p>
          </div>
        </footer>
      </body>
    </html>
  );
}
