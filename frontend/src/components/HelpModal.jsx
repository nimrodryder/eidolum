import { useState, useRef } from 'react';
import {
  X, Crosshair, Check, Trophy, ChevronLeft, ChevronRight,
  BarChart3, Users, TrendingUp, Swords, Calendar, Flame,
  Award, Star, Share2, Eye, ThumbsUp, LayoutGrid,
} from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import useLockBodyScroll from '../hooks/useLockBodyScroll';
import { SIMPLE_MODE, HIDE_COMMUNITY } from '../config/uiSwitches';

// ── How It Works carousel cards ──────────────────────────────────────────────

// With user calls hidden, the carousel explains how the experts' calls are
// checked instead of inviting the reader to make calls.
const EXPERT_HOW_CARDS = [
  { icon: <Crosshair className="w-10 h-10 text-accent" />, title: 'An expert makes a call', desc: 'A Wall Street analyst, YouTuber or X account says a stock will go up or down.' },
  { icon: <Check className="w-10 h-10 text-positive" />, title: 'We check it', desc: 'When the time is up, we compare the call with the real price. Nobody can change it after.' },
  { icon: <Trophy className="w-10 h-10 text-warning" />, title: 'See who is right', desc: 'Experts are ranked by how much their calls beat the S&P 500.' },
];

const USER_HOW_CARDS = [
  { icon: <Crosshair className="w-10 h-10 text-accent" />, title: 'Make a Call', desc: 'Pick a stock, say up or down, and choose the price you expect and when to check.' },
  { icon: <Check className="w-10 h-10 text-positive" />, title: 'Get checked', desc: 'When the time is up, we compare your call with the real price. No faking it.' },
  { icon: <Trophy className="w-10 h-10 text-warning" />, title: 'Climb the list', desc: 'The more often you are right, the higher you rank.' },
];

const HOW_CARDS = HIDE_COMMUNITY ? EXPERT_HOW_CARDS : USER_HOW_CARDS;

// ── Feature sections ────────────────────────────────────────────────────────

const SECTIONS = [
  {
    title: 'Main features',
    items: [
      { icon: TrendingUp, label: 'Analysts', desc: 'See which Wall Street analysts are actually right, and how often.', link: '/analysts' },
      { icon: BarChart3, label: 'Experts', desc: 'The top 100 experts, ranked by how much their calls beat the S&P 500. Only experts with 30 or more checked calls.', link: '/leaderboard' },
      { icon: Users, label: 'What analysts say', desc: 'For any stock: how many say up and how many say down.', link: '/consensus' },
      ...(HIDE_COMMUNITY ? [] : [{ icon: Crosshair, label: 'Submit a Call', desc: 'Make your own call. It is saved with the date and can\'t be changed.', link: '/submit' }]),
    ],
  },
  {
    title: 'Competition',
    items: [
      { icon: Calendar, label: 'Daily Challenge', desc: 'One stock, one call, results at market close. Separate streak and leaderboard.', link: '/daily-challenge' },
      { icon: Swords, label: 'Duels', desc: 'Challenge another player on the same stock, opposite sides. Closer to reality wins.', link: '/duels' },
      { icon: Trophy, label: 'Seasons', desc: 'Quarterly competition with fresh leaderboards. Top 5 earn permanent season badges.', link: '/compete' },
      { icon: Flame, label: 'Streaks', desc: 'Track your consecutive correct predictions and daily visit streaks.', link: '/profile' },
    ],
  },
  {
    title: 'Progression',
    items: [
      { icon: Star, label: 'Levels & XP', desc: 'Earn XP from every action. Progress through 10 levels from Newcomer to Seer.', link: '/profile' },
      { icon: Award, label: 'Badges & Achievements', desc: '49 badges across 7 categories: Accuracy, Streaks, Volume, Timing, and more.', link: '/badges' },
      { icon: Share2, label: 'Sharing', desc: 'Share your wins on X with timestamped proof. Use the "Drop the Receipt" button.', link: null },
    ],
  },
  {
    title: 'Tools',
    items: [
      { icon: Eye, label: 'Following', desc: 'Follow your favorite stocks. See all calls on them in one place.', link: '/watchlist' },
      { icon: ThumbsUp, label: 'Reactions', desc: 'React to predictions: Agree, Disagree, Bold Call, or No Way.', link: null },
      { icon: LayoutGrid, label: 'Heat map', desc: 'Each industry at a glance: where most people say up or down.', link: '/heatmap' },
    ],
  },
];

// Game pages are hidden in simple mode, so their help sections are too.
const GAME_SECTIONS = new Set(['Competition', 'Progression']);

const SCORING_RULES = [
  'An "up" call is right if the price is higher than when you made it, once the time is up.',
  'A "down" call is right if the price is lower than when you made it, once the time is up.',
  'Calls are checked automatically. No person decides.',
  'You cannot edit or delete a call after 5 minutes.',
];

// ── Component ────────────────────────────────────────────────────────────────

