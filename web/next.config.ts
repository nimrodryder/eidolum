import type { NextConfig } from "next";
import oldSite from "./inventory/old-site.json";

// The new site and the old one run side by side (see README.md):
// - this app answers the pages it has rebuilt;
// - every other URL falls through to the old site (OLD_SITE_ORIGIN), so login,
//   compare, admin and the not-yet-rebuilt pages keep working at the same address.
const OLD_SITE = process.env.OLD_SITE_ORIGIN?.replace(/\/$/, "");
const API = "https://api.eidolum.com";

// Same protections as the old site's vercel.json, with the content policy enforced
// instead of report-only. Next.js puts small inline scripts in every page, so
// script-src needs 'unsafe-inline'; everything else stays on our own origin.
const CSP = [
  "default-src 'self'",
  "script-src 'self' 'unsafe-inline' https://va.vercel-scripts.com",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: https:",
  "font-src 'self'",
  `connect-src 'self' ${API} https://vitals.vercel-insights.com`,
  "frame-src https://www.youtube-nocookie.com https://www.youtube.com",
  "frame-ancestors 'self'",
  "base-uri 'self'",
  "form-action 'self'",
  "object-src 'none'",
].join("; ");

const securityHeaders = [
  { key: "X-Frame-Options", value: "SAMEORIGIN" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=(), usb=()" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  { key: "Content-Security-Policy", value: CSP },
];

const nextConfig: NextConfig = {
  poweredByHeader: false,
  turbopack: {
    rules: {
      "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" },
    },
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
  async redirects() {
    return [
      // Old links: /ticker/MU was always an alias of /asset/MU.
      { source: "/ticker/:symbol", destination: "/asset/:symbol", permanent: true },
    ];
  },
  async rewrites() {
    return {
      // Same as the old site: these files come straight from the API server.
      beforeFiles: [
        { source: "/sitemap.xml", destination: `${API}/sitemap.xml` },
        { source: "/robots.txt", destination: `${API}/robots.txt` },
        { source: "/api/og-image/:path*", destination: `${API}/api/og-image/:path*` },
        // Company logos (components/TickerLogo.tsx), straight from the API like the old site's edge function.
        { source: "/api/logo/:path*", destination: `${API}/api/logo/:path*` },
      ],
      afterFiles: [],
      // Every URL the old site still owns goes to it (list: inventory/old-site.json).
      // Anything else that this app does not have gets this app's own 404 page.
      fallback: OLD_SITE
        ? [
            ...oldSite.prefixes.flatMap((p) => [
              { source: `/${p}`, destination: `${OLD_SITE}/${p}` },
              { source: `/${p}/:path*`, destination: `${OLD_SITE}/${p}/:path*` },
            ]),
            ...oldSite.subPaths.map((p) => ({ source: p, destination: `${OLD_SITE}${p}` })),
            ...oldSite.files.map((f) => ({ source: `/${f}`, destination: `${OLD_SITE}/${f}` })),
          ]
        : [],
    };
  },
};

export default nextConfig;
