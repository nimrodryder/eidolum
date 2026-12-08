import InfoTip from './InfoTip';
import { getEtfInfo } from '../constants/etfs';

/**
 * "i" next to a ticker that is an ETF / index fund, so visitors know the
 * call is on a basket of stocks, not on one company. Renders nothing for
 * ordinary stocks.
 */
export default function EtfTip({ ticker, size = 12, className = '' }) {
  const info = getEtfInfo(ticker);
  if (!info) return null;
  return (
    <span className={`inline-flex items-center align-middle ml-1.5 ${className}`}>
    <InfoTip
      title={`${String(ticker).toUpperCase()} is an ETF (index fund)`}
      text={`${info} An ETF is one ticker that holds many stocks at once.`}
      size={size}
    />
    </span>
  );
}
