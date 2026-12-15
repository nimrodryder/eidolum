import HeroSearch from '../HeroSearch';

// Home (simple mode): the main action. Someone just saw a call, by a person
// or about a stock, and wants the record. One box finds both: a stock opens
// its page (who was right about it before, what they say now), a name opens
// that person's record.
// 2026-12-15 review: it was stocks only and sat below the "top calls" block,
// off the first phone screen; now it comes right under the headline.
export default function StockAnswerSearch() {
  return (
    <section className="max-w-xl mx-auto px-4 sm:px-0 pt-2 pb-8 text-center" data-testid="stock-answer-search">
      <h2 className="text-text-primary text-lg sm:text-xl font-semibold mb-1">Check the record</h2>
      <p className="text-text-secondary text-sm mb-3">Type a stock, or the name of an analyst, YouTuber or X account.</p>
      <HeroSearch placeholder="A stock or a name, like NVDA" />
    </section>
  );
}
