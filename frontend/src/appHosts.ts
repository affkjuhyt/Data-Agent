import { setting } from './lib/runtimeConfig';
import { routePath } from './routePath';
import { ROUTE_MAP } from './routes';

export type AppKey = 'root' | 'agents' | 'data' | 'analyst' | 'admin';
export type AppHosts = Partial<Record<AppKey, string>> & { root: string };
type Address = { href: string; external: boolean };

export const APP_AREAS: readonly AppKey[] = ['agents', 'data', 'analyst', 'admin'];

export const LEGACY_ALIASES: Record<string, string> = { analysis: 'analyst' };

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

type Context = { hosts?: AppHosts | null; hostname?: string; space?: string };

export function hrefOf(area: string, page?: string, id?: string, ctx: Context = {}): Address {
  const canonical = canonicalArea(area);
  const path = routePath(canonical, page, id);
  const hosts = ctx.hosts === undefined ? appHosts() : ctx.hosts;
  if (!hosts) return { href: path, external: false };

  const app = appOfArea(canonical);
  const host = hosts[app] ?? hosts.root;
  const hostname = ctx.hostname ?? window.location.hostname;
  // An app missing from the table lives on the root host, keeping its prefix.
  const ownsHost = app !== 'root' && hosts[app] !== undefined;
  const hostPath = ownsHost ? path.slice(`/${canonical}`.length) || '/' : path;
  if (host === hostname) return { href: hostPath, external: false };
  const query = ctx.space ? `?space=${encodeURIComponent(ctx.space)}` : '';
  return { href: `https://${host}${hostPath}${query}`, external: true };
}

const safeDecode = (segment: string): string => {
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
};

export function resolveLegacy(path: string, ctx: Omit<Context, 'space'> = {}): Address | null {
  const [area, page, rawId] = path.split('/').filter(Boolean);
  if (!area) return null;
  const id = rawId === undefined ? undefined : safeDecode(rawId);
  const canonical = canonicalArea(area);
  if (!Object.hasOwn(ROUTE_MAP, area) && !(APP_AREAS as readonly string[]).includes(canonical)) return null;
  // Pages the old nav had that the app sidebars folded into another page.
  if (area === 'admin' && page === 'access' && id === 'policies') {
    return hrefOf(canonical, 'POLICIES', undefined, ctx);
  }
  if (area === 'data' && page === 'datasets') return hrefOf(canonical, 'CATALOG', undefined, ctx);
  return hrefOf(canonical, page?.toUpperCase(), id, ctx);
}
