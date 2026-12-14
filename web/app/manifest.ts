import type { MetadataRoute } from "next";

// Home-screen icon and name when someone adds the site to their phone.
// Icons come from the brand kit (public/).
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Eidolum",
    short_name: "Eidolum",
    description: "Public stock calls checked against what the stock really did.",
    start_url: "/",
    display: "browser",
    background_color: "#121417", // design-ok: brand kit dark page, same as the app icon
    theme_color: "#121417", // design-ok: same
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
