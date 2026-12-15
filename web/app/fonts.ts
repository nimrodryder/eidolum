import localFont from "next/font/local";

// One font for the whole site: Overpass 400/600/800 (brand: BRAND.md > Typefaces).
// SIL Open Font License 1.1, see app/fonts/OFL.txt (from @fontsource/overpass 5.3.1).
// Served from our own address: no request to an outside font host.
export const overpass = localFont({
  src: [
    { path: "./fonts/overpass-latin-400-normal.woff2", weight: "400", style: "normal" },
    { path: "./fonts/overpass-latin-600-normal.woff2", weight: "600", style: "normal" },
    { path: "./fonts/overpass-latin-800-normal.woff2", weight: "800", style: "normal" },
  ],
  display: "swap",
  variable: "--font-overpass",
});
