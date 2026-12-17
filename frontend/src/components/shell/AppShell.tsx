import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { DATA_SPACE_STORAGE_KEY, ORGANISATION_SCOPE, useAppState } from '../../AppStateContext';
import { PanelLeftOpen } from 'lucide-react';
import {
  AREA_RAILS,
  AREAS,
  firstPageOf,
  railFor,
  railItemOf,
  viewerOf,
  visibleRails,
} from '../../constants';
import { AgentPanel } from './AgentPanel';
import { AppRail } from './AppRail';
import { AreaSidebar } from './AreaSidebar';
import { BreadcrumbBar, BreadcrumbTail, combineCrumbs, routeCrumbs } from './breadcrumb';
import { CommandPalette } from './CommandPalette';
import { holds, type AreaId } from './areas';
import { hrefOf } from '../../appHosts';
import { SpaceMenu } from './SpaceMenu';
import { useRailCounts } from './useRailCounts';
import { useCapabilities } from './useCapabilities';
import { useShellCounts } from './useShellCounts';
import { useInitialSpace } from './useInitialSpace';
import { listDataSpaces } from '../../lib/v1/api';
import { useV1 } from '../../lib/v1/useV1';
import { setOpenLastUsed } from '../../lib/v1/explore';
import { MobileTabBar, mobileTabOf, type MobileTab } from './MobileTabBar';
import { NotificationDrawer } from '../../features/notifications/NotificationDrawer';
import { useAuth } from '../../lib/AuthProvider';

/*
 * The frame: the dark icon column (app switcher, search, notifications, agent, account), the open
 * app's sidebar, the page, and the agent on the right. ⌘K opens the command palette, "." the agent.
 */
const ADMIN_CAPABILITIES = ['admin', 'compliance', 'audit_read'];
const SIDEBAR_KEY = 'da.sidebar.collapsed';
const AGENT_KEY = 'da.agent.open';
const stored = (key: string) =>
  typeof window !== 'undefined' && window.localStorage.getItem(key) === '1';
const MOBILE_ROUTES: Record<MobileTab, { area: AreaId; page?: string }> = {
  ask: { area: 'analyst', page: 'ASK' },
  pinned: { area: 'analyst', page: 'DASHBOARD' },
  mine: { area: 'analyst', page: 'SESSIONS' },
  digest: { area: 'analyst', page: 'DIGEST' },
  sources: { area: 'data', page: 'SOURCES' },
  'needs-you': { area: 'needs-you' },
};

