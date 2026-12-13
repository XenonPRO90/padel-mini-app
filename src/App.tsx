import { useEffect, useState, type ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { TabBar } from './components/TabBar';
import { TournamentSwitcher } from './components/TournamentSwitcher';
import { FCE, FCE_ART } from './lib/fceBrand';
import { HomeScreen } from './screens/HomeScreen';
import { PlayersScreen } from './screens/PlayersScreen';
import { HistoryScreen } from './screens/HistoryScreen';
import { LiveRoundScreen } from './screens/LiveRoundScreen';
import { PlayerEditScreen } from './screens/PlayerEditScreen';
import { PlayerProfileScreen } from './screens/PlayerProfileScreen';
import { AdminRequestsScreen } from './screens/AdminRequestsScreen';
import { AdminsScreen } from './screens/AdminsScreen';
import { ClubScreen } from './screens/ClubScreen';
import { WelcomeScreen } from './screens/WelcomeScreen';
import { PlayerHome } from './screens/PlayerHome';
import { WizardScreen } from './screens/WizardScreen';
import { CasualCreateScreen } from './screens/CasualCreateScreen';
import { TournamentDetailScreen } from './screens/TournamentDetailScreen';
import { RoundDetailScreen } from './screens/RoundDetailScreen';
import { CelebrationScreen } from './screens/CelebrationScreen';
import { SchedulePosterScreen } from './screens/SchedulePosterScreen';
import { FceCupScreen } from './screens/FceCupScreen';
import { FceAdminScreen } from './screens/FceAdminScreen';
import { useMe } from './api/me';
import { T } from './lib/tokens';
import type { Player } from './lib/types';

const qc = new QueryClient({
  defaultOptions: { queries: { staleTime: 5_000, retry: 1 } },
});

type Tab = 'tournament' | 'players' | 'club' | 'history';

type Screen =
  | { name: 'home' }
  | { name: 'liveRound' }
  | { name: 'wizard' }
  | { name: 'playerEdit'; player: Player | null }
  | { name: 'playerProfile'; player: Player }
  | { name: 'myProfile' }
  | { name: 'adminRequests' }
  | { name: 'fceCup' }
  | { name: 'fceAdmin' }
  | { name: 'admins' }
  | { name: 'tournamentDetail'; tid: number }
  | { name: 'roundDetail'; tid: number; roundNum: number; mode?: string }
  | { name: 'celebration'; tid: number }
  | { name: 'casualCreate' }
  | { name: 'schedulePoster' };

declare global {
  interface Window {
    Telegram?: {
      WebApp?: {
        ready: () => void;
        expand: () => void;
        initData: string;
        themeParams?: Record<string, string>;
        setHeaderColor?: (c: string) => void;
        setBackgroundColor?: (c: string) => void;
        HapticFeedback?: { impactOccurred?: (style: string) => void };
        showConfirm?: (message: string, cb: (ok: boolean) => void) => void;
        openTelegramLink?: (url: string) => void;
        // External (non-Telegram) URLs — opens the real browser instead of
        // trapping the user inside the in-app WebView.
        openLink?: (url: string, opts?: { try_instant_view?: boolean }) => void;
        BackButton?: {
          show: () => void;
          hide: () => void;
          onClick: (cb: () => void) => void;
          offClick: (cb: () => void) => void;
        };
      };
    };
  }
}

export default function App() {
  const [tab, setTab] = useState<Tab>('tournament');
  const [stack, setStack] = useState<Screen[]>([{ name: 'home' }]);

  const top = stack[stack.length - 1];
  const push = (s: Screen) => setStack((prev) => [...prev, s]);
  const pop = () => setStack((prev) => (prev.length > 1 ? prev.slice(0, -1) : prev));

  useEffect(() => {
    const tg = window.Telegram?.WebApp;
    if (tg) {
      try {
        tg.ready();
        tg.expand();
        tg.setHeaderColor?.(T.bg);
        tg.setBackgroundColor?.(T.bg);
      } catch { /* not in Telegram */ }
    }
  }, []);

  // Telegram keeps the Mini App webview alive between opens, so React Query's
  // window-focus refetch doesn't always fire → stale stats (e.g. form/win-rate
  // not updating after a tournament). Force a refetch whenever the app returns
  // to the foreground.
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === 'visible') qc.invalidateQueries();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  }, []);

  // Telegram BackButton wiring: show on inner screens, fire pop on tap
  useEffect(() => {
    const back = window.Telegram?.WebApp?.BackButton;
    if (!back) return;
    const goBack = () => pop();
    if (top.name !== 'home') {
      back.show();
      back.onClick(goBack);
    } else {
      back.hide();
    }
    return () => back.offClick(goBack);
  }, [top.name]);

  // Home tabs are kept mounted once visited and hidden with CSS instead of
  // being unmounted. Opening a player used to tear the whole home screen down,
  // so coming back rebuilt it from scratch: the club list jumped to the top and
  // its filters reset, and you had to scroll all the way down again (Roman,
  // 2026-11-23). The browser restores scrollTop of a hidden subtree on its own,
  // so nothing has to be remembered by hand.
  // Which of the evening's tournaments the admin is looking at. null means
  // "let the server choose", which is right until two are running at once.
  const [activeTid, setActiveTid] = useState<number | null>(null);
  const [visited, setVisited] = useState<Set<Tab>>(() => new Set<Tab>(['tournament']));
  useEffect(() => {
    setVisited((prev) => (prev.has(tab) ? prev : new Set(prev).add(tab)));
  }, [tab]);

  // A tab is only built the first time it is opened, so launching the app still
  // costs one screen's worth of requests rather than four. The tab being opened
  // right now counts as built on this very render — waiting for the effect
  // above would show one blank frame on the way in.
  const live = visited.has(tab) ? visited : new Set(visited).add(tab);
  const homePane = (name: Tab, node: ReactNode) =>
    live.has(name) ? (
      <div key={name} style={{
        flex: 1, minHeight: 0, flexDirection: 'column',
        display: top.name === 'home' && tab === name ? 'flex' : 'none',
      }}>{node}</div>
    ) : null;

  const showTabBar = top.name === 'home';

  return (
    <QueryClientProvider client={qc}>
      <div style={{
        height: '100vh', display: 'flex', flexDirection: 'column',
        background: T.bg, color: T.textPrimary,
      }}>
        <div style={{ flex: 1, overflow: 'hidden', display: 'flex', flexDirection: 'column' }}>
          {homePane('tournament',
            <>
            <TournamentSwitcher tid={activeTid} onPick={setActiveTid} onCreate={() => push({ name: 'wizard' })} />
            <HomeRouter
              tid={activeTid}
              onOpenLiveRound={() => push({ name: 'liveRound' })}
              onCreateTournament={() => push({ name: 'wizard' })}
              onTournamentFinished={(tid) => setStack([{ name: 'home' }, { name: 'celebration', tid }])}
              onOpenMyProfile={(p) => push({ name: 'playerProfile', player: p })}
              onOpenClub={() => setTab('club')}
              onOrganizeCasual={() => push({ name: 'casualCreate' })}
            />
            </>
          )}
          {homePane('players',
            <PlayersScreen
              onOpenPlayer={(p) => push({ name: 'playerProfile', player: p })}
              onAddPlayer={() => push({ name: 'playerEdit', player: null })}
              onOpenRequests={() => push({ name: 'adminRequests' })}
              onOpenAdmins={() => push({ name: 'admins' })}
              onOpenFce={() => push({ name: 'fceAdmin' })}
            />
          )}
          {homePane('club',
            <ClubScreen
              onOpenPlayer={(p) => push({ name: 'playerProfile', player: p })}
              onOpenTournament={(tid) => push({ name: 'tournamentDetail', tid })}
            />
          )}
          {homePane('history',
            <HistoryScreen
              onOpenTournament={(tid) => push({ name: 'tournamentDetail', tid })}
            />
          )}
          {top.name === 'liveRound' && (
            <LiveRoundScreen
              tid={activeTid}
              onBack={pop}
              onShareSchedule={() => push({ name: 'schedulePoster' })}
              onFinished={(tid) => setStack([{ name: 'home' }, { name: 'celebration', tid }])}
            />
          )}
          {top.name === 'wizard' && (
            <WizardScreen onClose={pop} onCreated={setActiveTid} />
          )}
          {top.name === 'casualCreate' && (
            <CasualCreateScreen onBack={pop} />
          )}
          {top.name === 'playerEdit' && (
            <PlayerEditScreen player={top.player} onClose={pop} />
          )}
          {top.name === 'myProfile' && (
            <MyCabinet
              onBack={pop}
              onOpenTournament={(tid) => push({ name: 'tournamentDetail', tid })}
              onEdit={(p) => push({ name: 'playerEdit', player: p })}
            />
          )}
          {top.name === 'adminRequests' && (
            <AdminRequestsScreen onBack={pop} />
          )}
          {top.name === 'fceCup' && <FceCupScreen onBack={pop} />}
          {top.name === 'fceAdmin' && <FceAdminScreen onBack={pop} />}
          {top.name === 'admins' && (
            <AdminsScreen onBack={pop} />
          )}
          {top.name === 'playerProfile' && (
            <PlayerProfileScreen
              pid={top.player.id}
              onBack={pop}
              onEdit={() => push({ name: 'playerEdit', player: top.player })}
              onOpenTournament={(tid) => push({ name: 'tournamentDetail', tid })}
            />
          )}
          {top.name === 'tournamentDetail' && (
            <TournamentDetailScreen
              tid={top.tid}
              onBack={pop}
              onOpenRound={(rn, mode) => push({ name: 'roundDetail', tid: top.tid, roundNum: rn, mode })}
            />
          )}
          {top.name === 'roundDetail' && (
            <RoundDetailScreen tid={top.tid} roundNum={top.roundNum} mode={top.mode} onBack={pop} />
          )}
          {top.name === 'celebration' && (
            <CelebrationScreen tid={top.tid} onClose={pop} />
          )}
          {top.name === 'schedulePoster' && (
            <SchedulePosterScreen onClose={pop} tid={activeTid} />
          )}
        </div>
        {/* The sponsor runs across the whole app, not just its own page: a
            slim band above the tab bar, present on every home tab. It costs
            one line of height and never a tab slot — the bar belongs to the
            club (Roman, 2026-11-25). */}
        {showTabBar && <FceStrip onOpen={() => push({ name: 'fceCup' })} />}
        {showTabBar && (
          <TabBar
            active={tab}
            onChange={(t) => { if (t === 'cabinet') push({ name: 'myProfile' }); else setTab(t); }}
          />
        )}
      </div>
    </QueryClientProvider>
  );
}

