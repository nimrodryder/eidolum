// Prototype data layer.
//
// Every function here is what a page asks for. In this prototype they return a
// snapshot of Eidolum's real numbers taken on 2026-12-14. In the real build each
// one becomes a cached fetch to the existing API (api.eidolum.com), for example
// getExperts() -> GET /api/leaderboard. Pages do not change when that happens.


export type Source = "Wall St" | "YouTube" | "X";
export type Direction = "up" | "down" | "neutral";
export type Result = "right" | "wrong" | "close" | "open";

export type Expert = {
  rank: number;
  id: number;
  name: string;
  source: Source;
  right: number;
  close: number;
  wrong: number;
  checked: number;
  beatSp: number; // average 13-week return above the S&P 500 on up calls, last 2 years, in points
  upCalls: number;
  fewCalls: boolean;
};

const E = (
  rank: number, id: number, name: string, source: Source, right: number, close: number, wrong: number,
  beatSp: number, upCalls: number,
): Expert => ({
  rank, id, name, source, right, close, wrong, checked: right + close + wrong, beatSp, upCalls,
  fewCalls: upCalls < 30 || right + close + wrong < 30,
});

const EXPERTS: Expert[] = [
  E(1, 1142, "Mark Miller", "Wall St", 46, 7, 41, 53.01, 17),
  E(2, 5838, "Asiya Merchant", "Wall St", 51, 3, 20, 29.04, 68),
  E(3, 5268, "C J Muse", "Wall St", 20, 13, 20, 35.24, 28),
  E(4, 624, "Ruben Roy", "Wall St", 50, 9, 21, 28.31, 46),
  E(5, 1831, "Timothy Arcuri", "Wall St", 82, 27, 37, 24.37, 72),
  E(6, 605, "Vijay Rakesh", "Wall St", 114, 29, 123, 22.74, 92),
  E(7, 2414, "Wamsi Mohan", "Wall St", 47, 18, 51, 28.35, 31),
  E(8, 1422, "Joseph Moore", "Wall St", 101, 7, 82, 24.3, 43),
  E(9, 3298, "Tom O'Malley", "Wall St", 69, 3, 29, 21.46, 66),
  E(10, 1326, "Ryan Koontz", "Wall St", 53, 6, 58, 23.14, 47),
  E(11, 5644, "Kelsey Goodwin", "Wall St", 2, 1, 4, 34.54, 17),
  E(12, 876, "Brian Chin", "Wall St", 34, 1, 26, 25.26, 33),
  E(13, 4375, "Mike Genovese", "Wall St", 42, 12, 24, 21.93, 40),
  E(14, 12569, "TheStockUp_", "X", 20, 9, 7, 20.53, 48),
  E(15, 2322, "Craig Ellis", "Wall St", 120, 19, 119, 21.26, 40),
  E(16, 2307, "Krish Sankar", "Wall St", 33, 8, 29, 24.34, 25),
  E(17, 1361, "Matt Bryson", "Wall St", 40, 15, 19, 21.67, 33),
  E(18, 1485, "Erik Woodring", "Wall St", 28, 1, 35, 23.62, 26),
  E(19, 2303, "Kyle Mikson", "Wall St", 30, 5, 22, 21.41, 32),
  E(20, 1984, "Mike Crawford", "Wall St", 21, 6, 15, 38.77, 10),
];

export type Stats = { experts: number; calls: number; checked: number; open: number };

export async function getStats(): Promise<Stats> {
  return { experts: 5719, calls: 577849, checked: 473538, open: 20602 };
}

export async function getExperts(): Promise<Expert[]> {
  return EXPERTS;
}

// Home page rule (agreed 2026-12-14): the default board, minus anyone who was
// right on half or fewer of their checked calls, minus thin records.
export async function getHomeExperts(): Promise<Expert[]> {
  return EXPERTS.filter((e) => e.right / e.checked > 0.5 && !e.fewCalls).slice(0, 5);
}

