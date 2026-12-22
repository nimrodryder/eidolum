import { Link } from 'react-router-dom';
import { Check, Crosshair, BarChart3, Trophy, Users, Clock, TrendingUp, Shield, Database, Lock, FileText, Calendar, AlertTriangle, Tag } from 'lucide-react';
import Footer from '../components/Footer';
import useSEO from '../hooks/useSEO';
import { HIDE_COMMUNITY } from '../config/uiSwitches';
import { OUTCOME_SHORT, OUTCOME_TEXT, OUTCOME_WORD } from '../constants/plainWords';

export default function HowItWorks() {
  useSEO({
    title: 'How Eidolum Scores Predictions | Eidolum',
    description: 'Learn where our data comes from, how we score analyst predictions, and why every prediction is locked.',
  });

  return (
    <div>
      <div className="max-w-3xl mx-auto px-4 sm:px-6 py-10 sm:py-16">

        {/* ── 1. What is Eidolum? ──────────────────────────────────── */}
        <section className="mb-12">
          <h1 className="font-bold text-2xl sm:text-3xl mb-4">What is Eidolum?</h1>
          <p className="text-text-secondary text-base leading-relaxed">
            Eidolum checks stock calls from Wall Street analysts, YouTube channels and X accounts against what the stock really did. When someone says a stock will hit $200, we check if it actually did. Every call is saved with its date, and every result is checked against the real price.
          </p>
        </section>

        {/* ── 2. Where Our Data Comes From ─────────────────────────── */}
        <section className="mb-12">
          <h2 className="font-bold text-xl sm:text-2xl mb-4" style={{ color: '#D4A843' }}>Where Our Data Comes From</h2>
          <div className="space-y-4">
            <div className="card py-4">
              <div className="flex items-start gap-3">
                <Database className="w-5 h-5 text-accent shrink-0 mt-0.5" />
                <div>
                  <h3 className="font-semibold text-sm mb-1">Wall Street calls</h3>
                  <p className="text-sm text-text-secondary leading-relaxed">
                    Analyst rating changes and price targets come from market-data feeds. Daily closing prices come from market-data APIs and are stored, so every check can be run again.
                  </p>
                </div>
              </div>
            </div>
            <div className="card py-4">
              <div className="flex items-start gap-3">
                <Users className="w-5 h-5 text-accent shrink-0 mt-0.5" />
                <div>
                  <h3 className="font-semibold text-sm mb-1">Calls from YouTube and X</h3>
                  <p className="text-sm text-text-secondary leading-relaxed">
                    An AI reader goes through YouTube videos and X posts and pulls out clear stock calls, each with a link back to the video or post. Real people making real calls, checked by the same rules as Wall Street.
                  </p>
                </div>
              </div>
            </div>
            <div className="card py-4">
              <div className="flex items-start gap-3">
                <Lock className="w-5 h-5 text-accent shrink-0 mt-0.5" />
                <div>
                  <h3 className="font-semibold text-sm mb-1">Dates that can't be changed</h3>
                  <p className="text-sm text-text-secondary leading-relaxed">
                    Every call keeps the date it was made: the day the video or post was published, or the report date for analysts. Then it is locked, so nobody can quietly edit it, change its date, or delete it. <Link to="/record" className="text-accent hover:underline">See how</Link>.
                  </p>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* ── 3. How Scoring Works ─────────────────────────────────── */}
        <section className="mb-12">
          <h2 className="font-bold text-xl sm:text-2xl mb-4" style={{ color: '#D4A843' }}>How we check calls</h2>
          <p className="text-text-secondary text-sm mb-4">
            When a call's time is up, we look up the real stock price. Every call gets one of three results:
          </p>

          <div className="grid gap-4 sm:grid-cols-3 mb-8">
            <div className="card py-5 text-center">
              <div className="w-12 h-12 rounded-full mx-auto mb-3 flex items-center justify-center text-sm font-bold" style={{ backgroundColor: '#34d399', color: '#000' }}>{OUTCOME_SHORT.hit}</div>
              <h3 className="font-semibold mb-1">{OUTCOME_TEXT.hit}</h3>
              <p className="text-xs text-text-secondary">The stock got to the expected price (or very close). Counts as 1 point.</p>
            </div>
            <div className="card py-5 text-center">
              <div className="w-12 h-12 rounded-full mx-auto mb-3 flex items-center justify-center text-sm font-bold" style={{ backgroundColor: '#fbbf24', color: '#000' }}>{OUTCOME_SHORT.near}</div>
              <h3 className="font-semibold mb-1">{OUTCOME_TEXT.near}</h3>
              <p className="text-xs text-text-secondary">The stock moved the right way but not far enough. Counts as half a point.</p>
            </div>
            <div className="card py-5 text-center">
              <div className="w-12 h-12 rounded-full mx-auto mb-3 flex items-center justify-center text-sm font-bold" style={{ backgroundColor: '#f87171', color: '#fff' }}>{OUTCOME_SHORT.miss}</div>
              <h3 className="font-semibold mb-1">{OUTCOME_TEXT.miss}</h3>
              <p className="text-xs text-text-secondary">The stock went the other way or barely moved. Counts as 0 points.</p>
            </div>
          </div>

          <div className="card mb-4">
            <div className="text-[10px] text-accent font-mono font-bold tracking-widest mb-2">HOW WE COUNT "RIGHT"</div>
            <p className="text-sm text-text-secondary leading-relaxed font-mono">
              Right % = (right calls + half of the close calls) / all checked calls
            </p>
          </div>

          <div className="card">
            <div className="text-[10px] text-accent font-mono font-bold tracking-widest mb-2">EXAMPLE</div>
            <p className="text-sm text-text-primary leading-relaxed">
              Goldman Sachs said <span className="font-mono text-accent font-semibold">AAPL</span> would hit $195.
              It reached $198. Result: <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[11px] font-mono font-bold" style={{ backgroundColor: '#34d399', color: '#000' }}>{OUTCOME_WORD.hit}</span>
            </p>
          </div>
        </section>

        {/* ── 4. Tolerance by Timeframe ────────────────────────────── */}
        <section className="mb-12">
          <h2 className="font-bold text-xl sm:text-2xl mb-4" style={{ color: '#D4A843' }}>How much room each call gets</h2>
          <p className="text-text-secondary text-sm mb-4">Longer calls get more room for error. A 1-year call doesn't need to be as exact as a 1-day call.</p>
          <div className="card overflow-hidden p-0">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-muted text-xs uppercase tracking-wider border-b border-border">
                  <th className="px-4 py-3">Call length</th>
                  <th className="px-4 py-3 text-right">"Right" if within</th>
                  <th className="px-4 py-3 text-right">"Close" if moved at least</th>
                </tr>
              </thead>
              <tbody className="font-mono text-text-secondary">
                {[
                  ['1 day', '2%', '0.5%'], ['1 week', '3%', '1%'], ['2 weeks', '4%', '1.5%'],
                  ['1 month', '5%', '2%'], ['3 months', '5%', '2%'], ['6 months', '7%', '3%'],
                  ['1 year', '10%', '4%'],
                ].map(([tf, tol, min]) => (
                  <tr key={tf} className="border-b border-border/50 last:border-0">
                    <td className="px-4 py-2.5 text-text-primary">{tf}</td>
                    <td className="px-4 py-2.5 text-right text-positive">{tol}</td>
                    <td className="px-4 py-2.5 text-right text-warning">{min}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        {/* ── 4b. How experts are ranked ───────────────────────────── */}
        <section className="mb-12">
          <h2 className="font-bold text-xl sm:text-2xl mb-4" style={{ color: '#D4A843' }}>How experts are ranked</h2>
          <p className="text-text-secondary text-sm leading-relaxed mb-3">
            The Experts list is ordered by a second, plainer yardstick: for every call that a stock would rise, how much that stock really went up in the 3 months after the call, next to the S&amp;P 500 over the same days.
          </p>
          <p className="text-text-secondary text-sm leading-relaxed">
            Longer records come first when two leads are close, so one lucky call can't top the list. The full list needs at least 10 such calls; the top list on the home page needs 30.
          </p>
        </section>

        {/* ── 5. Why You Can Trust This ────────────────────────────── */}
        <section className="mb-12">
          <h2 className="font-bold text-xl sm:text-2xl mb-4" style={{ color: '#D4A843' }}>Why You Can Trust This</h2>
          <div className="space-y-3">
            {[
              { icon: Lock, text: 'Every call is locked once saved. If we ever fix one, the fix is listed in public.', to: '/record' },
              { icon: Shield, text: 'Scoring is 100% automated. No human judgment, no appeals, no exceptions.' },
              { icon: Trophy, text: 'A YouTuber and a Goldman Sachs analyst stand on the same list. Both are judged by the same rules.' },
            ].map(({ icon: Icon, text, to }) => (
              <div key={text} className="flex items-center gap-3 card py-3">
                <Icon className="w-4 h-4 text-accent shrink-0" />
                <span className="text-sm text-text-secondary">
                  {text}
                  {to && <> <Link to={to} className="text-accent hover:underline">See the locked record</Link></>}
                </span>
              </div>
            ))}
          </div>
        </section>

        {/* ── Seven Pillars of a Real Prediction ───────────────────── */}
        <section className="mb-12">
          <h2 className="font-bold text-xl sm:text-2xl mb-4" style={{ color: '#D4A843' }}>
            7 rules for a real call
          </h2>
          <p className="text-text-secondary text-sm mb-4">
            Every call on Eidolum must pass seven rules. Vague talk, general talk about
            the economy, and questions are thrown out before they reach the site. Only
            clear calls count toward "right".
          </p>
          <div className="space-y-3">
            {[
              {
                num: '1',
                icon: Tag,
                title: 'A specific stock or fund',
                body: 'A real stock (AAPL, NVDA), a coin (BTC, ETH), or a fund that holds a group of stocks (like SPY or QQQ). General talk like "tech stocks" without a name is thrown out.',
              },
              {
                num: '2',
                icon: Crosshair,
                title: 'Clearly up or down',
                body: 'For analysts, a clear rating (Buy, Sell, Hold) or an expected price. For social media, clear words like "going to $X" or "about to crash". A mood without a clear up or down is thrown out.',
              },
              {
                num: '3',
                icon: BarChart3,
                title: 'One thing we can price',
                body: 'One stock, coin or fund that has a real market price. Lists of stocks and "the market" as a whole do not count.',
              },
              {
                num: '4',
                icon: Shield,
                title: 'A source you can check',
                body: 'For news articles, we save a copy of the page in a public web archive. For tweets and videos, we keep the link to the original post. Official government filings need no copy.',
              },
              {
                num: '5',
                icon: Clock,
                title: 'A clear end date',
                body: 'Every call has a set time: 1 day, 1 week, 2 weeks, 1 month, 3 months, 6 months, or 1 year. When the time is up, the call is checked automatically.',
              },
              {
                num: '6',
                icon: Calendar,
                title: 'The real date',
                body: 'We take the date from the most reliable place: the post itself for tweets and videos, the publish date for articles, the report date for analysts. Nobody can type in a date by hand.',
              },
              {
                num: '7',
                icon: Lock,
                title: 'Saved forever',
                body: 'Once saved, a call is locked: it cannot be quietly edited, re-dated or deleted. If we fix a mistake (like the same analyst listed twice), the fix is listed on our locked record page. The expert owns the call forever, right or wrong.',
              },
            ].map(({ num, icon: Icon, title, body }) => (
              <div key={num} className="card py-4">
                <div className="flex items-start gap-3">
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="font-mono text-accent text-xs font-bold">{num}</span>
                    <Icon className="w-4 h-4 text-accent" />
                  </div>
                  <div>
                    <h3 className="font-semibold text-sm mb-1">{title}</h3>
                    <p className="text-xs text-text-secondary leading-relaxed">{body}</p>
                  </div>
                </div>
              </div>
            ))}
          </div>
          <div className="mt-4 flex items-start gap-2 text-xs text-text-tertiary">
            <AlertTriangle className="w-3.5 h-3.5 text-accent shrink-0 mt-0.5" />
            <span>
              Only clear calls count toward "right". Vague mentions are not counted.
            </span>
          </div>
        </section>

        {/* ── 6. What is a Prediction? ─────────────────────────────── */}
        <section className="mb-12">
          <h2 className="font-bold text-xl sm:text-2xl mb-4">What counts as a call?</h2>
          <div className="space-y-2">
            {[
              { icon: TrendingUp, text: 'A specific stock or coin (AAPL, TSLA, BTC, etc.)' },
              { icon: Crosshair, text: 'Up, down, or hold' },
              { icon: Clock, text: 'When: by what date it should happen' },
              { icon: BarChart3, text: 'Optional: the price they expect ($250, $50, etc.)' },
            ].map(({ icon: Icon, text, to }) => (
              <div key={text} className="flex items-center gap-3 card py-3">
                <Icon className="w-4 h-4 text-accent shrink-0" />
                <span className="text-sm text-text-secondary">
                  {text}
                  {to && <> <Link to={to} className="text-accent hover:underline">See the locked record</Link></>}
                </span>
              </div>
            ))}
          </div>
        </section>

        {/* ── 7. Experts and you ───────────────────────────────── */}
        <section className="mb-12">
          <h2 className="font-bold text-xl sm:text-2xl mb-4">{HIDE_COMMUNITY ? 'Who we check' : 'Experts and you'}</h2>
          <div className={`grid gap-4 ${HIDE_COMMUNITY ? '' : 'sm:grid-cols-2'}`}>
            <div className="card py-5">
              <h3 className="font-semibold mb-2 flex items-center gap-2"><Trophy className="w-4 h-4 text-accent" /> Experts</h3>
              <p className="text-sm text-text-secondary leading-relaxed">Wall Street analysts (Goldman Sachs, UBS, Morgan Stanley), YouTubers and people on X. We collect and check their calls automatically.</p>
            </div>
            {!HIDE_COMMUNITY && (
            <div className="card py-5">
              <h3 className="font-semibold mb-2 flex items-center gap-2"><Users className="w-4 h-4 text-accent" /> You</h3>
              <p className="text-sm text-text-secondary leading-relaxed">That's you. Sign up, make your own calls, and see if you do better than Wall Street on the same list.</p>
            </div>
            )}
          </div>
        </section>

        {/* ── 8. Get Started ───────────────────────────────────────── */}
        <section className="mb-8">
          <h2 className="font-bold text-xl sm:text-2xl mb-4">How to Get Started</h2>
          <div className="space-y-3">
            {(HIDE_COMMUNITY ? [
              { step: '01', title: 'Browse', desc: 'See which experts are right most often, and what they say about any stock.' },
              { step: '02', title: 'Check a call', desc: 'Open any call to see where it was made and how it turned out.' },
              { step: '03', title: 'Sign Up', desc: 'Create a free account to follow experts. Google sign-in available.' },
            ] : [
              { step: '01', title: 'Browse', desc: 'See which experts are right most often, and what they say about any stock.' },
              { step: '02', title: 'Sign Up', desc: 'Create a free account in 30 seconds. Google sign-in available.' },
              { step: '03', title: 'Make a call', desc: 'Pick a stock, say up or down, and choose when to check. We do the rest.' },
            ]).map(({ step, title, desc }) => (
              <div key={step} className="card py-4 flex items-start gap-4">
                <span className="text-accent font-mono text-xs font-bold mt-0.5">{step}</span>
                <div>
                  <h3 className="font-semibold text-sm">{title}</h3>
                  <p className="text-xs text-text-secondary mt-0.5">{desc}</p>
                </div>
              </div>
            ))}
          </div>
          <div className="flex gap-3 mt-6 justify-center">
            <Link to="/register" className="btn-primary px-8">Sign Up Free</Link>
            <Link to="/leaderboard" className="btn-secondary px-8">See the experts</Link>
          </div>
        </section>
      </div>
      <Footer />
    </div>
  );
}
