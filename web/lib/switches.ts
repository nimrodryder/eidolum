// One switch per section. A new section ships OFF, gets checked on the preview
// address, then is turned on here with a one-word change. Same idea as the old
// site's frontend/src/config/uiSwitches.js. Nothing is deleted to hide it.

export const SWITCHES = {
  /** Home: "Where forecasters near the top agree" (stocks where 2+ of them made the same call). */
  homeTopCalls: true,
  /** Home: "Where forecasters are split" (stocks split between up and down). */
  homeExpertsDisagree: true,
  /** Home: the weekly email link. OFF 2026-12-15: the email is a "top picks" product and the
   *  approved brand says no "top picks" wording; needs Nimrod's wording before it comes back. */
  homeWeeklyEmail: false,
  /** Experts list: "This week" and "Just checked" views. */
  boardExtraViews: true,
  /** Expert page: chart of their record against the S&P 500. */
  // Off 2026-12-15: "$100 on each up call" reads as a promise of profit (brand voice QA). Needs a % version first.
  expertChart: false,
  /** Expert page: follow this expert by email. */
  expertFollowEmail: true,
  /** Stock page: "Who was right about this stock". */
  stockWhoWasRight: true,
  /** Stock page: price chart. */
  stockChart: true,
  /** Stock page: on the price chart, a mark where each of the newest checked calls was made
   *  (triangle = up/down, solid green = Right, solid ink = Close, open red = Wrong). Nimrod said yes 2026-12-17. */
  stockChartCalls: true,
  /** Expert page: one line of their % right (close counts half) after each checked call. Nimrod said yes 2026-12-17. */
  expertAccuracyLine: true,
  /** Expert, stock and list pages: folded "How these numbers are worked out" next to the numbers. */
  methodHelp: true,
  /** Expert page: All / Right / Wrong / Waiting tabs over the calls (/forecaster/[id]/calls/right ...). */
  callFilters: true,
  // A forecaster's calls on one stock, /forecaster/624/stock/MU. Needs the API's
  // ?ticker= (backend branch leaderboard-score-and-week): merge that first.
  stockCalls: true,
  // Entries as a register line: fixed fields (said, from, target, moved), the
  // person's own words when we have them, a bigger result word. Off = the
  // sentence entry of 2026-12-15.
  docketEntries: true,
  // Two forecasters side by side at /compare?a=&b= (the old site's address). Nimrod said yes 2026-12-15.
  compare: true,
  // "Your list": save people on this device, at /saved. Nimrod said yes 2026-12-15.
  savedList: true,
  /** /claude: how to add the Eidolum plug-in to Claude (copy address, 3 steps). Asked by Nimrod 2026-12-17. */
  claudeInstall: true,
  // Brought back 2026-12-17 (Nimrod: "תעשה" to the list of what the new site dropped).
  /** /consensus: every stock with what forecasters say about it (the old "Consensus" page, rebuilt). */
  stocksList: true,
  /** Company logo next to a ticker, and the YouTube / X mark next to a source. */
  logos: true,
  /** Stock page: the company's one-line description, and the industry as a link to that industry's forecasters. */
  stockAbout: true,
  /** Stock page: price chart over 1 month / 6 months / 1 year / everything we have (no JavaScript). */
  chartRanges: true,
  /** Expert page: each industry links to their calls in it (/forecaster/[id]/industry/[sector]). */
  industryCalls: true,
  /** Forecaster lists: the industry each person makes most of their calls in, on their row. */
  rowIndustry: true,
  /** Expert page: up / down / hold counts as their own small table, like the stock page. */
  expertDirections: true,
  // The sealed record on the new site (Nimrod picked "A + B" on 2026-12-19: "our advantage must be shown").
  /** /record (brought back from the old site) and /record/check/[id], and call rows link to them. */
  sealedRecord: true,
  /** Home: "Don't take our word. Check the record." with live counts and the seal. */
  homeSealedRecord: true,
  // Asked by Nimrod 2026-12-19.
  /** A YouTube call's "Watch at 4:38" plays the video inside the page at that second (as on the old site). */
  inlineVideo: true,
  /** Record bars instead of the old site's pies: right / close / wrong and up / down (Nimrod: "תוסיף"). */
  splitBars: true,
  // Asked 2026-12-20 (strategy round "trusted source for AI agents"). Ships OFF until Nimrod has seen it on the preview.
  /** /agents: what an Eidolum answer carries for AI agents (as of, data through, a seal on each call, error rate) and how to connect. */
  agentsPage: false,
  /** Bottom tab bar on phones. */
  bottomTabs: true,
  /** Dark colors when the visitor's phone/computer is set to dark (design/tokens.css). On: Nimrod chose "follow the phone" (2026-12-14). */
  darkMode: true,
} as const;

export type SwitchName = keyof typeof SWITCHES;
export const isOn = (s: SwitchName) => SWITCHES[s];
