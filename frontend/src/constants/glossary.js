import { SIMPLE_MODE } from '../config/uiSwitches';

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
  // The one verdict on a whole record (components/RecordTag.jsx).
  proven_record: {
    title: 'Proven record',
    text: 'Over their whole history: 30+ checked calls across a year or more, right at least half the time, and most of the stocks they said would rise beat the S&P 500 in the next 3 months, not just a few. A stock said again in the same month counts once. Weak record: enough calls, but under half right or behind the S&P 500. Not proven yet: too few calls, or under a year of them.',
  },
};

export const SIMPLE_GLOSSARY = {
  accuracy: {
    title: 'Right',
    text: 'How often this expert\'s calls came true. A right call counts fully, a close call counts as half, a wrong call counts as zero. Only calls we already checked are counted.',
  },
  hit_rate: {
    title: 'How often right',
    text: 'Calls that were right, out of all calls we checked. For example 12/20 means 12 right out of 20.',
  },
  avg_return: {
    title: 'Average gain per call',
    text: 'Take every checked call, see how much you would have made or lost by following it (from the day it was made to the day we checked it), then average them. A "down" call makes money when the stock falls. One huge winner can pull this number up a lot.',
  },
  stocks_rose: {
    title: 'Their stocks, 3 months later',
    text: 'For each up call in the last 2 years: how much the stock rose in the 3 months after the call, averaged. Next to it, how much the S&P 500 (the 500 biggest US companies) rose in the same 3 months, so you can see who did better than simply holding the market.',
  },
  alpha: {
    title: 'Beat S&P 500 by',
    text: 'For each up call in the last 2 years: how much the stock rose in the 3 months after the call, minus how much the S&P 500 (the 500 biggest US companies) rose in the same 3 months. Then we average them. Plus means following the expert did better than the S&P 500. Same number as on the experts list.',
  },
  scored_predictions: {
    title: 'Checked calls',
    text: 'Calls whose time is up, so we compared them with the real stock price. Calls still waiting are not counted yet.',
  },
  outcome: {
    title: 'Right / Close / Wrong',
    text: 'Right: the stock got to the expected price. Close: it moved the right way but not far enough. Wrong: it went the other way or barely moved. Longer calls get more room for error.',
  },
  return: {
    title: 'Gain',
    text: 'How much the stock moved the way the expert said, from the day of the call until we checked it. Plus means following the call made money.',
  },
  entry: {
    title: 'Price then',
    text: 'The stock price on the day the call was made. Everything is measured from this price.',
  },
  eval_date: {
    title: 'Check date',
    text: 'The day the call\'s time is up and we compare it with the real price.',
  },
  direction: {
    title: 'Up / Down',
    text: 'How many of this expert\'s calls said the price will go up, and how many said it will go down.',
  },
  streak: {
    title: 'In a row',
    text: 'How many of the latest checked calls were right (or wrong) one after another.',
  },
  index_fund: {
    title: 'S&P 500',
    text: 'The 500 biggest US companies. You can buy all of them at once in one cheap fund. It is the "do nothing" option we compare every expert against.',
  },
  horizon: {
    title: 'Time frame',
    text: 'How far ahead the call looks. Short is up to 3 months, Medium is 3 months to a year, Long is a year or more.',
  },
};

export function getGlossary(term) {
  return (SIMPLE_MODE && SIMPLE_GLOSSARY[term]) || GLOSSARY[term] || null;
}
