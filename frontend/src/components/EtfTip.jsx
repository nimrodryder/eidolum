import InfoTip from './InfoTip';
import { getEtfInfo } from '../constants/etfs';
import { getCryptoInfo } from '../constants/crypto';

/**
 * "i" next to a ticker that is an ETF / index fund or a crypto coin, so
 * visitors know what the call is on. Renders nothing for ordinary stocks.
 * Pass `source` (the prediction's source_type) when known: some crypto
 * symbols are also stock tickers, and Wall St calls on them are stocks.
 */
export default function EtfTip({ ticker, source, size = 12, className = '' }) {
  const t = String(ticker || '').toUpperCase();
  const etf = getEtfInfo(t);
  const coin = etf ? null : getCryptoInfo(t, source);
  if (!etf && !coin) return null;
  const title = etf ? `${t} is an ETF (index fund)` : `${t} is a cryptocurrency (${coin.name})`;
  const text = etf
    ? `${etf} An ETF is one ticker that holds many stocks at once.`
    : `${coin.text} Its price trades 24/7 and can swing much more than a typical stock.`;
  return (
    <span className={`inline-flex items-center align-middle ml-1.5 ${className}`}>
      <InfoTip title={title} text={text} size={size} />
    </span>
  );
}
