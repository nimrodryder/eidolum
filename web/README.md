# Eidolum: the new site (web/)

The new front end of eidolum.com, built next to the old one. The old site
(`frontend/`) is not touched and keeps running until the switch-over. The
engine, database, API (`backend/`), plug-in (`mcp/`), emails and locked record
stay as they are: this folder only shows what the API already decides.

Next.js 16 (server-rendered pages, so Google and AI assistants read real
text), Tailwind 4, TypeScript. Read `AGENTS.md` before writing code: this
Next.js version differs from older ones, and its docs are in
`node_modules/next/dist/docs/`.

## Rules this folder follows

1. **Every number and rule comes from the server.** Pages never compute
   accuracy, rank or "beat the S&P". If a page needs a new number, add it to
   the API first (then the plug-in gets it too).
2. **One file reads the API**: `lib/api/index.ts` (types in `lib/api/types.ts`).
   CI checks that every address it reads exists in the backend
   (`scripts/check-api.mjs`).
3. **Same addresses as the old site** (`/leaderboard`, `/forecaster/:id`,
   `/asset/:ticker` ...). The plug-in links to them, so they never change.
4. **One design file**: `design/tokens.css` (colors, type sizes, spacing) and
   `design/words.json` (shared wording). Pages use token names only
   (`text-ink`, `bg-wash`, `text-title`). `npm run check:design` fails on a raw
   color or a one-off size. A redesign is mostly a change to these two files.
   The brand is in `design/BRAND.md` (approved 2026-12-15) and the site's
   design system in `DESIGN.md` (lint: `npx @google/design.md lint DESIGN.md`):
   one ink on white, Overpass only, logo "Citation" [E] in
   `components/Logo.tsx`. Green and red only on the result words "Right" and
   "Wrong", never on a direction, a return, a link or a button.
5. **A small set of shared pieces** in `components/` (expert row, call row,
   stat, section, links, charts). New pages are put together from them.
6. **A switch for every section**: `lib/switches.ts`. New parts ship off, are
   checked on the preview address, then turned on.
7. **Delete nothing.** CI fails a PR that deletes or moves old-site files, or
   that changes `frontend/` and `web/` in the same PR.

## Add a page in 4 steps

1. **Data**: make sure the API has an address that returns what the page
   shows (add it in `backend/` if not, with a test).
2. **One line** in `lib/api/index.ts` that reads it, and its shape in
   `lib/api/types.ts`.
3. **The page**: a new folder under `app/` (the folder name is the address),
   built from the shared components, behind a new switch in `lib/switches.ts`
   (off at first). Unknown ids must call `notFound()` so they get a real 404.
4. **Link it both ways**: the plug-in tool that answers the same question
   returns this page's address as `eidolum_url`, and the page links to the
   related pages. Then add the address to `scripts/smoke.mjs`.

## Run it

```bash
npm install
npm run dev                       # uses the live API (api.eidolum.com)

# without network access to the API: sample data from 2026-12-14
npm run mock-api &                # http://localhost:4310
EIDOLUM_API_ORIGIN=http://localhost:4310 npm run dev
```

Checks (all run in CI, `.github/workflows/web.yml`):

```bash
npm run check:design              # only design tokens
npm run typecheck
npm run build
npm run smoke -- http://localhost:3000    # pages 200, unknown ids 404, redirects, security headers
```

Design tools run on every redesign (2026-12-15): avoid-ai-design
`detect.mjs`, `npx impeccable detect` on files and on the running pages,
design-drift's scanner against `DESIGN.md` (lock: `.design-lock` with
`BRAND=eidolum` and a copy of DESIGN.md in `.design-cache/eidolum.md`, both
git-ignored), axe-core in Chrome at phone and desktop, light and dark.

## Side by side with the old site

`next.config.ts` sends every old-site address this site does not build yet to
the old site (`OLD_SITE_ORIGIN`), using the list in `inventory/old-site.json`.
Anything not on that list gets this site's own 404 page. When a new page is
built, its address comes off the list.

Environment variables (Vercel project `eidolum-web`, root directory `web`):

| Name | What | Now |
| --- | --- | --- |
| `OLD_SITE_ORIGIN` | where old-site pages are sent | `https://www.eidolum.com` |
| `EIDOLUM_API_ORIGIN` | API server | default `https://api.eidolum.com` |
| `EIDOLUM_SITE_KEY` | secret shared with the API (`SITE_SERVER_KEY`) so its limits count visitors, not this server | not set yet (needs PR 116) |

## Before and after score

`scripts/score/score.mjs` measures a site's pages the same way every time:
status, title, canonical, words readable without JavaScript, trust signals
(out of 8), phone tap targets under 44 px, broken links, security headers.
Run it on the old and the new site and compare:

```bash
npm i -D playwright-core && npx playwright install chromium   # once
npm run score -- https://www.eidolum.com
npm run score -- https://<preview-address> --lighthouse
```

## Switch-over checklist

The domain moves only with Nimrod's OK, and only when all of these hold:

- [ ] Speed 100 on desktop, 95+ on phones (Lighthouse); first text within 3 s on a slow network
- [ ] 0 broken links; designed not-found page with a real 404
- [ ] Same 5 security headers + enforced CSP
- [ ] Tap targets 44 px; usability 32/40; at most 1 "looks AI-made" tell; trust signals 8/8
- [ ] Every address in `inventory/old-site.json` answers correctly
- [ ] The old site has its own public address (e.g. `old.eidolum.com`) and `OLD_SITE_ORIGIN` points to it
      (today it points to www.eidolum.com, which becomes this site at the switch)
- [ ] Signed-in pages (dashboard at `/` for signed-in users, my calls, settings) have an address on the old site until accounts move
- [ ] The API counts this site's server as many visitors, not one: PR 116 merged, `SITE_SERVER_KEY` on Railway and `EIDOLUM_SITE_KEY` here
