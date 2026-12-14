import { Public_Sans } from "next/font/google";

// One font for the whole site (brand kit: Public Sans 400/600/700, OFL).
// next/font downloads it at build time and serves it from our own address:
// no request to Google when a visitor opens a page.
export const publicSans = Public_Sans({
  subsets: ["latin"],
  weight: ["400", "600", "700"],
  display: "swap",
  variable: "--font-public-sans",
});
