// Plain-language explanations for the terms users most often ask about.
// Shown by <InfoTip term="..." />. Keep each one short (1-2 sentences),
// no jargon, no em-dashes. If the scoring rules change, update these too.

export const GLOSSARY = {
  accuracy: {
    title: 'Accuracy',
    text: 'How often this forecaster\'s calls came true. A HIT counts fully, a NEAR counts as half, a MISS counts as zero. Only calls whose time window has ended are counted.',
  },
  hit_rate: {
    title: 'Hit Rate',
    text: 'Calls that were right, out of all calls that were scored. For example 12/20 means 12 right out of 20.',
  },
  avg_return: {
    title: 'Avg Return',
    text: 'The average gain or loss you would have made by following each call, from the day it was made to the day it was scored. A bearish call earns when the stock falls.',
  },
  alpha: {
    title: 'Alpha vs S&P 500',
    text: 'Did following this forecaster beat simply buying an S&P 500 index fund (like SPY) over the same dates? Positive means they beat the index fund, negative means the index fund would have done better.',
  },
  scored_predictions: {
    title: 'Scored Predictions',
    text: 'Calls whose time window has already ended and were checked against the real stock price. Calls still in play are not included yet.',
  },
  outcome: {
    title: 'HIT / NEAR / MISS',
    text: 'HIT: the stock reached the target. NEAR: it moved the right way but fell short. MISS: it went the wrong way or barely moved. Longer calls get more room for error.',
  },
  return: {
    title: 'Return',
    text: 'How much the stock moved in the direction of the call, from the day it was made until it was scored. Positive means the call made money.',
  },
  entry: {
    title: 'Entry',
    text: 'The stock price on the day the call was made. Everything is measured from this price.',
  },
  eval_date: {
    title: 'Eval Date',
    text: 'The day the call\'s time window ends and it gets scored against the real price.',
  },
  direction: {
    title: 'Direction',
    text: 'The mix of bullish (expects the price to go up) and bearish (expects it to go down) calls this forecaster makes.',
  },
  streak: {
    title: 'Streak',
    text: 'How many scored calls in a row were right (or wrong) most recently.',
  },
  index_fund: {
    title: 'Index fund',
    text: 'A cheap fund that simply buys all 500 big US companies in the S&P 500 (for example SPY). It is the "do nothing" option we compare every forecaster against.',
  },
  horizon: {
    title: 'Horizon',
    text: 'How far ahead the call looks. Short is up to 90 days, Mid is 91 days to a year, Long is a year or more.',
  },
};

export function getGlossary(term) {
  return GLOSSARY[term] || null;
}