// Role-aware first screen (the 'tournament' tab). Inside the provider so it can
// read /api/me: admins → management home, linked players → personal dashboard,
// brand-new users → welcome + join.
function HomeRouter({ onOpenLiveRound, onCreateTournament, onTournamentFinished, onOpenMyProfile, onOpenClub, onOrganizeCasual, tid }: {
  onOpenLiveRound: () => void;
  onCreateTournament: () => void;
  onTournamentFinished: (tid: number) => void;
  onOpenMyProfile: (p: Player) => void;
  onOpenClub: () => void;
  onOrganizeCasual: () => void;
  tid: number | null;
}) {
  const { data: me, isLoading } = useMe();
  if (isLoading) return null;
  if (me && !me.is_admin && me.player) {
    return (
      <PlayerHome
        tid={tid}
        onOpenProfile={() => onOpenMyProfile(me.player!)}
        onOpenClub={onOpenClub}
        onOpenLiveRound={onOpenLiveRound}
        onOrganizeCasual={onOrganizeCasual}
      />
    );
  }
  if (me && !me.is_admin && !me.player) {
    return <WelcomeScreen />;
  }
  return (
    <HomeScreen
      tid={tid}
      onOpenLiveRound={onOpenLiveRound}
      onCreateTournament={onCreateTournament}
      onTournamentFinished={onTournamentFinished}
      onOrganizeCasual={onOrganizeCasual}
    />
  );
}