export default function HelpModal({ onClose }) {
  useLockBodyScroll();
  const navigate = useNavigate();
  const [carouselIdx, setCarouselIdx] = useState(0);
  const touchStartX = useRef(0);

  function goTo(link) {
    if (link) {
      onClose();
      navigate(link);
    }
  }

  return (
    <div className="fixed inset-0 z-[85] bg-bg/90 backdrop-blur-sm flex items-start justify-center overflow-y-auto" onClick={onClose}>
      <div className="w-full max-w-2xl mx-4 my-8 bg-surface border border-border rounded-xl overflow-hidden" onClick={e => e.stopPropagation()}>
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border sticky top-0 bg-surface z-10">
          <h2 className="font-bold text-lg">How Eidolum Works</h2>
          <button onClick={onClose} className="text-muted hover:text-text-primary"><X className="w-5 h-5" /></button>
        </div>

        <div className="px-5 py-6 space-y-8">
          {/* ── Section 1: How It Works Carousel ───────────────────────── */}
          <div>
            <div className="relative">
              {carouselIdx > 0 && (
                <button onClick={() => setCarouselIdx(i => Math.max(i - 1, 0))}
                  className="absolute left-0 top-1/2 -translate-y-1/2 z-10 w-9 h-9 rounded-full bg-surface-2 border border-border flex items-center justify-center text-text-secondary hover:text-text-primary -ml-2 shadow-lg">
                  <ChevronLeft className="w-5 h-5" />
                </button>
              )}
              {carouselIdx < HOW_CARDS.length - 1 && (
                <button onClick={() => setCarouselIdx(i => Math.min(i + 1, HOW_CARDS.length - 1))}
                  className="absolute right-0 top-1/2 -translate-y-1/2 z-10 w-9 h-9 rounded-full bg-surface-2 border border-border flex items-center justify-center text-text-secondary hover:text-text-primary -mr-2 shadow-lg">
                  <ChevronRight className="w-5 h-5" />
                </button>
              )}

              <div className="overflow-hidden rounded-xl"
                onTouchStart={e => { touchStartX.current = e.touches[0].clientX; }}
                onTouchEnd={e => {
                  const diff = touchStartX.current - e.changedTouches[0].clientX;
                  if (diff > 50) setCarouselIdx(i => Math.min(i + 1, HOW_CARDS.length - 1));
                  else if (diff < -50) setCarouselIdx(i => Math.max(i - 1, 0));
                }}>
                <div className="flex" style={{ transform: `translateX(-${carouselIdx * 100}%)`, transition: 'transform 0.3s ease' }}>
                  {HOW_CARDS.map((card, i) => (
                    <div key={i} className="flex-shrink-0 w-full px-4">
                      <div className="card text-center py-8">
                        <div className="flex justify-center mb-4">{card.icon}</div>
                        <h3 className="font-semibold text-base mb-2">{card.title}</h3>
                        <p className="text-sm text-text-secondary leading-relaxed max-w-xs mx-auto">{card.desc}</p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="flex items-center justify-center gap-2 mt-4">
                {HOW_CARDS.map((_, i) => (
                  <button key={i} onClick={() => setCarouselIdx(i)}
                    className={`w-2.5 h-2.5 rounded-full transition-all ${i === carouselIdx ? 'bg-accent scale-110' : 'bg-surface-2 hover:bg-muted/30'}`} />
                ))}
              </div>
            </div>
          </div>

          {/* ── Sections 2-5: Feature cards ─────────────────────────────── */}
          {SECTIONS.filter(section => !(SIMPLE_MODE && GAME_SECTIONS.has(section.title))).map((section) => (
            <div key={section.title}>
              <h3 className="text-xs text-muted uppercase tracking-wider font-bold mb-3">{section.title}</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {section.items.map((item) => {
                  const Icon = item.icon;
                  const isClickable = !!item.link;
                  return (
                    <button
                      key={item.label}
                      onClick={() => goTo(item.link)}
                      disabled={!isClickable}
                      className={`text-left card py-3 px-4 flex items-start gap-3 transition-colors ${
                        isClickable ? 'hover:border-accent/30 cursor-pointer' : 'cursor-default'
                      }`}
                    >
                      <Icon className="w-5 h-5 text-accent flex-shrink-0 mt-0.5" />
                      <div className="min-w-0">
                        <div className="text-sm font-medium text-text-primary">{item.label}</div>
                        <div className="text-xs text-text-secondary leading-relaxed mt-0.5">{item.desc}</div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          ))}

          {/* ── Section 6: Scoring Rules ────────────────────────────────── */}
          <div>
            <h3 className="text-xs text-muted uppercase tracking-wider font-bold mb-3">Scoring Rules</h3>
            <div className="card space-y-2">
              {SCORING_RULES.map((rule, i) => (
                <div key={i} className="flex items-start gap-2 text-xs text-text-secondary">
                  <Check className="w-3 h-3 text-accent mt-0.5 flex-shrink-0" />
                  <span>{rule}</span>
                </div>
              ))}
            </div>
            <div className="text-center mt-4">
              <button onClick={() => { onClose(); navigate('/how-it-works'); }} className="text-accent text-xs font-medium hover:underline">
                Full scoring guide &rarr;
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
