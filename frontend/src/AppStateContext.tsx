import { useNavigate, useRouter, useRouterState } from '@tanstack/react-router';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import type { DataSpaceRef, User } from './types';
import { useAuth } from './lib/AuthProvider';
import type { AreaId } from './components/shell/areas';
import { hrefOf } from './appHosts';
import { routePath } from './routePath';
import { setDataSpace as setV1DataSpace } from './lib/v1/client';

interface AppStateContextType {
  /** The Data Space chosen in the app sidebar; null = Toàn tổ chức (no X-Data-Space, A1.2). */
  dataSpace: DataSpaceRef | null;
  setDataSpace: (space: DataSpaceRef | null) => void;
  /** What a link to another app carries in ?space=: the space's id, ORGANISATION_SCOPE, or
   *  nothing before a choice. */
  spaceScope: string | undefined;
  user: User;

  /* Navigation routing — single source of truth */
  activeModule: string;
  setActiveModule: (id: AreaId) => void;
  subTab: Record<string, string>;
  setSubTab: (moduleId: AreaId, subId: string) => void;
  getSubTab: (moduleId: AreaId, fallback?: string) => string | undefined;

  /* Navigation imperatives */
  navigate: (moduleId: AreaId, subId?: string, id?: string, options?: NavigateOptions) => void;
  /** The record a detail page shows: the third URL segment, /agents/run/<id>. */
  routeId: string | undefined;
  /** The page's query string, as the router has it (a page reads its own ?agent= from it). */
  searchStr: string;
  /** The HITL request the request drawer shows, from ?request= on any page. */
  requestId: string | undefined;
  /** Opens the drawer on a request (a history entry), or closes it (null, in place). */
  openRequest: (id: string | null) => void;
  /** The bell open on "Chờ bạn", from ?inbox=open on any page. */
  inboxOpen: boolean;
  openInbox: (open: boolean) => void;
}

/** `query` is added to the page's address, on another app's host too. */
type NavigateOptions = { replace?: boolean; query?: Record<string, string> };

const AppStateContext = createContext<AppStateContextType | undefined>(undefined);

/** Keep the Data Space selection stable across a full page reload. */
export const DATA_SPACE_STORAGE_KEY = 'dataagent.data-space';
export const ORGANISATION_SCOPE = '__organisation__';

/* ─── URL route helpers ────────────────────────────────────────────── */
/** Everyone lands on Hỏi: the number and the box, not a menu of areas. */
export const landingFor = (): { module: AreaId; sub?: string } => ({
  module: 'analyst',
  sub: 'ASK',
});

/** The route a pathname names, after the router has made it canonical. */
const routeOf = (pathname: string): { module: string; sub?: string; id?: string } => {
  const [module, sub, id] = pathname.replace(/^\/+/, '').split('/');
  return {
    module: module || landingFor().module,
    sub: sub ? sub.toUpperCase() : undefined,
    id: sub && id ? decodeURIComponent(id) : undefined,
  };
};

