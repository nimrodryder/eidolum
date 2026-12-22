// Review-window switch (YouTube API audit III.E.4h, 2026-06-10): hides the
// /platforms pages, every link to them, and the profile "#N on <platform>"
// rank badge while the written reply is under review. Flip to true to
// restore everything in one line.
export const SHOW_PLATFORM_PAGES = false;

// Weekly investor email (2026-12): the /investor scorecard page always exists,
// but the footer link to it stays hidden until the first portfolio has been
// published. Flip to true when the scorecard is ready to be found.
export const SHOW_INVESTOR_LINK = false;

// Simple mode (2026-12, "dumb proof like an iPhone"): the site shows three
// places (Home, Experts, Search) plus Following for signed-in users. Game
// pages (badges, duels, seasons, challenges, friends) and user-submitted
// calls (Submit, My Calls, Community) are hidden: their links go away and
// their URLs send people home. Nothing is deleted; flip to false to bring
// everything back.
export const SIMPLE_MODE = true;

// Simple mode, stage 5 (2026-12): community features come back inside the
// simple design (submit a call, my calls, community ranking, friends,
// compare experts, people in search). Game pages (badges, duels, seasons,
// daily challenge, tournaments, told-you-so) stay hidden. Flip to false to
// hide community again.
//
// 2026-12-14 (Nimrod, trust fixes before bringing visitors): hidden again.
// With no outside users yet, "Submit a call", the Community ranking and the
// Community source filter show empty or near-empty lists to a first-time
// visitor. Comparing two experts stays on (SHOW_COMPARE below).
export const SHOW_COMMUNITY = false;

// True when community features should be hidden.
export const HIDE_COMMUNITY = SIMPLE_MODE && !SHOW_COMMUNITY;

// "Compare two experts" is about the tracked experts, not users, so it has
// its own switch and stays visible when community is hidden.
export const SHOW_COMPARE = true;
export const HIDE_COMPARE = SIMPLE_MODE && !SHOW_COMPARE;

// Restore (2026-12, Nimrod): the pages rebuilt from scratch in simple mode
// (HomeSimple, ExpertsSimple, ExpertSimple, StockSimple, ConsensusSimple,
// ActivitySimple, DiscoverSimple, SmartMoneySimple) dropped links, logos and
// source tags. Every route now shows the ORIGINAL page again; the simple look
// is applied to those originals page by page. The rebuilt pages stay in the
// code: flip to true to show them again.
export const REBUILT_PAGES = false;

// True when a route should show its rebuilt simple page.
export const USE_REBUILT_PAGES = SIMPLE_MODE && REBUILT_PAGES;

// First-visit tour (2026-12-22): the 4-step "Welcome to Eidolum" pop-up
// covered the home page on a first visit and still said "We track analyst
// predictions" while the page itself covers YouTube and X too. Off, so a
// first-time visitor lands straight on the page. Flip to true to bring the
// tour back (the component is kept).
export const SHOW_FIRST_VISIT_TOUR = false;
