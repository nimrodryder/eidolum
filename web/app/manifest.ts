import type { MetadataRoute } from "next";

// Home-screen icon and name when someone adds the site to their phone.
// Icons: the [E] app tile from the approved logo (brand/logo/export).
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Eidolum",
    short_name: "Eidolum",
    description: "The public record of stock calls: who said what, and what happened next.",
    start_url: "/",
    display: "browser",
    background_color: "#ffffff", // design-ok: Paper (--color-page)
    theme_color: "#212121", // design-ok: Ink, same as the app tile
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
