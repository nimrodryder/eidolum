/** Fewest checked calls on one stock before a % is shown (Nimrod's 30/30/10 rule, 2026-12-11). */
export const MIN_STOCK = 10;

/**
 * "Their calls on one stock": a plain GET form, works without JavaScript.
 * Optional quick links for stocks the reader is likely to ask about.
 */
export function StockPick({ id, name, tickers = [] }: { id: number; name: string; tickers?: string[] }) {
  return (
    <div className="max-w-text">
      <form action={`/forecaster/${id}/stock`} method="get" className="flex flex-wrap items-end gap-2">
        <label className="flex min-w-40 flex-1 flex-col text-small font-semibold text-ink">
          Stock symbol, like NVDA
          <input
            name="t"
            required
            maxLength={12}
            autoCapitalize="characters"
            autoComplete="off"
            spellCheck={false}
            className="mt-1 h-tap w-full rounded-control border-2 border-ink bg-page px-3 text-body font-normal uppercase text-ink placeholder:normal-case placeholder:text-muted"
          />
        </label>
        <button type="submit" className="h-tap shrink-0 rounded-control bg-ink px-4 text-body font-semibold text-page hover:opacity-90">
          Show their calls
        </button>
      </form>
      {tickers.length > 0 && (
        <p className="mt-2 flex flex-wrap items-center gap-x-4 text-body">
          <span className="w-full text-small text-muted">Stocks {name} called lately:</span>
          {tickers.map((t) => (
            <a key={t} href={`/forecaster/${id}/stock/${t}`} className="inline-flex min-h-tap min-w-tap items-center justify-center font-extrabold text-ink underline underline-offset-4 hover:decoration-2">
              <span translate="no">{t}</span>
            </a>
          ))}
        </p>
      )}
    </div>
  );
}
