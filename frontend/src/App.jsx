import { lazy, Suspense, useState } from 'react';
import { Routes, Route, Navigate, useParams, useSearchParams } from 'react-router-dom';

// ── Eager shell + entry routes ──────────────────────────────────────────────
// Things that ship in the initial JS download. Kept eager because:
//  - Navbar / BottomNav / SaveToast / ComparisonTray render on every route.
//  - Splash + Onboarding are pre-paint chrome.
//  - Landing / LandingPublic / Dashboard cover ~all first-visit destinations.
//  - Leaderboard is the most-trafficked route by far.
//  - Login / Register / NotFound are tiny, frequently first-visited for new
//    users / catch-all fallback.
import Navbar from './components/Navbar';
import BottomNav from './components/BottomNav';
import SaveToast from './components/SaveToast';
import ComparisonTray from './components/ComparisonTray';
import OnboardingOverlay from './components/OnboardingOverlay';
import VaultDoorSplash from './components/VaultDoorSplash';
import { ErrorBoundary } from './components/ErrorBoundary';
import { ScrollToTop } from './components/ScrollToTop';
import { SHOW_PLATFORM_PAGES, SIMPLE_MODE, HIDE_COMMUNITY, HIDE_COMPARE, USE_REBUILT_PAGES, SHOW_FIRST_VISIT_TOUR } from './config/uiSwitches';
import LoadingSpinner from './components/LoadingSpinner';
import Landing from './pages/Landing';
import LandingPublic from './pages/LandingPublic';
import Dashboard from './pages/Dashboard';
import Leaderboard from './pages/Leaderboard';
import ExpertsSimple from './pages/ExpertsSimple';
import ExpertSimple from './pages/ExpertSimple';
import HomeSimple from './pages/HomeSimple';
import StockSimple from './pages/StockSimple';
import VideoCheckSimple from './pages/VideoCheckSimple';
import Login from './pages/Login';
import Register from './pages/Register';
import NotFound from './pages/NotFound';

