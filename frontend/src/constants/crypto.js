// Crypto coins Eidolum scores (mirrors backend/crypto_prices.py CRYPTO_TICKERS).
// Used by <EtfTip> to show a plain explanation next to crypto tickers.
//
// `alsoStock`: the same symbol is (or was) a regular stock, and Wall St
// analyst calls on it are about that company (SOL = ReneSola, LTC = LTC
// Properties...). For those we only show the crypto tip when the call came
// from YouTube / X / community, and on the ticker page only when most calls
// are crypto calls (`cryptoMajority`).

export const CRYPTO = {
  BTC: { name: 'Bitcoin', text: 'The first and largest cryptocurrency. Often called "digital gold".' },
  ETH: { name: 'Ethereum', text: 'The second-largest cryptocurrency. Its network runs apps, tokens and smart contracts.', alsoStock: true, cryptoMajority: true },
  SOL: { name: 'Solana', text: 'A fast, low-fee blockchain for apps and tokens, and its coin.', alsoStock: true, cryptoMajority: true },
  XRP: { name: 'XRP', text: 'A coin built by Ripple for fast, cheap money transfers between banks and countries.' },
  DOGE: { name: 'Dogecoin', text: 'A coin that started as a joke (the Shiba Inu dog meme) and became one of the most traded cryptos.' },
  ADA: { name: 'Cardano', text: 'A blockchain for apps and tokens, and its coin.' },
  BNB: { name: 'BNB', text: 'The coin of Binance, the world\'s biggest crypto exchange.' },
  AVAX: { name: 'Avalanche', text: 'A fast blockchain for apps and tokens, and its coin.' },
  DOT: { name: 'Polkadot', text: 'A network that connects different blockchains, and its coin.' },
  MATIC: { name: 'Polygon', text: 'A network that makes Ethereum faster and cheaper to use, and its coin.' },
  LINK: { name: 'Chainlink', text: 'A network that feeds real-world data (like prices) into blockchains, and its coin.' },
  UNI: { name: 'Uniswap', text: 'The coin of Uniswap, a popular app for swapping crypto tokens without a middleman.' },
  ATOM: { name: 'Cosmos', text: 'A network that connects different blockchains, and its coin.', alsoStock: true },
  LTC: { name: 'Litecoin', text: 'One of the oldest cryptocurrencies, a faster and lighter version of Bitcoin.', alsoStock: true },
  NEAR: { name: 'NEAR Protocol', text: 'A blockchain for apps and AI projects, and its coin.' },
  APT: { name: 'Aptos', text: 'A newer fast blockchain for apps and tokens, and its coin.' },
  ARB: { name: 'Arbitrum', text: 'A network that makes Ethereum faster and cheaper to use, and its coin.' },
  OP: { name: 'Optimism', text: 'A network that makes Ethereum faster and cheaper to use, and its coin.' },
  FIL: { name: 'Filecoin', text: 'A network where people rent out spare storage space, and its coin.' },
  SHIB: { name: 'Shiba Inu', text: 'A meme coin inspired by Dogecoin.' },
  TRX: { name: 'Tron', text: 'A blockchain widely used for sending stablecoins (digital dollars), and its coin.', alsoStock: true },
  XLM: { name: 'Stellar', text: 'A network for fast, cheap money transfers, and its coin.' },
  ALGO: { name: 'Algorand', text: 'A blockchain for apps and payments, and its coin.' },
  HBAR: { name: 'Hedera', text: 'A network used by businesses for fast transactions, and its coin.' },
  BCH: { name: 'Bitcoin Cash', text: 'A 2017 offshoot of Bitcoin designed for cheaper everyday payments.', alsoStock: true },
  SAND: { name: 'The Sandbox', text: 'The coin of The Sandbox, a virtual game world where players buy and build on digital land.', alsoStock: true },
  PEPE: { name: 'Pepe', text: 'A meme coin based on the Pepe the Frog internet meme.' },
  WIF: { name: 'dogwifhat', text: 'A meme coin on Solana, based on a picture of a dog wearing a hat.' },
  TAO: { name: 'Bittensor', text: 'A network that rewards people for building and running AI models, and its coin.' },
  HYPE: { name: 'Hyperliquid', text: 'The coin of Hyperliquid, a crypto trading exchange that runs on its own blockchain.' },
  CORE: { name: 'Core', text: 'A blockchain linked to Bitcoin, and its coin.', alsoStock: true },
};

// Wall St / article sources mean the call is about a company, not a coin.
const STOCK_SOURCES = new Set(['article', 'wallst', 'institutional', 'benzinga', 'fmp']);

export function getCryptoInfo(ticker, source) {
  if (!ticker) return null;
  const c = CRYPTO[String(ticker).toUpperCase()];
  if (!c) return null;
  if (c.alsoStock) {
    if (source == null) return c.cryptoMajority ? c : null;
    if (STOCK_SOURCES.has(String(source).toLowerCase())) return null;
  }
  return c;
}
