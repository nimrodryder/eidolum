// API contract check: every server address the site reads must exist in the
// backend, as a GET. Runs in CI against the backend's own OpenAPI list, built
// from the code (the live API keeps its docs switched off).
//
//   cd backend && python -c "import json, main; json.dump(main.app.openapi(), open('/tmp/openapi.json', 'w'))"
//   cd web && node scripts/check-api.mjs /tmp/openapi.json
//
// The site reads the API in one file only (lib/api/index.ts), so that is the
// only file this looks at. The plug-in (mcp/) has the same kind of check in
// its own tests.

import { readFileSync } from "node:fs";

const specPath = process.argv[2];
if (!specPath) {
  console.error("usage: node scripts/check-api.mjs <openapi.json>");
  process.exit(2);
}
const spec = JSON.parse(readFileSync(specPath, "utf8"));
const src = readFileSync(new URL("../lib/api/index.ts", import.meta.url), "utf8");

// "/homepage-data" and `/forecaster/${id}/track-record` -> /api/homepage-data, /api/forecaster/{}/track-record
const called = new Set();
for (const m of src.matchAll(/apiGet<[^(]*>\(\s*(["`])(\/[^"`]*)\1/g)) {
  called.add("/api" + m[2].replace(/\$\{[^}]+\}/g, "{}"));
}
const shape = (p) => p.replace(/\{[^}]+\}/g, "{}");
const gets = new Map();
for (const [p, ops] of Object.entries(spec.paths ?? {})) if (ops.get) gets.set(shape(p), p);

const missing = [...called].filter((p) => !gets.has(p));
if (called.size === 0) {
  console.error("API check found no calls in lib/api/index.ts: the pattern needs updating.");
  process.exit(1);
}
if (missing.length) {
  console.error(`API check failed: the site reads ${missing.length} address(es) the backend does not have:\n` + missing.join("\n"));
  process.exit(1);
}
console.log(`API check passed: all ${called.size} addresses the site reads exist in the backend.`);
