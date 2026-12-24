// Before/after score for the site: run it on the old site and the new one with the
// same pages and compare. Used before every switch-over decision.
//
//   node scripts/score/score.mjs https://www.eidolum.com [--pages /,/leaderboard,/forecaster/624,/asset/MU]
//   node scripts/score/score.mjs http://localhost:3000 --lighthouse
//
// Checks, per page, on a 390 px phone screen:
//   trust      the 8 trust signals (not advice, last checked, who we are, how calls are checked,
//              what a number rests on, locked record, privacy, contact)
//   tap        links and buttons smaller than 44 px (Apple's minimum), not counting links inside sentences
//   words      words in the HTML before any JavaScript runs (what Google and share previews see)
//   canonical  the page's canonical address
//   status     HTTP status; links: every same-site link on the page is fetched and must not answer 404/5xx
//   headers    the 5 security headers + an enforced content policy
// --lighthouse also runs Lighthouse (phone) if `npx lighthouse` is available.
// Needs Chrome (CHROME_PATH, default /usr/bin/google-chrome) and playwright-core.
import { execFileSync } from "node:child_process";
import fs from "node:fs";

const args = process.argv.slice(2);
const base = (args.find((a) => /^https?:\/\//.test(a)) ?? "http://localhost:3000").replace(/\/$/, "");
const pagesArg = args[args.indexOf("--pages") + 1];
const pages = args.includes("--pages") ? pagesArg.split(",") : ["/", "/leaderboard", "/forecaster/624", "/asset/MU"];
const { chromium } = await import(process.env.PLAYWRIGHT ?? "playwright-core");

const TRUST = {
  notAdvice: /not (investment|financial) advice/i,
  lastChecked: /(last checked|last updated|as of [A-Z][a-z]+ \d)/i,
  whoWeAre: /(who we are|about us)/i,
  howChecked: /(how it works|how calls are checked|how we check)/i,
  sampleSize: /(right on [\d,]+ of [\d,]+|[\d,]+ of [\d,]+ (calls|checked)|[\d,]+ calls checked)/i,
  lockedRecord: /locked record/i,
  privacy: /privacy/i,
  contact: /(contact|mailto:)/i,
};
const HEADERS = ["x-frame-options", "x-content-type-options", "referrer-policy", "permissions-policy", "cross-origin-opener-policy"];

const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH ?? "/usr/bin/google-chrome" });
const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
const report = { base, at: new Date().toISOString(), pages: [] };
const linkStatus = new Map();

for (const path of pages) {
  const url = base + path;
  const raw = await fetch(url, { redirect: "manual" });
  const html = await raw.text();
  const noJsWords = html
    .replace(/<script[\s\S]*?<\/script>/g, " ")
    .replace(/<style[\s\S]*?<\/style>/g, " ")
    .replace(/<[^>]+>/g, " ")
    .split(/\s+/)
    .filter((w) => /[a-z]/i.test(w)).length;
  const headers = Object.fromEntries(HEADERS.map((h) => [h, raw.headers.has(h)]));
  headers["content-security-policy (enforced)"] = raw.headers.has("content-security-policy");

  const page = await ctx.newPage();
  await page.goto(url, { waitUntil: "load", timeout: 30000 });
  await page.waitForTimeout(1500);
  const r = await page.evaluate(() => {
    const vis = (el) => {
      const b = el.getBoundingClientRect();
      const s = getComputedStyle(el);
      return b.width > 1 && b.height > 1 && s.visibility !== "hidden" && s.display !== "none";
    };
    const inSentence = (el) => el.tagName === "A" && el.closest("p") && el.closest("p").innerText.trim().length > el.innerText.trim().length + 15;
    const targets = [...document.querySelectorAll("a, button, summary, select, input")].filter(vis);
    const small = targets.filter((el) => !inSentence(el) && el.getBoundingClientRect().height < 43.5);
    return {
      text: document.body.innerText,
      html: document.body.innerHTML,
      canonical: document.querySelector('link[rel="canonical"]')?.href ?? null,
      title: document.title,
      tapTargets: targets.length,
      smallTargets: small.length,
      smallExamples: small.slice(0, 5).map((el) => `${el.tagName.toLowerCase()} "${el.innerText.trim().slice(0, 30)}" ${Math.round(el.getBoundingClientRect().height)}px`),
      links: [...document.querySelectorAll("a[href]")].map((a) => a.href).filter((h) => h.startsWith(location.origin)),
    };
  });
  await page.close();
  const trust = Object.fromEntries(Object.entries(TRUST).map(([k, re]) => [k, re.test(r.text) || (k === "contact" && re.test(r.html))]));

  const broken = [];
  for (const link of new Set(r.links.map((l) => l.split("#")[0]))) {
    if (!linkStatus.has(link)) {
      const s = await fetch(link, { redirect: "follow" }).then((x) => x.status).catch(() => 0);
      linkStatus.set(link, s);
    }
    const s = linkStatus.get(link);
    if (s === 0 || s === 404 || s >= 500) broken.push(`${s} ${link.replace(base, "")}`);
  }

  const row = {
    path,
    status: raw.status,
    title: r.title,
    canonical: r.canonical,
    noJsWords,
    trust: `${Object.values(trust).filter(Boolean).length}/8`,
    trustMissing: Object.entries(trust).filter(([, v]) => !v).map(([k]) => k),
    tapTargetsUnder44: `${r.smallTargets} of ${r.tapTargets}`,
    smallExamples: r.smallExamples,
    brokenLinks: broken,
    headers,
  };
  if (args.includes("--lighthouse")) {
    try {
      const out = execFileSync("npx", ["--yes", "lighthouse", url, "--quiet", "--output=json", "--form-factor=mobile", "--only-categories=performance,accessibility,best-practices,seo", "--chrome-flags=--headless=new --no-sandbox"], { maxBuffer: 64 << 20, env: { ...process.env, CHROME_PATH: process.env.CHROME_PATH ?? "/usr/bin/google-chrome" } });
      const j = JSON.parse(out.toString());
      row.lighthouse = Object.fromEntries(Object.entries(j.categories).map(([k, v]) => [k, Math.round(v.score * 100)]));
    } catch (e) {
      row.lighthouse = `not run: ${String(e).slice(0, 80)}`;
    }
  }
  report.pages.push(row);
  console.log(JSON.stringify(row));
}
await browser.close();
const file = `score-${new URL(base).hostname}.json`;
fs.writeFileSync(file, JSON.stringify(report, null, 1));
console.log(`saved ${file}`);
