import {
  createBrowserHistory,
  createRootRoute,
  createRoute,
  createRouter,
  notFound,
  redirect,
  type LocationRewrite,
  type RouterHistory,
} from '@tanstack/react-router';
import type { ReactElement } from 'react';
import App from './App';
import {
  appHosts,
  appOfArea,
  appOfHost,
  canonicalArea,
  legacyTarget,
  resolveLegacy,
  type AppHosts,
  type AppKey,
} from './appHosts';
import { landingFor } from './AppStateContext';
import { firstPageOf } from './constants';
import { routePath } from './routePath';

/*
 * The app's URLs: /<area>[/<page>[/<id>]], the page lowercased (/admin/data_spaces/<id>). The
 * routes only match and canonicalise an upper-case page to its lower-case form. Which screen a page
 * draws stays in ROUTE_MAP, read by App through useAppState(), so the screens did not change when
 * the router did. On an app's own host the address drops the area (agents.<domain>/run/1): a
 * rewrite adds it back before matching, so the routes and the router's location keep it.
 */
type Params = { area: string; page?: string; id?: string; _splat?: string };
type AppArea = Exclude<AppKey, 'root'>;
// `area` is the app whose host this is; `onRoot` is the root domain of a host table.
type Host = { hosts: AppHosts | null; hostname: string; area: AppArea | null; onRoot: boolean };

function canonical({ area, page, id, _splat }: Params, search: string, host: Host) {
  const path = `${routePath(area, page, id)}${_splat ? `/${_splat}` : ''}`;
  const target = legacyTarget(path);
  if (!target) {
    if (_splat) throw notFound();
    return;
  }
  // A link built on the root domain (email, Slack, bookmark) for a page of an app with its own host.
  const away = host.onRoot && appOfArea(target.area) !== 'root' ? resolveLegacy(path, host) : null;
  if (away?.external) {
    window.location.replace(`${away.href}${search}`);
    // The page is leaving: never settle, so this app's screen does not mount and call the api.
    return new Promise<never>(() => {});
  }
  const shownPage =
    target.page ?? (host.area === target.area ? firstPageOf(host.area)?.toUpperCase() : undefined);
  if (target.area !== area || shownPage?.toLowerCase() !== page || target.id !== id || _splat) {
    const query = new URLSearchParams(search);
    for (const [key, value] of Object.entries(target.query ?? {})) query.set(key, value);
    const kept = query.toString();
    throw redirect({
      href: `${routePath(target.area, shownPage, target.id)}${kept ? `?${kept}` : ''}`,
      replace: true,
    });
  }
}

function landingOf(host: Host): string {
  if (host.area) return routePath(host.area, firstPageOf(host.area));
  const { module, sub } = host.onRoot ? { module: 'home', sub: undefined } : landingFor();
  return routePath(module, sub);
}

function routeTreeOf(layout: () => ReactElement, host: Host) {
  const rootRoute = createRootRoute({ component: layout, notFoundComponent: layout });
  const toCanonical = ({ params, location }: { params: Params; location: { searchStr: string } }) =>
    canonical(params, location.searchStr, host);

  const indexRoute = createRoute({
    getParentRoute: () => rootRoute,
    path: '/',
    beforeLoad: ({ location }) => {
      throw redirect({ href: `${landingOf(host)}${location.searchStr}`, replace: true });
    },
  });
  const areaRoute = createRoute({
    getParentRoute: () => rootRoute,
    path: '$area',
    beforeLoad: toCanonical,
  });
  const pageRoute = createRoute({
    getParentRoute: () => rootRoute,
    path: '$area/$page',
    beforeLoad: toCanonical,
  });
  const recordRoute = createRoute({
    getParentRoute: () => rootRoute,
    path: '$area/$page/$id',
    beforeLoad: toCanonical,
  });
  // Old links one segment deeper (/admin/access/policies/<id>); anything else there is not found.
  const deeperRoute = createRoute({
    getParentRoute: () => rootRoute,
    path: '$area/$page/$id/$',
    beforeLoad: toCanonical,
  });
  return rootRoute.addChildren([indexRoute, areaRoute, pageRoute, recordRoute, deeperRoute]);
}

/** Adds the app's area to a path of its host before matching and takes it off before history. */
function hostRewrite(app: AppArea): LocationRewrite {
  const prefix = `/${app}`;
  const firstSegment = (pathname: string) => pathname.split('/')[1] ?? '';
  return {
    input: ({ url }) => {
      // /analysis/... on the analyst host is the old alias, redirected by canonical().
      if (canonicalArea(firstSegment(url.pathname)) !== app)
        url.pathname = `${prefix}${url.pathname === '/' ? '' : url.pathname}`;
      return url;
    },
    output: ({ url }) => {
      if (firstSegment(url.pathname) === app)
        url.pathname = url.pathname.slice(prefix.length) || '/';
      return url;
    },
  };
}

/**
 * The app's router. Tests pass a memory history, a small layout in place of App, and the host
 * table and hostname the browser would give.
 */
export function createAppRouter({
  history = createBrowserHistory(),
  layout = App,
  hosts = appHosts(),
  hostname = window.location.hostname,
}: {
  history?: RouterHistory;
  layout?: () => ReactElement;
  hosts?: AppHosts | null;
  hostname?: string;
} = {}) {
  const app = appOfHost(hostname, hosts);
  const area = app && app !== 'root' ? app : null;
  const host: Host = { hosts, hostname, area, onRoot: app === 'root' };
  return createRouter({
    routeTree: routeTreeOf(layout, host),
    history,
    rewrite: area ? hostRewrite(area) : undefined,
  });
}

type AppRouter = ReturnType<typeof createAppRouter>;

declare module '@tanstack/react-router' {
  interface Register {
    router: AppRouter;
  }
}