// Personal cabinet entry: resolves the current user's linked player and shows
// their profile. Lives inside the provider so it can read /api/me.
function MyCabinet({ onBack, onOpenTournament, onEdit }: {
  onBack: () => void;
  onOpenTournament: (tid: number) => void;
  onEdit: (p: Player) => void;
}) {
  const { data: me, isLoading } = useMe();
  if (isLoading) return null;
  if (!me?.player) {
    return (
      <div style={{
        height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center',
        padding: 24, textAlign: 'center', color: '#7c7468',
        fontFamily: 'Georgia, serif', fontStyle: 'italic',
      }}>Профиль не привязан</div>
    );
  }
  return (
    <PlayerProfileScreen
      pid={me.player.id}
      onBack={onBack}
      onEdit={() => onEdit(me.player!)}
      onOpenTournament={onOpenTournament}
    />
  );
}


/** The sponsor's strip above the tab bar — shown only where the cup is on. */
function FceStrip({ onOpen }: { onOpen: () => void }) {
  const { data: me } = useMe();
  if (!me?.features?.fce_cup) return null;
  return (
    <button onClick={onOpen} style={{
      position: 'relative', overflow: 'hidden',
      display: 'flex', alignItems: 'center', gap: 10, width: '100%',
      background: `${FCE.ground} url(${FCE_ART.wave}) center 70% / cover no-repeat`,
      border: 'none', borderTop: `1px solid ${FCE.line}`,
      padding: '9px 14px', cursor: 'pointer', textAlign: 'left', fontFamily: FCE.font,
    }}>
      <img src={FCE_ART.iphoneTight} alt="" aria-hidden style={{
        width: 30, height: 42, objectFit: 'cover', borderRadius: 6, flexShrink: 0,
      }} />
      <span style={{ flex: 1, minWidth: 0 }}>
        <span style={{ display: 'block', fontSize: 14, fontWeight: 700, color: FCE.navy }}>
          Кубок FCE
        </span>
        <span style={{
          display: 'block', fontSize: 12, color: FCE.gray, marginTop: 1,
          whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
        }}>Бесплатные игры и 3 × iPhone 18 Pro</span>
      </span>
      <span style={{
        flexShrink: 0, background: FCE.blue, color: FCE.white, borderRadius: 999,
        padding: '6px 12px', fontSize: 12, fontWeight: 600,
        boxShadow: '0 4px 12px rgba(36, 104, 255, 0.25)',
      }}>Подробнее</span>
    </button>
  );
}