// ── Lazy routes ─────────────────────────────────────────────────────────────
// Each route's code lives in its own chunk and downloads only when the user
// navigates there. The Recharts library (used by ~10 of these) is split into
// its own vendor chunk via vite.config.js manualChunks — pages that import
// charts pull from that shared chunk instead of duplicating chart code.
const ForecasterProfile      = lazy(() => import('./pages/ForecasterProfile'));
const Platforms              = lazy(() => import('./pages/Platforms'));
const PlatformDetail         = lazy(() => import('./pages/PlatformDetail'));
const SavedPredictions       = lazy(() => import('./pages/SavedPredictions'));
const WatchlistPage          = lazy(() => import('./pages/WatchlistPage'));
const PredictionOfTheDayPage = lazy(() => import('./pages/PredictionOfTheDayPage'));
const ReportCards            = lazy(() => import('./pages/ReportCards'));
const InvestorScorecard      = lazy(() => import('./pages/InvestorScorecard'));
const FollowEmailPage        = lazy(() => import('./pages/FollowEmailPage'));
const ContrarianSignals      = lazy(() => import('./pages/ContrarianSignals'));
const PowerRankings          = lazy(() => import('./pages/PowerRankings'));
const InversePortfolio       = lazy(() => import('./pages/InversePortfolio'));
const RecentPredictions      = lazy(() => import('./pages/RecentPredictions'));
const ForecastersList        = lazy(() => import('./pages/ForecastersList'));
const AdminPanel             = lazy(() => import('./pages/AdminPanel'));
const AdminDashboard         = lazy(() => import('./pages/AdminDashboard'));
const AdminXAccounts         = lazy(() => import('./pages/AdminXAccounts'));
const AdminYouTubeChannels   = lazy(() => import('./pages/AdminYouTubeChannels'));
const AdminSectorAliases     = lazy(() => import('./pages/AdminSectorAliases'));
const AdminMacroConcepts     = lazy(() => import('./pages/AdminMacroConcepts'));
const AdminCompanyPages      = lazy(() => import('./pages/AdminCompanyPages'));
const AdminAddressCheck      = lazy(() => import('./pages/AdminAddressCheck'));
const AdminPrivateTool       = lazy(() => import('./pages/AdminPrivateTool'));
const ForgotPassword         = lazy(() => import('./pages/ForgotPassword'));
const ResetPassword          = lazy(() => import('./pages/ResetPassword'));
const Terms                  = lazy(() => import('./pages/Terms'));
const Privacy                = lazy(() => import('./pages/Privacy'));
const GoogleCallback         = lazy(() => import('./pages/GoogleCallback'));
const Profile                = lazy(() => import('./pages/Profile'));
const SubmitCall             = lazy(() => import('./pages/SubmitCall'));
const MyCalls                = lazy(() => import('./pages/MyCalls'));
const CommunityLeaderboard   = lazy(() => import('./pages/CommunityLeaderboard'));
const Badges                 = lazy(() => import('./pages/Badges'));
const Consensus              = lazy(() => import('./pages/Consensus'));
const ConsensusSimple        = lazy(() => import('./pages/ConsensusSimple'));
const ActivitySimple         = lazy(() => import('./pages/ActivitySimple'));
const SmartMoneySimple       = lazy(() => import('./pages/SmartMoneySimple'));
const DiscoverSimple         = lazy(() => import('./pages/DiscoverSimple'));
const Duels                  = lazy(() => import('./pages/Duels'));
const Seasons                = lazy(() => import('./pages/Seasons'));
const Friends                = lazy(() => import('./pages/Friends'));
const Notifications          = lazy(() => import('./pages/Notifications'));
const TickerDetail           = lazy(() => import('./pages/TickerDetail'));
const Activity               = lazy(() => import('./pages/Activity'));
const PredictionView         = lazy(() => import('./pages/PredictionView'));
const DailyChallengePage     = lazy(() => import('./pages/DailyChallenge'));
const ToldYouSo              = lazy(() => import('./pages/ToldYouSo'));
const SettingsPage           = lazy(() => import('./pages/Settings'));
const ControversialPage      = lazy(() => import('./pages/Controversial'));
const AnalystsPage           = lazy(() => import('./pages/Analysts'));
const AnalystProfilePage     = lazy(() => import('./pages/AnalystProfile'));
const HeatmapPage            = lazy(() => import('./pages/Heatmap'));
const EarningsPage           = lazy(() => import('./pages/Earnings'));
const ComparePage            = lazy(() => import('./pages/Compare'));
const CompareForecasters     = lazy(() => import('./pages/CompareForecasters'));
const Discover               = lazy(() => import('./pages/Discover'));
const AllSectors             = lazy(() => import('./pages/AllSectors'));
const AllThemes              = lazy(() => import('./pages/AllThemes'));
const SmartMoney             = lazy(() => import('./pages/SmartMoney'));
const Tournaments            = lazy(() => import('./pages/Tournaments'));
const HowItWorks             = lazy(() => import('./pages/HowItWorks'));
const RecordPage             = lazy(() => import('./pages/RecordPage'));
const CheckCallPage          = lazy(() => import('./pages/CheckCallPage'));
const About                  = lazy(() => import('./pages/About'));
const FirmProfile            = lazy(() => import('./pages/FirmProfile'));

import { useAuth } from './context/AuthContext';
import { useFeatures } from './context/FeatureContext';
import usePresenceHeartbeat from './hooks/usePresenceHeartbeat';
import { CompareProvider } from './context/CompareContext';
import { SubscriptionsProvider } from './context/SubscriptionsContext';

// Ship #13 Bug B: /ticker/:symbol is a legacy alias. Redirect to the
// canonical /asset/:ticker URL so TickerDetail only ever receives one
// param name and there is a single source of truth for price/SEO.
function LegacyTickerRedirect() {
  const { symbol } = useParams();
  return <Navigate to={`/asset/${symbol}`} replace />;
}

function ComingSoon({ feature }) {
  return (
    <div className="max-w-lg mx-auto px-4 py-20 text-center">
      <div className="text-4xl mb-4">🚧</div>
      <h1 className="text-xl font-bold mb-2">{feature} — Coming Soon</h1>
      <p className="text-text-secondary text-sm">This feature is being built. Check back soon.</p>
    </div>
  );
}

// Suspense fallback rendered while a lazy route chunk is downloading.
// Centered subtle spinner — matches LoadingSpinner used elsewhere on
// data-fetch waits. Visible for ~100-300ms on first navigation to a
// previously-uncached route, then vanishes when the chunk lands.
// Simple mode hides game pages and user-submitted calls: their URLs go home.
function hideInSimpleMode(element) {
  return SIMPLE_MODE ? <Navigate to="/" replace /> : element;
}

function hideCommunity(element) {
  return HIDE_COMMUNITY ? <Navigate to="/" replace /> : element;
}

