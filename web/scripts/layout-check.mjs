// Layout check (npm run layout; runs in CI, .github/workflows/web.yml): opens every kind of page in a real browser at phone, tablet
// and computer widths, with normal and big system text and in dark mode, and
// fails if any text overlaps other text, runs past the screen edge or is cut
// off (scripts/layout/detect.js says exactly what counts). A page that loads
// fine can still be unreadable: Bank of America's "1,188 289 1,351 2,828" ran
// into each other on phones (2026-12-24), and no load check could see it.
//
// The sample data (scripts/dev/mock-extra.mjs > extremes) carries the largest
// real numbers and the longest real names, so a layout that only fits small
// numbers fails here first.
//
//   node scripts/layout-check.mjs http://localhost:3000
//   node scripts/layout-check.mjs http://localhost:3000 --shots out/   (also saves a picture of each failure)

import { readFileSync, mkdirSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const base = (process.argv[2] ?? "http://localhost:3000").replace(/\/$/, "");
const shotsAt = process.argv.indexOf("--shots");
const shots = shotsAt > 0 ? process.argv[shotsAt + 1] : null;
if (shots) mkdirSync(shots, { recursive: true });
const detect = readFileSync(new URL("./layout/detect.js", import.meta.url), "utf8");

// Every kind of page, with the extreme cases first.
const pages = [
  "/",
  "/leaderboard",
  "/leaderboard?source=youtube&metric=hit_rate",
  "/leaderboard?tab=week",
  "/forecaster/4",
  "/forecaster/1084",
  "/forecaster/624",
  "/forecaster/624/calls/2",
  "/forecaster/624/industry/Technology",
  "/forecaster/624/stock/MU",
  "/asset/NVR",
  "/asset/MU",
  "/consensus",
  "/compare?a=4&b=1084",
  "/search?q=mu",
  "/search",
  "/saved",
  "/record",
  "/record/check/781000",
  "/record/check/781573",
  "/claude",
  "/this-page-does-not-exist",
];

// Width, height, text size (1.3 = phone set to large text), colour scheme.
const sizes = [
  { w: 320, h: 640, scale: 1.3, scheme: "light" },
  { w: 360, h: 760, scale: 1, scheme: "dark" },
  { w: 390, h: 844, scale: 1, scheme: "light" },
  { w: 412, h: 915, scale: 1.3, scheme: "light" },
  { w: 640, h: 900, scale: 1, scheme: "light" },
  // 753 = a 768px window less a 15px Windows scroll bar (headless Chrome has none).
  { w: 753, h: 1024, scale: 1, scheme: "light" },
  { w: 1024, h: 768, scale: 1, scheme: "dark" },
  { w: 1280, h: 800, scale: 1, scheme: "light" },
];

const browser = await chromium.launch(process.env.PW_CHROMIUM ? { executablePath: process.env.PW_CHROMIUM } : {});
let failed = 0;
let checked = 0;
for (const s of sizes) {
  const ctx = await browser.newContext({ viewport: { width: s.w, height: s.h }, colorScheme: s.scheme, isMobile: s.w < 768, hasTouch: s.w < 768 });
  const page = await ctx.newPage();
  for (const path of pages) {
    await page.goto(base + path, { waitUntil: "load", timeout: 30000 });
    // Wait for the streamed parts ("Loading the record...") to arrive, or the check sees a loading screen.
    await page.waitForFunction(() => !document.querySelector('template[id^="B:"]') && !/Loading the record/.test(document.body.innerText), null, { timeout: 20000 });
    await page.waitForTimeout(150);
    if (s.scale !== 1) await page.addStyleTag({ content: `html{font-size:${s.scale * 100}% !important}` });
    await page.evaluate(() => document.fonts.ready);
    const problems = await page.evaluate(`(() => {\n${detect.replace(/if \(typeof module[\s\S]*$/, "")}\nreturn findLayoutProblems(window);\n})()`);
    checked++;
    const tag = `${s.w}px${s.scale !== 1 ? ` text ${s.scale}x` : ""}${s.scheme === "dark" ? " dark" : ""}`;
    if (problems.length) {
      failed++;
      console.log(`FAIL ${path} at ${tag}`);
      for (const p of problems.slice(0, 8)) console.log(`     ${p.kind} ${p.px}px  ${p.text ?? ""}  [${p.where}]`);
      if (problems.length > 8) console.log(`     ... ${problems.length - 8} more`);
      if (shots) await page.screenshot({ path: `${shots}/${path.replace(/[^a-z0-9]+/gi, "_")}_${s.w}${s.scale !== 1 ? "_big" : ""}.png`, fullPage: true });
    }
  }
  await ctx.close();
}
await browser.close();
if (failed) {
  console.error(`${failed} of ${checked} page views have text that overlaps, leaves the screen or is cut off.`);
  process.exit(1);
}
console.log(`Layout check passed: ${checked} page views (${pages.length} pages x ${sizes.length} sizes), no overlapping or cut-off text.`);