export const AppStateProvider = ({ children }: { children: ReactNode }) => {
  const [dataSpace, setDataSpaceState] = useState<DataSpaceRef | null>(null);
  const [spaceScope, setSpaceScope] = useState<string | undefined>(undefined);
  // navigate reads the scope here, so it keeps its identity when the space changes.
  const spaceScopeRef = useRef<string | undefined>(undefined);
  const setDataSpace = useCallback((space: DataSpaceRef | null) => {
    const scope = space?.id ?? ORGANISATION_SCOPE;
    // Every v1 call reads the header from the client, so it changes with the selection.
    setV1DataSpace(space?.id ?? null);
    if (typeof window !== 'undefined') window.localStorage.setItem(DATA_SPACE_STORAGE_KEY, scope);
    spaceScopeRef.current = scope;
    setSpaceScope(scope);
    setDataSpaceState(space);
  }, []);

  const { user: authUser, me } = useAuth();
  const user: User = {
    id: me?.id ?? authUser?.id ?? 'u_anon',
    name: me?.display_name ?? authUser?.name ?? authUser?.email ?? 'User',
    email: me?.email ?? authUser?.email ?? '',
  };

  /* Routing state: the router's location is the single source of truth (router.tsx). */
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const searchStr = useRouterState({ select: (state) => state.location.searchStr });
  const params = new URLSearchParams(searchStr);
  const requestId = params.get('request') || undefined;
  const inboxOpen = params.get('inbox') === 'open';
  const routerNavigate = useNavigate();
  const router = useRouter();
  const pushedKeys = useRouterState({
    select: (state) => (state.location.state as { pushedParams?: string[] }).pushedParams,
  });
  const current = useMemo(() => routeOf(pathname), [pathname]);
  const activeModule = current.module;
  const routeId = current.id;
  // The page last open in each area, so returning to an area can reopen it (getSubTab).
  const [remembered, setRemembered] = useState<Record<string, string>>({});
  // A page opened by a link (AppLink) is remembered too, not only one opened by navigate().
  useEffect(() => {
    const { module, sub } = current;
    if (sub) setRemembered((prev) => (prev[module] === sub ? prev : { ...prev, [module]: sub }));
  }, [current]);
  const subTab = useMemo(() => {
    const next = { ...remembered };
    if (current.sub) next[current.module] = current.sub;
    else delete next[current.module];
    return next;
  }, [remembered, current.module, current.sub]);

  const navigate = useCallback(
    (moduleId: AreaId, subId?: string, id?: string, options: NavigateOptions = {}) => {
      setRemembered((prev) => {
        const next = { ...prev };
        if (subId) next[moduleId] = subId;
        else delete next[moduleId];
        return next;
      });
      const page = subId ? id : undefined;
      const address = hrefOf(moduleId, subId, page, {
        space: spaceScopeRef.current,
        query: options.query,
      });
      // Another app's host is another origin: a real page load, carrying the Data Space.
      if (address.external) {
        if (options.replace) window.location.replace(address.href);
        else window.location.assign(address.href);
        return;
      }
      // A new page is a history entry, so Back returns from a detail page to its list. The query
      // string stays: Keycloak reads ?code=&state= from it on its redirect back.
      const search = new URLSearchParams(window.location.search);
      // The request drawer, the bell, the source list's tab and the source being set up again belong
      // to the page they were opened on.
      search.delete('request');
      search.delete('inbox');
      search.delete('loai');
      search.delete('nguon');
      // An empty value takes the key out of the address.
      for (const [key, value] of Object.entries(options.query ?? {}))
        if (value) search.set(key, value);
        else search.delete(key);
      const query = search.toString();
      void routerNavigate({
        href: `${routePath(moduleId, subId, page)}${query ? `?${query}` : ''}`,
        replace: options.replace,
      });
    },
    [routerNavigate],
  );

  // Opening is a history entry, so Back closes; closing from the page's own push goes back to it,
  // closing a pasted URL's first entry replaces it in place.
  const setParam = useCallback(
    (key: string, value: string | null) => {
      const pushed = pushedKeys ?? [];
      if (!value && pushed.includes(key)) {
        router.history.back();
        return;
      }
      const search = new URLSearchParams(searchStr);
      if (value) search.set(key, value);
      else search.delete(key);
      const query = search.toString();
      void routerNavigate({
        href: `${pathname}${query ? `?${query}` : ''}`,
        replace: !value,
        state: value ? ({ pushedParams: [...pushed, key] } as never) : undefined,
      });
    },
    [pathname, searchStr, pushedKeys, router, routerNavigate],
  );
  const openRequest = useCallback((id: string | null) => setParam('request', id), [setParam]);
  const openInbox = useCallback(
    (open: boolean) => setParam('inbox', open ? 'open' : null),
    [setParam],
  );

  const setActiveModule = useCallback((id: AreaId) => navigate(id, subTab[id]), [navigate, subTab]);

  const setSubTab = useCallback(
    (moduleId: AreaId, subId: string) => {
      if (moduleId === activeModule) navigate(moduleId, subId);
      else setRemembered((prev) => ({ ...prev, [moduleId]: subId }));
    },
    [activeModule, navigate],
  );

  const getSubTab = useCallback(
    (moduleId: AreaId, fallback?: string) => subTab[moduleId] ?? fallback,
    [subTab],
  );

  return (
    <AppStateContext.Provider
      value={{
        dataSpace,
        setDataSpace,
        spaceScope,
        user,
        activeModule,
        setActiveModule,
        subTab,
        setSubTab,
        getSubTab,
        navigate,
        routeId,
        searchStr,
        requestId,
        openRequest,
        inboxOpen,
        openInbox,
      }}
    >
      {children}
    </AppStateContext.Provider>
  );
};

export const useAppState = () => {
  const context = useContext(AppStateContext);
  if (!context) throw new Error('useAppState must be used within AppStateProvider');
  return context;
};
