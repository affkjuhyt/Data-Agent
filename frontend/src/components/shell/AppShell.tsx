import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { DATA_SPACE_STORAGE_KEY, ORGANISATION_SCOPE, useAppState } from '../../AppStateContext';
import { firstPageOf } from '../../constants';
import { AppTopBar } from './AppTopBar';
import { BreadcrumbBar, BreadcrumbTail, combineCrumbs, routeCrumbs } from './breadcrumb';
import { CommandPalette } from './CommandPalette';
import { DoorLinks } from './DoorLinks';
import { OpenTabs, ViewerSidebar } from './ViewerSidebar';
import { doorId, doorsFor, surfaceOfRoute, type ShellDoor } from './viewerNav';
import type { AreaId } from './areas';
import { useCapabilities } from './useCapabilities';
import { useShellCounts } from './useShellCounts';
import { useInitialSpace } from './useInitialSpace';
import { listDataSpaces } from '../../lib/v1/api';
import { useV1 } from '../../lib/v1/useV1';
import { setOpenLastUsed } from '../../lib/v1/explore';
import { MobileTabBar, mobileTabOf } from './MobileTabBar';
import { NotificationDrawer } from '../../features/notifications/NotificationDrawer';
import { useAuth } from '../../lib/AuthProvider';

/*
 * The frame: a top bar (Data Space, ⌘K, bell, avatar) and one sidebar. Askers see Hỏi, Ghim,
 * Của tôi and Bản tin. A steward's Dữ liệu swaps that list for the data rail
 * (nguồn, tệp, tài liệu, chỉ số, SQL, kỳ chốt, khám phá) and Cần bạn.
 * A second door opened this visit becomes a tab above the page.
 * ⌘K / Ctrl+K still opens the command palette, which lists every screen.
 */
