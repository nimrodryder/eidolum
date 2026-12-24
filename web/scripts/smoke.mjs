// Quick check that the main addresses answer the way they must: pages 200,
// unknown experts and stocks a real 404 (not a 200 "not found" page), old
// addresses redirect, and the 5 security headers + enforced CSP are sent.
// No browser needed, so it runs in CI on every PR.
//
//   node scripts/smoke.mjs http://localhost:3000

const base = (process.argv[2] ?? "http://localhost:3000").replace(/\/$/, "");
const expect = [
  ["/", 200],
  ["/leaderboard", 200],
  ["/leaderboard?source=youtube&metric=hit_rate", 200],
  ["/forecaster/624", 200],
  ["/forecaster/624/calls/2", 200],
  ["/asset/MU", 200],
  ["/consensus", 200],
  ["/consensus?sector=Technology&sort=bullish", 200],
  ["/forecaster/624/industry/Technology", 200],
  ["/forecaster/624/industry/Nope", 404],
  ["/search?q=mu", 200],
  ["/llms.txt", 200],
  ["/claude", 200],
  ["/record", 200],
  ["/record/check/781000", 200],
  ["/record/check/781573", 200],
  ["/record/check/abc", 404],
  ["/record/check/999999999", 404],
  ["/plugin-icon-512.png", 200],
  ["/forecaster/99999999", 404],
  ["/forecaster/abc", 404],
  ["/asset/ZZZZQ", 404],
  ["/this-page-does-not-exist", 404],
  ["/ticker/mu", 308, "/asset/mu"],
  ["/asset/mu", 308, "/asset/MU"],
  ["/analyst/ruben-roy", 308, "/forecaster/624"],
];
const headers = ["x-frame-options", "x-content-type-options", "referrer-policy", "permissions-policy", "content-security-policy"];

let failed = 0;
for (const [path, status, to] of expect) {
  const res = await fetch(base + path, { redirect: "manual" });
  const loc = res.headers.get("location") ?? "";
  const ok = res.status === status && (!to || loc.endsWith(to));
  if (!ok) failed++;
  console.log(`${ok ? "ok  " : "FAIL"} ${path} -> ${res.status}${loc ? ` ${loc}` : ""}${ok ? "" : ` (expected ${status}${to ? ` ${to}` : ""})`}`);
}
const home = await fetch(base + "/");
for (const h of headers) {
  if (!home.headers.get(h)) {
    failed++;
    console.log(`FAIL header ${h} missing`);
  }
}
if (failed) {
  console.error(`${failed} check(s) failed`);
  process.exit(1);
}
console.log("All address and header checks passed.");
