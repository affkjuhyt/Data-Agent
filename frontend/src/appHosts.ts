import { setting } from './lib/runtimeConfig';
import { routePath } from './routePath';
import { ROUTE_MAP } from './routes';

export type AppKey = 'root' | 'agents' | 'data' | 'analyst' | 'admin';
export type AppHosts = Partial<Record<AppKey, string>> & { root: string };
export type Address = { href: string; external: boolean };

const APP_AREAS: readonly AppKey[] = ['agents', 'data', 'analyst', 'admin'];

const LEGACY_ALIASES: Record<string, string> = { analysis: 'analyst' };

export const canonicalArea = (area: string): string => LEGACY_ALIASES[area] ?? area;

export function parseAppHosts(raw: string | undefined): AppHosts | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Partial<AppHosts> | null;
    return parsed && typeof parsed.root === 'string' ? (parsed as AppHosts) : null;
  } catch {
    return null;
  }
}

export const appHosts = (): AppHosts | null => parseAppHosts(setting('VITE_APP_HOSTS'));

/** Where signing out lands: the root domain, so every app's session ends at one sign-in page. */
export const signedOutAddress = (): string => {
  const hosts = appHosts();
  return hosts ? `https://${hosts.root}` : window.location.origin;
};

export function appOfHost(hostname: string, hosts: AppHosts | null): AppKey | null {
  if (!hosts) return null;
  const match = (Object.keys(hosts) as AppKey[]).find((app) => hosts[app] === hostname);
  return match ?? null;
}

export const appOfArea = (area: string): AppKey =>
  (APP_AREAS as readonly string[]).includes(area) ? (area as AppKey) : 'root';

type Context = {
  hosts?: AppHosts | null;
  hostname?: string;
  space?: string;
  query?: Record<string, string>;
};

export function hrefOf(area: string, page?: string, id?: string, ctx: Context = {}): Address {
  const canonical = canonicalArea(area);
  const path = routePath(canonical, page, id);
  const hosts = ctx.hosts === undefined ? appHosts() : ctx.hosts;
  const search = (space?: string) => {
    const params = new URLSearchParams(space ? { space, ...ctx.query } : ctx.query).toString();
    return params ? `?${params}` : '';
  };
  if (!hosts) return { href: `${path}${search()}`, external: false };

  const app = appOfArea(canonical);
  const host = hosts[app] ?? hosts.root;
  // An app missing from the table lives on the root host, keeping its prefix.
  const ownsHost = app !== 'root' && hosts[app] !== undefined;
  const hostPath = ownsHost ? path.slice(`/${canonical}`.length) || '/' : path;
  if (host === (ctx.hostname ?? window.location.hostname))
    return { href: `${hostPath}${search()}`, external: false };
  return { href: `https://${host}${hostPath}${search(ctx.space)}`, external: true };
}

const safeDecode = (segment: string): string => {
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
};

type Target = { area: string; page?: string; id?: string; query?: Record<string, string> };

/** Old /needs-you links: the list is the bell's "Chờ bạn", a request opens in the request drawer. */
function needsYouTarget(rawPage?: string, id?: string): Target {
  const page = rawPage?.toLowerCase();
  // A conflict link carried the request's own id; a proposal or approval link the proposal's.
  if (page === 'conflict' && id) return { area: 'home', query: { request: id } };
  if ((page === 'proposal' || page === 'approval') && id)
    return { area: 'home', page: 'REQUEST', id };
  return { area: 'home', query: { inbox: 'open' } };
}

/**
 * The page an in-app link names (a path, maybe with a query), old links included: the area alias
 * and the pages folded into another. Null for anything else, an absolute URL included.
 */
export function legacyTarget(link: string): Target | null {
  if (!link.startsWith('/') || link.startsWith('//')) return null;
  const [path, search] = link.split(/\?(.*)/s);
  const query = search ? Object.fromEntries(new URLSearchParams(search)) : undefined;
  const target = pathTarget(path);
  return target && query ? { ...target, query: { ...query, ...target.query } } : target;
}

function pathTarget(path: string): Target | null {
  const [area, rawPage, rawId, ...rest] = path.split('/').filter(Boolean).map(safeDecode);
  if (!area) return null;
  const canonical = canonicalArea(area);
  if (area === 'needs-you') return rest.length ? null : needsYouTarget(rawPage, rawId);
  if (!Object.hasOwn(ROUTE_MAP, area) && !(APP_AREAS as readonly string[]).includes(canonical))
    return null;
  if (area === 'admin' && rawPage === 'access' && rawId === 'policies')
    return rest.length > 1 ? null : { area: canonical, page: 'POLICIES', id: rest[0] };
  if (area === 'data' && rawPage === 'datasets')
    return rawId
      ? { area: canonical, page: 'TABLE', id: rawId }
      : { area: canonical, page: 'CATALOG' };
  if (rest.length) return null;
  return { area: canonical, page: rawPage?.toUpperCase(), id: rawId };
}

export function resolveLegacy(
  path: string,
  ctx: Omit<Context, 'space' | 'query'> = {},
): Address | null {
  const target = legacyTarget(path);
  return target && hrefOf(target.area, target.page, target.id, { ...ctx, query: target.query });
}