export function AppShell({
  children,
  initialSpaceId = '',
}: {
  children: ReactNode;
  /** The space picked on "v3.1 · Chọn Data Space" before the shell opened; '' = Toàn tổ chức. */
  initialSpaceId?: string;
}) {
  const {
    activeModule,
    subTab,
    navigate,
    user,
    dataSpace,
    setDataSpace,
    routeId,
    surface,
    setSurface,
  } = useAppState();
  const { logout, me } = useAuth();
  const area = activeModule as AreaId;
  const page = subTab[area] ?? firstPageOf(area);
  // The Data Space switcher ("v3.1 · Chọn Data Space"): the spaces the viewer belongs to
  // (GET /v1/data-spaces). "Toàn tổ chức" sends no X-Data-Space; choosing a space sets the
  // header for every v1 call and remounts the page so it reloads for that space.
  const spaces = useV1(['listDataSpaces'], listDataSpaces);
  const held = useCapabilities();
  const capabilities = useMemo(() => [...held], [held]);
  const canPrepare = held.has('admin_data') || held.has('admin') || held.has('compliance');
  const shownSurface = canPrepare ? surface : 'ask';
  const doors = doorsFor(shownSurface);
  const activeDoor = doorId(shownSurface, area, page);
  // A steward who opens Nguồn from ⌘K or a deep link must see the Dữ liệu list, not Báo cáo.
  const routeSurface = canPrepare ? surfaceOfRoute(area, page) : undefined;
  useEffect(() => {
    if (routeSurface && routeSurface !== surface) setSurface(routeSurface);
  }, [routeSurface, surface, setSurface]);
  const [opened, setOpened] = useState<string[]>([]);
  const seenDoor = useRef('');
  const doorKey = `${shownSurface}:${activeDoor ?? ''}`;
  if (seenDoor.current !== doorKey) {
    seenDoor.current = doorKey;
    if (activeDoor && !opened.includes(activeDoor)) setOpened((ids) => [...ids, activeDoor]);
  }
  const openDoors = doors.filter((door) => opened.includes(door.id));
  const openDoor = (door: ShellDoor) => {
    const next = surfaceOfRoute(door.area, door.page) ?? shownSurface;
    setSurface(next);
    navigate(door.area, door.page ?? firstPageOf(door.area));
  };
  const switchSurface = (next: typeof surface) => {
    setSurface(next);
    if (next === 'prepare') {
      if (surfaceOfRoute(area, page) !== 'prepare') navigate('data', 'SOURCES');
      return;
    }
    if (surfaceOfRoute(area, page) !== 'ask') navigate('analysis', 'ASK');
  };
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

  const { markChosen } = useInitialSpace(candidateId, spaces.data?.items, setDataSpace);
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

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  return (
    <div className="flex h-screen flex-col bg-background text-foreground">
      <AppTopBar
        needsYouCount={counts.needsYou}
        runningAgents={counts.runningAgents}
        workspaceName={spaceName}
        workspaces={spaceOptions}
        onWorkspace={chooseSpace}
        onOpenCommand={() => setPaletteOpen(true)}
        onOpenNotifications={() => setNotificationsOpen(true)}
        onOpenNeedsYou={() => navigate('needs-you')}
        onOpenAccount={(accountPage) => navigate('account', accountPage)}
        onLogout={logout}
        userName={user.name}
      />
      <div className="flex min-h-0 flex-1">
        <ViewerSidebar
          doors={doors}
          activeId={activeDoor}
          surface={shownSurface}
          canPrepare={canPrepare}
          onOpen={openDoor}
          onSearch={() => setPaletteOpen(true)}
          onSurface={switchSurface}
        />
        {/* The trail and the door strip stay put. The page under them is the scrollport, so a
            workbench can be h-full and scroll its own panes. Under 768px the bottom tab bar
            covers 57px plus the device inset; the page scrolls above it. */}
        <main key={dataSpace?.id ?? ''} className="flex min-h-0 min-w-0 flex-1 flex-col bg-card">
          {spaceReady ? (
            <BreadcrumbTail.Provider value={setTail}>
              <BreadcrumbBar crumbs={crumbs} />
              <OpenTabs doors={openDoors} activeId={activeDoor} onOpen={openDoor} />
              <DoorLinks area={area} page={page} capabilities={capabilities} />
              <div className="min-h-0 flex-1 overflow-y-auto max-[767px]:pb-[calc(57px+env(safe-area-inset-bottom))]">
                {children}
              </div>
            </BreadcrumbTail.Provider>
          ) : (
            <div className="flex min-h-0 flex-1 items-center justify-center p-da-xl">
              <p className="text-muted-foreground da-body">Đang mở Data Space…</p>
            </div>
          )}
        </main>
      </div>
      <MobileTabBar
        active={mobileTabOf(area, page, canPrepare)}
        needsYouCount={counts.needsYou}
        canPrepare={canPrepare}
        onSelect={(tab) => {
          if (tab === 'ask') {
            setSurface('ask');
            navigate('analysis', 'ASK');
          } else if (tab === 'pinned') {
            setSurface('ask');
            navigate('analysis', 'DASHBOARD');
          } else if (tab === 'mine') {
            setSurface('ask');
            navigate('analysis', 'SESSIONS');
          } else if (tab === 'digest') {
            setSurface('ask');
            navigate('analysis', 'DIGEST');
          } else if (tab === 'sources') {
            setSurface('prepare');
            navigate('data', 'SOURCES');
          } else if (tab === 'needs-you') {
            setSurface('prepare');
            navigate('needs-you');
          } else navigate(tab, firstPageOf(tab));
        }}
      />
      <NotificationDrawer
        open={notificationsOpen}
        onClose={() => setNotificationsOpen(false)}
        onOpenTarget={(route) =>
          navigate(route.area, route.page ?? firstPageOf(route.area), route.id)
        }
      />
      <CommandPalette
        capabilities={capabilities}
        surface={shownSurface}
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        onNavigate={(target, page) => {
          setPaletteOpen(false);
          const nextPage = page ?? firstPageOf(target);
          const next = surfaceOfRoute(target as AreaId, nextPage);
          if (next) setSurface(next);
          navigate(target, nextPage);
        }}
      />
    </div>
  );
}
