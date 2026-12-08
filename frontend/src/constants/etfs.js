// Common ETFs / index funds that show up as prediction tickers.
// Used by <EtfTip ticker="SPY" /> to explain "this is a fund, not a company".
// Keep descriptions short and plain. Add new ones as they appear.

export const ETFS = {
  // Broad market
  SPY: 'Tracks the S&P 500, the 500 biggest US companies. Owning it is like owning a slice of the whole US stock market.',
  VOO: 'Tracks the S&P 500, the 500 biggest US companies. A low-cost Vanguard version of SPY.',
  IVV: 'Tracks the S&P 500, the 500 biggest US companies. The iShares version of SPY.',
  SPLG: 'Tracks the S&P 500, the 500 biggest US companies. A low-cost version of SPY.',
  VTI: 'Holds almost every US stock, big and small. A bet on the whole US market.',
  QQQ: 'Tracks the Nasdaq-100, the 100 biggest non-financial Nasdaq companies. Heavy in big tech like Apple, Microsoft and Nvidia.',
  QQQM: 'Tracks the Nasdaq-100 (heavy in big tech). A cheaper version of QQQ.',
  DIA: 'Tracks the Dow Jones, 30 large well-known US companies.',
  IWM: 'Tracks the Russell 2000, about 2,000 small US companies.',
  RSP: 'The S&P 500 with every company weighted equally, so giants like Apple count the same as the smallest member.',
  VT: 'Holds stocks from almost every country in the world.',
  VXUS: 'Holds stocks from outside the US.',
  EFA: 'Holds large companies in developed countries outside the US and Canada (Europe, Japan, Australia).',
  EEM: 'Holds companies in emerging markets like China, India, Taiwan and Brazil.',
  VWO: 'Holds companies in emerging markets like China, India, Taiwan and Brazil.',
  FXI: 'Holds large Chinese companies.',
  KWEB: 'Holds Chinese internet companies like Alibaba and Tencent.',
  EWJ: 'Holds Japanese companies.',
  EWZ: 'Holds Brazilian companies.',
  INDA: 'Holds Indian companies.',
  // Sectors
  XLK: 'Holds the technology companies in the S&P 500.',
  XLF: 'Holds the banks and financial companies in the S&P 500.',
  XLE: 'Holds the oil and gas companies in the S&P 500.',
  XLV: 'Holds the healthcare companies in the S&P 500.',
  XLI: 'Holds the industrial companies in the S&P 500 (machinery, airlines, defense).',
  XLY: 'Holds the S&P 500 companies that sell non-essential goods (Amazon, Tesla, Home Depot).',
  XLP: 'Holds the S&P 500 companies that sell everyday essentials (food, drinks, household goods).',
  XLU: 'Holds the utility companies in the S&P 500 (electricity, gas, water).',
  XLB: 'Holds the materials companies in the S&P 500 (chemicals, mining).',
  XLRE: 'Holds the real estate companies in the S&P 500.',
  XLC: 'Holds the communication companies in the S&P 500 (Google, Meta, Netflix).',
  SMH: 'Holds the biggest chip makers (Nvidia, TSMC, Broadcom).',
  SOXX: 'Holds the biggest chip makers (Nvidia, Broadcom, AMD).',
  XBI: 'Holds US biotech companies.',
  IBB: 'Holds US biotech companies.',
  KRE: 'Holds US regional banks.',
  XHB: 'Holds US homebuilders and home-related companies.',
  ITB: 'Holds US homebuilders.',
  XRT: 'Holds US retail companies.',
  JETS: 'Holds airline companies.',
  ARKK: 'Cathie Wood\'s actively managed fund of "disruptive innovation" stocks like Tesla and Roku.',
  TAN: 'Holds solar energy companies.',
  ICLN: 'Holds clean energy companies.',
  URA: 'Holds uranium miners and nuclear energy companies.',
  // Commodities and bonds
  GLD: 'Holds physical gold. It moves with the price of gold.',
  IAU: 'Holds physical gold. It moves with the price of gold.',
  SLV: 'Holds physical silver. It moves with the price of silver.',
  GDX: 'Holds gold mining companies.',
  USO: 'Tracks the price of oil.',
  UNG: 'Tracks the price of natural gas.',
  TLT: 'Holds long-term US government bonds. It usually goes up when interest rates fall.',
  IEF: 'Holds 7 to 10 year US government bonds.',
  SHY: 'Holds short-term US government bonds.',
  HYG: 'Holds high-yield ("junk") corporate bonds.',
  LQD: 'Holds investment-grade corporate bonds.',
  BND: 'Holds a mix of US bonds.',
  // Leveraged / volatility
  TQQQ: 'Aims for 3 times the daily move of the Nasdaq-100. Very risky, meant for short-term trading.',
  SQQQ: 'Aims for 3 times the opposite of the Nasdaq-100\'s daily move. It goes up when tech falls. Very risky.',
  SPXL: 'Aims for 3 times the daily move of the S&P 500. Very risky.',
  SOXL: 'Aims for 3 times the daily move of chip stocks. Very risky.',
  UVXY: 'Tracks expected market fear (the VIX), with leverage. It jumps when markets panic and usually loses value over time.',
  VXX: 'Tracks expected market fear (the VIX). It jumps when markets panic and usually loses value over time.',
  // Crypto funds
  IBIT: 'Holds Bitcoin. It moves with the price of Bitcoin.',
  FBTC: 'Holds Bitcoin. It moves with the price of Bitcoin.',
  GBTC: 'Holds Bitcoin. It moves with the price of Bitcoin.',
  ETHA: 'Holds Ether. It moves with the price of Ethereum.',
};

export function getEtfInfo(ticker) {
  if (!ticker) return null;
  return ETFS[String(ticker).toUpperCase()] || null;
}
