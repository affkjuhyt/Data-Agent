import { useEffect, useRef, useState, type ReactNode } from 'react';
import { DATA_SPACE_STORAGE_KEY, ORGANISATION_SCOPE, useAppState } from '../../AppStateContext';
import { AREA_RAILS, AREAS, firstPageOf, isRailPage, railItemOf } from '../../constants';
import { AppTopBar } from './AppTopBar';
import { BreadcrumbBar, BreadcrumbTail, combineCrumbs, routeCrumbs } from './breadcrumb';
import { CommandPalette } from './CommandPalette';
import { DoorLinks } from './DoorLinks';
import { SideRail } from './SideRail';
import type { AreaId, RailGroup } from './areas';
import { useCapabilities } from './useCapabilities';
import { useRailCounts } from './useRailCounts';
import { useShellCounts } from './useShellCounts';
import { useInitialSpace } from './useInitialSpace';
import { listDataSpaces } from '../../lib/v1/api';
import { useV1 } from '../../lib/v1/useV1';
import { setOpenLastUsed } from '../../lib/v1/explore';
import { MobileTabBar, mobileTabOf } from './MobileTabBar';
import { NotificationDrawer } from '../../features/notifications/NotificationDrawer';
import { useAuth } from '../../lib/AuthProvider';

/*
 * The frame shared by every desktop screen ("Spec · Khung trang"): the 56px top bar and the
 * 208px rail stay fixed, only the main region scrolls. The rail shows on an area's rail pages and
 * on its landing, with nothing marked there: a landing without it moved the page sideways on the
 * first click, and its cards never listed every door (Phân tích had no Dự báo, Theo dõi or
 * Cảnh báo). Off-rail pages get the full width. ⌘K / Ctrl+K opens the command palette.
 */
/**
 * The rail groups the viewer may see: items needing a capability they lack are left out.
 * Capabilities are A1.2's (`exec_vault`, `admin`, …): GET /v1/me's organisation-wide ones plus
 * what the chosen Data Space adds. The rail only hides links; the API still refuses on its own.
 */
export function railFor(
  groups: RailGroup[] | undefined,
  capabilities: string[],
): RailGroup[] | undefined {
  if (!groups) return undefined;
  const held = new Set(capabilities);
  return groups
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => !item.requires || held.has(item.requires)),
    }))
    .filter((group) => group.items.length > 0);
}

export function AppShell({
  children,
  initialSpaceId = '',
}: {
  children: ReactNode;
  /** The space picked on "v3.1 · Chọn Data Space" before the shell opened; '' = Toàn tổ chức. */
  initialSpaceId?: string;
}) {
  const { activeModule, subTab, navigate, user, dataSpace, setDataSpace, routeId } = useAppState();
  const { logout, me } = useAuth();
  const area = activeModule as AreaId;
  const page = subTab[area] ?? firstPageOf(area);
  // The Data Space switcher ("v3.1 · Chọn Data Space"): the spaces the viewer belongs to
  // (GET /v1/data-spaces). "Toàn tổ chức" sends no X-Data-Space; choosing a space sets the
  // header for every v1 call and remounts the page so it reloads for that space.
  const spaces = useV1(['listDataSpaces'], listDataSpaces);
  const held = useCapabilities();
  const capabilities = [...held];
  const rail =
    page === undefined || isRailPage(area, page)
      ? railFor(AREA_RAILS[area], capabilities)
      : undefined;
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
  // Only the area whose rail is on screen; an area with no rail (Trang chủ, Cần bạn) loads no counts.
  const railCounts = useRailCounts(rail ? area : undefined, rail, dataSpaceReady, dataSpace?.id);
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
    <div className="flex h-screen flex-col bg-card text-foreground">
      <AppTopBar
        areas={AREAS}
        active={area}
        onNavigate={(id) => navigate(id, firstPageOf(id))}
        needsYouCount={counts.needsYou}
        runningAgents={counts.runningAgents}
        workspaceName={spaceName}
        workspaces={spaceOptions}
        onWorkspace={chooseSpace}
        onOpenCommand={() => setPaletteOpen(true)}
        onOpenNotifications={() => setNotificationsOpen(true)}
        onOpenAccount={(page) => navigate('account', page)}
        onLogout={logout}
        userName={user.name}
      />
      <div className="flex min-h-0 flex-1 max-[1023px]:flex-col">
        {rail && (
          <SideRail
            label={AREAS.find((a) => a.id === area)?.label ?? ''}
            groups={rail}
            active={railItemOf(area, page) ?? ''}
            counts={area === 'agents' ? { ...railCounts, TEAM: counts.agents } : railCounts}
            area={area}
          />
        )}
        {/* The trail and the door strip stay put. The page under them is the scrollport, so a
            workbench can be h-full and scroll its own panes. Under 768px the bottom tab bar
            covers 57px plus the device inset; the page scrolls above it. */}
        <main key={dataSpace?.id ?? ''} className="flex min-h-0 min-w-0 flex-1 flex-col">
          {spaceReady ? (
            <BreadcrumbTail.Provider value={setTail}>
              <BreadcrumbBar crumbs={crumbs} />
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
        active={mobileTabOf(area, page)}
        needsYouCount={counts.needsYou}
        onSelect={(tab) =>
          tab === 'ask' ? navigate('analysis', 'ASK') : navigate(tab, firstPageOf(tab))
        }
      />
      <NotificationDrawer
        open={notificationsOpen}
        onClose={() => setNotificationsOpen(false)}
        onOpenTarget={(route) =>
          navigate(route.area, route.page ?? firstPageOf(route.area), route.id)
        }
      />
      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        onNavigate={(target, page) => {
          setPaletteOpen(false);
          navigate(target, page ?? firstPageOf(target));
        }}
      />
    </div>
  );
}