export type Pick = {
  ticker: string;
  company: string;
  agree: number;
  total: number;
  experts: { id: number; name: string }[];
};

export async function getTopPicks(): Promise<Pick[]> {
  return [
    { ticker: "MU", company: "Micron Technology", agree: 3, total: 3, experts: [{ id: 876, name: "Brian Chin" }, { id: 1361, name: "Matt Bryson" }, { id: 664, name: "Kevin Cassidy" }] },
    { ticker: "JBL", company: "Jabil", agree: 2, total: 2, experts: [{ id: 624, name: "Ruben Roy" }, { id: 821, name: "Samik Chatterjee" }] },
    { ticker: "AAPL", company: "Apple", agree: 2, total: 2, experts: [{ id: 2414, name: "Wamsi Mohan" }, { id: 8119, name: "Rosenblatt" }] },
    { ticker: "AVGO", company: "Broadcom", agree: 2, total: 2, experts: [{ id: 12574, name: "SchwartzFinance" }, { id: 1812, name: "Cantor Fitzgerald" }] },
    { ticker: "HUM", company: "Humana", agree: 2, total: 2, experts: [{ id: 4, name: "Bank of America" }, { id: 1812, name: "Cantor Fitzgerald" }] },
  ];
}

export type Call = {
  id: number;
  ticker: string;
  company: string;
  direction: Direction;
  callDate: string;
  checkDate: string;
  result: Result;
};

export type ExpertProfile = Expert & {
  firstCall: string;
  lastCall: string;
  feedPaused: boolean;
  allCalls: number;
  openCalls: number;
  alwaysUp: { calls: number; theirs: number; baseline: number };
  industries: { name: string; pctRight: number; checked: number }[];
  checkedCalls: Call[];
  open: Call[];
};

const c = (id: number, ticker: string, company: string, direction: Direction, callDate: string, checkDate: string, result: Result): Call =>
  ({ id, ticker, company, direction, callDate, checkDate, result });

const PROFILES: Record<string, ExpertProfile> = {
  "624": {
    ...EXPERTS[3],
    firstCall: "2017-02-22",
    lastCall: "2026-06-22",
    feedPaused: true,
    allCalls: 108,
    openCalls: 25,
    alwaysUp: { calls: 48, theirs: 64.6, baseline: 64.6 },
    industries: [
      { name: "Technology", pctRight: 66.9, checked: 77 },
      { name: "Communication Services", pctRight: 100, checked: 3 },
    ],
    checkedCalls: [
      c(151080, "CIEN", "Ciena", "up", "2025-12-09", "2026-12-09", "right"),
      c(147986, "LASR", "nLIGHT", "up", "2025-11-07", "2026-11-07", "right"),
      c(147693, "COHR", "Coherent", "up", "2025-11-06", "2026-11-06", "right"),
      c(147323, "AMD", "Advanced Micro Devices", "up", "2025-11-05", "2026-11-05", "right"),
      c(146059, "CLS", "Celestica", "up", "2025-10-29", "2026-10-29", "wrong"),
      c(140687, "CIEN", "Ciena", "neutral", "2025-09-05", "2026-09-05", "right"),
      c(140003, "NVDA", "NVIDIA", "up", "2025-08-25", "2026-08-25", "right"),
      c(139272, "COHR", "Coherent", "up", "2025-08-14", "2026-08-14", "right"),
      c(139046, "LITE", "Lumentum", "up", "2025-08-13", "2026-08-13", "right"),
      c(138518, "LASR", "nLIGHT", "neutral", "2025-08-08", "2026-08-08", "right"),
    ],
    open: [
      c(780076, "PLXS", "Plexus", "up", "2026-06-22", "2027-06-22", "open"),
      c(635261, "JBL", "Jabil", "up", "2026-06-18", "2027-06-18", "open"),
      c(622433, "IPGP", "IPG Photonics", "up", "2026-05-06", "2027-05-06", "open"),
      c(622095, "AMD", "Advanced Micro Devices", "up", "2026-05-06", "2027-05-06", "open"),
      c(621906, "LSCC", "Lattice Semiconductor", "up", "2026-05-05", "2027-05-05", "open"),
      c(621905, "LITE", "Lumentum", "up", "2026-05-05", "2027-05-05", "open"),
    ],
  },
};

