// Design check: pages and components must use the names in design/tokens.css
// (text-ink, bg-wash, text-title, rounded-card ...), never raw colors or
// one-off sizes. That is what makes the next redesign a one-file change.
//
//   npm run check:design
//
// Fails on:
//   - a raw hex color (#d4a843) in app/ or components/
//   - a Tailwind one-off value such as text-[18px], bg-[#fff], p-[13px]
// Allowed: env(...) values (phone safe areas), and any line that ends with a
// comment containing "design-ok" plus the reason.

import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const root = new URL("..", import.meta.url).pathname;
const dirs = ["app", "components"];
const files = [];
const walk = (d) => {
  for (const name of readdirSync(d)) {
    const p = join(d, name);
    if (statSync(p).isDirectory()) walk(p);
    else if (/\.(tsx|ts|css)$/.test(name)) files.push(p);
  }
};
for (const d of dirs) walk(join(root, d));

const hex = /#[0-9a-fA-F]{3,8}\b/;
const oneOff = /\b[a-z][a-z0-9-]*-\[(?!env\()[^\]]+\]/;
const problems = [];

for (const file of files) {
  const lines = readFileSync(file, "utf8").split("\n");
  lines.forEach((line, i) => {
    if (line.includes("design-ok")) return;
    const code = line.replace(/\/\/.*$/, "").replace(/\{\/\*.*?\*\/\}/g, "");
    // ids in links (#weekly-email) are not colors: only flag hex inside quotes that look like colors
    const h = code.match(hex);
    if (h && /["'`\s(:]#[0-9a-fA-F]{3,8}\b/.test(code) && !/href|id=|#[a-z-]{4,}/.test(code.slice(Math.max(0, h.index - 12), h.index + 12))) {
      problems.push(`${relative(root, file)}:${i + 1}  raw color ${h[0]}: use a color from design/tokens.css`);
    }
    const o = code.match(oneOff);
    if (o) problems.push(`${relative(root, file)}:${i + 1}  one-off value ${o[0]}: add a token to design/tokens.css`);
  });
}

if (problems.length) {
  console.error(`Design check failed (${problems.length}):\n` + problems.join("\n"));
  process.exit(1);
}
console.log(`Design check passed: ${files.length} files use only design tokens.`);
