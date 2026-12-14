import HeroSearch from '../HeroSearch';

// Home (simple mode, 2026-12-14): the question people arrive with is "what
// about MY stock?". Type a stock and land on its page, whose top box shows
// who was right about it before and what they say now.
export default function StockAnswerSearch() {
  return (
    <section className="max-w-xl mx-auto px-4 sm:px-0 pb-8 text-center" data-testid="stock-answer-search">
      <h2 className="text-text-primary text-lg sm:text-xl font-semibold mb-1">Who was right about your stock?</h2>
      <p className="text-text-secondary text-sm mb-3">Type a stock to see who called it best before, and what they say now.</p>
      <HeroSearch stocksOnly />
    </section>
  );
}