export async function getExpert(id: string): Promise<ExpertProfile | null> {
  return PROFILES[id] ?? null;
}

export type StockExpert = {
  id: number;
  name: string;
  source: Source;
  pctRight: number;
  checked: number;
  right: number;
  last: { direction: Direction; date: string; result: Result; checkDate: string };
};

export type StockCall = { id: number; expertId: number; expert: string; source: Source; direction: Direction; date: string; result: Result };

export type Stock = {
  ticker: string;
  company: string;
  industry: string;
  total: number;
  open: number;
  upPct: number;
  downPct: number;
  holdPct: number;
  bestRecord: StockExpert[];
  topNow: { up: number; down: number; calls: { id: number; name: string; direction: Direction; date: string }[] };
  checkedCalls: StockCall[];
};

const STOCKS: Record<string, Stock> = {
  MU: {
    ticker: "MU",
    company: "Micron Technology",
    industry: "Technology",
    total: 1044,
    open: 250,
    upPct: 66.7,
    downPct: 23.5,
    holdPct: 9.9,
    bestRecord: [
      { id: 1, name: "Goldman Sachs", source: "Wall St", pctRight: 73.7, checked: 19, right: 13, last: { direction: "up", date: "2020-09-14", result: "right", checkDate: "2020-12-13" } },
      { id: 1465, name: "Christopher Danely", source: "Wall St", pctRight: 68, checked: 25, right: 16, last: { direction: "up", date: "2026-01-15", result: "open", checkDate: "2027-01-15" } },
      { id: 854, name: "B of A Securities", source: "Wall St", pctRight: 66.7, checked: 27, right: 17, last: { direction: "up", date: "2025-12-18", result: "right", checkDate: "2026-03-18" } },
      { id: 3, name: "Morgan Stanley", source: "Wall St", pctRight: 65, checked: 20, right: 12, last: { direction: "up", date: "2025-10-06", result: "right", checkDate: "2026-01-04" } },
      { id: 1831, name: "Timothy Arcuri", source: "Wall St", pctRight: 65, checked: 20, right: 12, last: { direction: "up", date: "2026-04-08", result: "open", checkDate: "2027-04-08" } },
    ],
    topNow: {
      up: 3,
      down: 0,
      calls: [
        { id: 876, name: "Brian Chin", direction: "up", date: "2026-06-18" },
        { id: 1361, name: "Matt Bryson", direction: "up", date: "2026-06-18" },
        { id: 664, name: "Kevin Cassidy", direction: "up", date: "2026-06-18" },
      ],
    },
    checkedCalls: [
      { id: 781215, expertId: 11431, expert: "TraderTV Live", source: "YouTube", direction: "down", date: "2026-12-09", result: "wrong" },
      { id: 780405, expertId: 50, expert: "Yahoo Finance", source: "YouTube", direction: "down", date: "2026-06-22", result: "right" },
      { id: 780368, expertId: 11429, expert: "tastylive", source: "YouTube", direction: "down", date: "2026-06-22", result: "right" },
      { id: 780348, expertId: 10705, expert: "MarketBeat", source: "YouTube", direction: "up", date: "2026-06-22", result: "wrong" },
      { id: 635195, expertId: 12573, expert: "MarcJacksonLA", source: "X", direction: "up", date: "2026-06-15", result: "wrong" },
      { id: 634356, expertId: 9817, expert: "Hardik Shah", source: "X", direction: "up", date: "2026-06-15", result: "wrong" },
    ],
  },
};

export async function getStock(ticker: string): Promise<Stock | null> {
  return STOCKS[ticker.toUpperCase()] ?? null;
}

export const PROTOTYPE_EXPERT_IDS = Object.keys(PROFILES);
export const  = Object.keys(STOCKS);