export function AppShell({
  children,
  initialSpaceId = '',
}: {
  children: ReactNode;
  /** The space picked on "v3.1 · Chọn Data Space" before the shell opened; '' = Toàn tổ chức. */
  initialSpaceId?: string;
}) {
  const { activeModule, subTab, navigate, user, dataSpace, setDataSpace, spaceScope, routeId } =
    useAppState();
  const { logout, me } = useAuth();
  const area = activeModule as AreaId;
  // The Data Space switcher ("v3.1 · Chọn Data Space"): the spaces the viewer belongs to
  // (GET /v1/data-spaces). "Toàn tổ chức" sends no X-Data-Space; choosing a space sets the
  // header for every v1 call and remounts the page so it reloads for that space.
  const spaces = useV1(['listDataSpaces'], listDataSpaces);
  const held = useCapabilities();
  const { capabilities, canPrepare, surface: shownSurface } = useMemo(() => viewerOf(held), [held]);
  const landingOf = (target: AreaId) => firstPageOf(target, shownSurface, capabilities);
  const page = subTab[area] ?? landingOf(area);
  const apps = AREAS.filter(
    (entry) => entry.description && (entry.id !== 'admin' || holds(held, ADMIN_CAPABILITIES)),
  );
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => stored(SIDEBAR_KEY));
  const [agentOpen, setAgentOpen] = useState(() => stored(AGENT_KEY));
  const toggle = (key: string, set: (next: (open: boolean) => boolean) => void) =>
    set((open) => {
      window.localStorage.setItem(key, open ? '0' : '1');
      return !open;
    });
  const rail = railFor(visibleRails(area, shownSurface), capabilities);
  const railItem = railItemOf(area, page);
  const pageLabel =
    rail?.flatMap((group) => group.items).find((item) => item.id === railItem)?.label ??
    AREAS.find((entry) => entry.id === area)?.label ??
    '';
  const [tail, setTail] = useState<string[] | null>(null);
  const routeKey = `${area}:${page ?? ''}:${routeId ?? ''}`;
  const seenRoute = useRef(routeKey);
  if (seenRoute.current !== routeKey) {
    seenRoute.current = routeKey;
    setTail(null);
  }
  const crumbs = combineCrumbs(routeCrumbs(area, page), tail);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [notificationsOpen, setNotificationsOpen] = useState(false);

  const pickedBeforeShell = useRef(initialSpaceId);
  const storedSpace =
    typeof window !== 'undefined' ? window.localStorage.getItem(DATA_SPACE_STORAGE_KEY) : null;
  const organisationScope = storedSpace === ORGANISATION_SCOPE;
  const candidateId =
    pickedBeforeShell.current ||
    me?.default_data_space_id ||
    (storedSpace && storedSpace !== ORGANISATION_SCOPE ? storedSpace : '') ||
    spaces.data?.items[0]?.id ||
    '';

  const { markChosen, settled: spaceSettled } = useInitialSpace(
    candidateId,
    spaces.data?.items,
    setDataSpace,
  );
  const chooseSpace = (id: string) => {
    markChosen();
    const ds = spaces.data?.items.find((s) => s.id === id);
    setDataSpace(ds ? { id: ds.id, name: ds.name } : null);
    // "Mở Data Space dùng gần nhất" keeps the last one in the account, and it is read before the
    // browser's own memory on the next load: without this a reload reopened the old default.
    if (ds && me?.default_data_space_id && me.default_data_space_id !== ds.id) {
      void setOpenLastUsed(true, ds.id).catch(() => undefined);
    }
  };
  const spaceOptions = [
    { id: '', name: 'Toàn tổ chức' },
    ...(spaces.data?.items ?? []).map((ds) => ({ id: ds.id, name: ds.name })),
  ];
  const spaceName = dataSpace?.name ?? 'Toàn tổ chức';
  // Data screens require X-Data-Space. Do not mount them during the bootstrap render where
  // the list has arrived but the selected id has not yet reached the shared API client.
  const spaceReady =
    spaces.data !== undefined &&
    (organisationScope || dataSpace !== null || spaces.data.items.length === 0);
  // Both the rail and the global badges call Data Space-scoped list APIs. They must follow the
  // same bootstrap gate as the page content, otherwise the shell itself creates 400s on reload.
  const dataSpaceReady = spaceReady && dataSpace !== null;
  const counts = useShellCounts(dataSpaceReady, dataSpace?.id);
  const railCounts = useRailCounts(area, rail, dataSpaceReady, dataSpace?.id);

  // An app host's "/" lands on the first page before capabilities are known: once they are, a
  // sidebar page this viewer does not see gives way to their own first page. They are known
  // only once the opening space is applied: a stored Toàn tổ chức makes spaceReady true a render
  // before the space (and the capabilities it grants, admin_data among them) is in place.
  const capabilitiesKnown =
    Boolean(me) && spaceReady && (spaceSettled || spaces.data?.items.length === 0);
  const hiddenRailPage =
    page !== undefined &&
    Boolean(AREA_RAILS[area]?.some((group) => group.items.some((item) => item.id === page))) &&
    !rail?.some((group) => group.items.some((item) => item.id === page));
  // An app the switcher does not offer this viewer (Quản trị's host opened from a bookmark).
  const closedApp =
    Boolean(AREAS.find((entry) => entry.id === area)?.description) &&
    !apps.some((entry) => entry.id === area);
  useEffect(() => {
    if (!capabilitiesKnown) return;
    if (closedApp) return navigate('home', undefined, undefined, { replace: true });
    const first = hiddenRailPage && firstPageOf(area, shownSurface, capabilities);
    if (first) navigate(area, first, undefined, { replace: true });
  }, [capabilitiesKnown, closedApp, hiddenRailPage, area, shownSurface, capabilities, navigate]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPaletteOpen((open) => !open);
        return;
      }
      const target = event.target as HTMLElement | null;
      const typing = target?.closest('input, textarea, select, [contenteditable="true"]');
      if (event.key === '.' && !typing && !event.metaKey && !event.ctrlKey && !event.altKey) {
        event.preventDefault();
        toggle(AGENT_KEY, setAgentOpen);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  return (
    <div className="flex h-screen bg-background text-foreground max-[767px]:flex-col">
      <AppRail
        apps={apps}
        active={area}
        needsYouCount={counts.needsYou}
        onPickApp={(app) => navigate(app, landingOf(app))}
        appHref={(app) => hrefOf(app, landingOf(app), undefined, { space: spaceScope }).href}
        onOpenCommand={() => setPaletteOpen(true)}
        onOpenNotifications={() => setNotificationsOpen(true)}
        onOpenAccount={(accountPage) => navigate('account', accountPage)}
        onLogout={logout}
        agentOpen={agentOpen}
        onToggleAgent={() => toggle(AGENT_KEY, setAgentOpen)}
        userName={user.name}
        spaceInSidebar={Boolean(rail) && !sidebarCollapsed}
        spaceMenu={
          <SpaceMenu
            name={spaceName}
            options={spaceOptions}
            onSelect={chooseSpace}
            iconOnDesktop
            className="flex h-8 max-w-[160px] items-center gap-1 rounded-md px-2 text-[13px] text-shell-muted hover:bg-shell-hover hover:text-shell-foreground focus-visible:outline-2 focus-visible:outline-shell-foreground min-[768px]:size-10 min-[768px]:justify-center min-[768px]:px-0"
          />
        }
      />
      <div className="flex min-h-0 min-w-0 flex-1">
        {rail && !sidebarCollapsed && (
          <AreaSidebar
            area={area}
            page={page}
            surface={shownSurface}
            capabilities={capabilities}
            counts={railCounts}
            onCollapse={() => toggle(SIDEBAR_KEY, setSidebarCollapsed)}
            appLabel={AREAS.find((entry) => entry.id === area)?.label ?? ''}
            workspaceName={spaceName}
            workspaces={spaceOptions}
            onWorkspace={chooseSpace}
          />
        )}
        {/* The page is the scrollport, so a workbench can be h-full and scroll its own panes. */}
        <main
          key={dataSpace?.id ?? ''}
          className="flex min-h-0 min-w-0 flex-1 flex-col bg-background"
        >
          {spaceReady ? (
            <BreadcrumbTail.Provider value={setTail}>
              <div className="flex h-10 shrink-0 items-center border-b border-border bg-card">
                {rail && sidebarCollapsed && (
                  <button
                    type="button"
                    onClick={() => toggle(SIDEBAR_KEY, setSidebarCollapsed)}
                    aria-label="Mở danh sách trang"
                    className="ml-2 inline-flex size-8 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
                  >
                    <PanelLeftOpen className="size-4" strokeWidth={1.5} aria-hidden />
                  </button>
                )}
                <BreadcrumbBar crumbs={crumbs} />
              </div>
              <div className="min-h-0 flex-1 overflow-y-auto max-[767px]:pb-[calc(57px+env(safe-area-inset-bottom))]">
                {children}
              </div>
            </BreadcrumbTail.Provider>
          ) : (
            <div className="flex min-h-0 flex-1 items-center justify-center p-6">
              <p className="text-[14px] text-muted-foreground">Đang mở Data Space…</p>
            </div>
          )}
        </main>
        {agentOpen && spaceReady && (
          <AgentPanel
            area={area}
            pageLabel={pageLabel}
            onClose={() => toggle(AGENT_KEY, setAgentOpen)}
          />
        )}
      </div>
      <MobileTabBar
        active={mobileTabOf(area, page, canPrepare)}
        needsYouCount={counts.needsYou}
        canPrepare={canPrepare}
        onSelect={(tab) => {
          const route = MOBILE_ROUTES[tab];
          navigate(route.area, route.page);
        }}
      />
      <NotificationDrawer
        open={notificationsOpen}
        onClose={() => setNotificationsOpen(false)}
        onOpenTarget={(route) =>
          navigate(route.area, route.page ?? landingOf(route.area), route.id)
        }
      />
      <CommandPalette
        capabilities={capabilities}
        surface={shownSurface}
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        onNavigate={(target, page) => {
          setPaletteOpen(false);
          navigate(target, page ?? landingOf(target));
        }}
      />
    </div>
  );
}
