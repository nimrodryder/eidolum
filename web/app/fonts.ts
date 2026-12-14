import { IBM_Plex_Sans } from "next/font/google";

// One font for the whole site. next/font downloads it at build time and serves
// it from our own address: no request to Google when a visitor opens a page.
export const plex = IBM_Plex_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  display: "swap",
  variable: "--font-plex",
});
