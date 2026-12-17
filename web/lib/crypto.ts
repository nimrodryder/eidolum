// Coins the backend prices as crypto (backend/crypto_prices.py CRYPTO_TICKERS).
// The site is about stock calls, so places that pick ONE call to show off
// (the home page's opening call) skip these. Lists of the record keep them.
const CRYPTO = new Set([
  "BTC", "ETH", "SOL", "DOGE", "ADA", "XRP", "BNB", "AVAX", "DOT", "MATIC", "LINK", "UNI", "ATOM", "LTC", "NEAR", "APT",
  "ARB", "OP", "FIL", "SHIB", "TRX", "XLM", "ALGO", "HBAR", "BCH", "SAND", "PEPE", "WIF", "TAO", "HYPE", "CORE",
  // Funds that only hold a coin: a call on them is a coin call.
  "IBIT", "FBTC", "GBTC", "BITB", "ARKB", "BTCO", "HODL", "BITO", "BTC-USD", "ETHA", "ETHE", "FETH",
]);

export const isCrypto = (ticker?: string | null) => {
  const t = (ticker ?? "").toUpperCase().replace(/-USDT?$/, "");
  return CRYPTO.has(t);
};