function hideCompare(element) {
  return HIDE_COMPARE ? <Navigate to="/" replace /> : element;
}

// Simple mode shows the short expert page; ?details=1 opens the full one.
function ExpertRoute() {
  const [params] = useSearchParams();
  return USE_REBUILT_PAGES && params.get('details') !== '1' ? <ExpertSimple /> : <ForecasterProfile />;
}

// Simple mode: the stock page is one verdict sentence; ?details=1 opens the full page.
// Simple mode shows the restyled page; ?details=1 opens the original one.
function SimpleOr({ simple, full }) {
  const [params] = useSearchParams();
  return USE_REBUILT_PAGES && params.get('details') !== '1' ? simple : full;
}

function StockRoute() {
  const [params] = useSearchParams();
  return USE_REBUILT_PAGES && params.get('details') !== '1' ? <StockSimple /> : <TickerDetail />;
}

function RouteFallback() {
  return (
    <div className="flex items-center justify-center min-h-[60vh]">
      <LoadingSpinner size="lg" />
    </div>
  );
}

export default function App() {
  const { isAuthenticated } = useAuth();
  const features = useFeatures();
  usePresenceHeartbeat();
  const [showOnboarding, setShowOnboarding] = useState(() => {
    return SHOW_FIRST_VISIT_TOUR && !localStorage.getItem('eidolum_token') && !localStorage.getItem('eidolum_onboarding_complete');
  });
  const [splashDone, setSplashDone] = useState(() =>
    !!sessionStorage.getItem('eidolum_splash_seen') ||
    !!localStorage.getItem('eidolum_visited')
  );

  return (
    <CompareProvider>
    <SubscriptionsProvider>
    <div className="min-h-screen bg-bg pb-bottom-nav sm:pb-0">
      {!splashDone && <VaultDoorSplash onComplete={() => setSplashDone(true)} />}
      <Navbar />
      {showOnboarding && !isAuthenticated && (
        <OnboardingOverlay onComplete={() => setShowOnboarding(false)} />
      )}
      <ScrollToTop />
      <ErrorBoundary>
      <Suspense fallback={<RouteFallback />}>
      <Routes>
        <Route path="/" element={USE_REBUILT_PAGES ? <HomeSimple /> : (isAuthenticated ? <Dashboard /> : <LandingPublic />)} />
        <Route path="/home" element={<Landing />} />
        <Route path="/leaderboard" element={USE_REBUILT_PAGES ? <ExpertsSimple /> : <Leaderboard />} />
        <Route path="/leaderboard/report-cards" element={<ReportCards />} />
        {SHOW_PLATFORM_PAGES ? (
          <>
            <Route path="/platforms" element={<Platforms />} />
            <Route path="/platforms/:platformId" element={<PlatformDetail />} />
          </>
        ) : (
          <Route path="/platforms/*" element={<Navigate to="/leaderboard" replace />} />
        )}
        <Route path="/forecaster/:id" element={<ExpertRoute />} />
        <Route path="/analyst/:slug" element={<ExpertRoute />} />
        <Route path="/asset/:ticker" element={<StockRoute />} />
        <Route path="/check" element={<VideoCheckSimple />} />
        <Route path="/saved" element={<SavedPredictions />} />
        <Route path="/watchlist" element={<WatchlistPage />} />
        <Route path="/prediction-of-the-day" element={<PredictionOfTheDayPage />} />
        <Route path="/contrarian" element={<ContrarianSignals />} />
        <Route path="/power-rankings" element={<PowerRankings />} />
        <Route path="/inverse-portfolio" element={<InversePortfolio />} />
        <Route path="/predictions" element={<RecentPredictions />} />
        <Route path="/forecasters" element={<ForecastersList />} />
        <Route path="/admin" element={<AdminPanel />} />
        <Route path="/admin/dashboard" element={<AdminDashboard />} />
        <Route path="/admin/x-accounts" element={<AdminXAccounts />} />
        <Route path="/admin/youtube-channels" element={<AdminYouTubeChannels />} />
        <Route path="/admin/sector-aliases" element={<AdminSectorAliases />} />
        <Route path="/admin/macro-concepts" element={<AdminMacroConcepts />} />
        <Route path="/admin/companies" element={<AdminCompanyPages />} />
        <Route path="/admin/address-check" element={<AdminAddressCheck />} />
        <Route path="/admin/companies/:ticker" element={<AdminCompanyPages />} />
        <Route path="/admin/tools/:slug" element={<AdminPrivateTool />} />
        {/* Phase 2 */}
        <Route path="/login" element={<Login />} />
        <Route path="/register" element={<Register />} />
        <Route path="/join" element={<Register />} />
        <Route path="/forgot-password" element={<ForgotPassword />} />
        <Route path="/reset-password" element={<ResetPassword />} />
        <Route path="/terms" element={<Terms />} />
        <Route path="/privacy" element={<Privacy />} />
        <Route path="/methodology" element={<Navigate to="/how-it-works" replace />} />
        <Route path="/auth/google/callback" element={<GoogleCallback />} />
        <Route path="/auth/callback" element={<GoogleCallback />} />
        <Route path="/profile" element={<Profile />} />
        <Route path="/profile/:userId" element={<Profile />} />
        <Route path="/submit" element={hideCommunity(<SubmitCall />)} />
        <Route path="/my-calls" element={hideCommunity(<MyCalls />)} />
        <Route path="/community" element={hideCommunity(<CommunityLeaderboard />)} />
        <Route path="/badges" element={hideInSimpleMode(<Badges />)} />
        <Route path="/consensus" element={<SimpleOr simple={<ConsensusSimple />} full={<Consensus />} />} />
        <Route path="/expiring" element={<Navigate to="/activity" replace />} />
        <Route path="/duels" element={hideInSimpleMode(features.duels ? <Duels /> : <ComingSoon feature="Duels" />)} />
        <Route path="/compete" element={hideInSimpleMode(features.compete ? <Seasons /> : <ComingSoon feature="Compete" />)} />
        <Route path="/seasons" element={hideInSimpleMode(features.compete ? <Seasons /> : <ComingSoon feature="Compete" />)} />
        <Route path="/friends" element={hideCommunity(<Friends />)} />
        <Route path="/notifications" element={<Notifications />} />
        <Route path="/ticker/:symbol" element={<LegacyTickerRedirect />} />
        <Route path="/activity" element={<SimpleOr simple={<ActivitySimple />} full={<Activity />} />} />
        <Route path="/prediction/:predictionId" element={<PredictionView />} />
        <Route path="/daily-challenge" element={hideInSimpleMode(<DailyChallengePage />)} />
        <Route path="/prediction/:predictionId/told-you-so" element={hideInSimpleMode(<ToldYouSo />)} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/controversial" element={<ControversialPage />} />
        <Route path="/compare/:id1/:id2" element={hideCompare(features.compare_analysts ? <ComparePage /> : <ComingSoon feature="Compare Analysts" />)} />
        <Route path="/compare" element={hideCompare(features.compare_analysts ? <CompareForecasters /> : <ComingSoon feature="Compare Analysts" />)} />
        <Route path="/analysts" element={<AnalystsPage />} />
        <Route path="/analyst/:name" element={<AnalystProfilePage />} />
        <Route path="/heatmap" element={<HeatmapPage />} />
        <Route path="/discover" element={<SimpleOr simple={<DiscoverSimple />} full={<Discover />} />} />
        <Route path="/sectors" element={<AllSectors />} />
        <Route path="/themes" element={<AllThemes />} />
        <Route path="/smart-money" element={<SimpleOr simple={<SmartMoneySimple />} full={<SmartMoney />} />} />
        <Route path="/how-it-works" element={<HowItWorks />} />
        <Route path="/record" element={<RecordPage />} />
        <Route path="/record/check/:id" element={<CheckCallPage />} />
        <Route path="/about" element={<About />} />
        <Route path="/investor" element={<InvestorScorecard />} />
        <Route path="/follow" element={<FollowEmailPage />} />
        <Route path="/firm/:slug" element={<FirmProfile />} />
        <Route path="/earnings" element={<EarningsPage />} />
        <Route path="/compete/tournaments" element={hideInSimpleMode(<Tournaments />)} />
        {/* Ship #13B Bug 11: catch-all 404. Must stay at the bottom so
            every explicit route above wins first. Route-specific not-
            found states still fire (e.g. /forecaster/99999999 renders
            ForecasterProfile's own "not found"), and only truly
            unmatched paths fall through to this component. */}
        <Route path="*" element={<NotFound />} />
      </Routes>
      </Suspense>
      </ErrorBoundary>
      <SaveToast />
      <ComparisonTray />
      <BottomNav />
    </div>
    </SubscriptionsProvider>
    </CompareProvider>
  );
}
