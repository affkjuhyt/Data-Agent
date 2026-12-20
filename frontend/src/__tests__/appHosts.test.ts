import fc from 'fast-check';
import { describe, expect, it, test } from 'vitest';
import {
  appOfArea,
  appOfHost,
  canonicalArea,
  hrefOf,
  legacyTarget,
  parseAppHosts,
  resolveLegacy,
  signedOutAddress,
  type AppHosts,
} from '../appHosts';
import { routePath } from '../routePath';
import { ROUTE_MAP } from '../routes';

const hosts: AppHosts = {
  root: 'x.com',
  agents: 'agents.x.com',
  data: 'data.x.com',
  analyst: 'analyst.x.com',
  admin: 'admin.x.com',
};

const hostOf = (area: string) => hosts[appOfArea(canonicalArea(area))] ?? hosts.root;

test('parseAppHosts rejects empty, bad JSON and a missing root', () => {
  expect(parseAppHosts(undefined)).toBeNull();
  expect(parseAppHosts('{')).toBeNull();
  expect(parseAppHosts('{"agents":"a.x.com"}')).toBeNull();
  expect(parseAppHosts(JSON.stringify(hosts))).toEqual(hosts);
});

test('prefix mode keeps today’s paths', () => {
  expect(hrefOf('agents', 'RUN', 'r 1', { hosts: null })).toEqual({
    href: '/agents/run/r%201',
    external: false,
  });
});

test('same host drops the area', () => {
  expect(hrefOf('agents', 'RUN', '1', { hosts, hostname: 'agents.x.com' })).toEqual({
    href: '/run/1',
    external: false,
  });
  expect(hrefOf('agents', undefined, undefined, { hosts, hostname: 'agents.x.com' })).toEqual({
    href: '/',
    external: false,
  });
});

test('other app host is absolute and carries the space', () => {
  expect(
    hrefOf('data', 'SOURCES', undefined, { hosts, hostname: 'agents.x.com', space: 'ds1' }),
  ).toEqual({ href: 'https://data.x.com/sources?space=ds1', external: true });
});

test('a query rides along on either host', () => {
  const query = { q: 'a b&c' };
  expect(
    hrefOf('analyst', 'ASK', undefined, { hosts, hostname: 'x.com', space: 's', query }).href,
  ).toBe('https://analyst.x.com/ask?space=s&q=a+b%26c');
  expect(hrefOf('analyst', 'ASK', undefined, { hosts, hostname: 'analyst.x.com', query })).toEqual({
    href: '/ask?q=a+b%26c',
    external: false,
  });
  expect(hrefOf('analyst', 'ASK', undefined, { hosts: null, query }).href).toBe(
    '/analyst/ask?q=a+b%26c',
  );
});

test('root areas go to the root host with their prefix', () => {
  expect(hrefOf('account', 'PROFILE', undefined, { hosts, hostname: 'agents.x.com' })).toEqual({
    href: 'https://x.com/account/profile',
    external: true,
  });
  expect(hrefOf('home', undefined, undefined, { hosts, hostname: 'x.com' })).toEqual({
    href: '/home',
    external: false,
  });
});

test('analysis is an alias of analyst', () => {
  expect(hrefOf('analysis', 'ASK', undefined, { hosts: null }).href).toBe('/analyst/ask');
});

test.each([
  ['/agents/run/7', 'x.com', { href: 'https://agents.x.com/run/7', external: true }],
  ['/analysis/alerts/3', 'x.com', { href: 'https://analyst.x.com/alerts/3', external: true }],
  ['/needs-you', 'x.com', { href: '/home?inbox=open', external: false }],
  ['/needs-you/proposal/9', 'x.com', { href: '/home/request/9', external: false }],
  ['/needs-you/approval/9', 'x.com', { href: '/home/request/9', external: false }],
  ['/needs-you/conflict/7', 'x.com', { href: '/home?request=7', external: false }],
  [
    '/needs-you/proposal/9',
    'agents.x.com',
    { href: 'https://x.com/home/request/9', external: true },
  ],
  ['/admin/access/policies/5', 'x.com', { href: 'https://admin.x.com/policies/5', external: true }],
  ['/admin/access/policies', 'x.com', { href: 'https://admin.x.com/policies', external: true }],
  ['/data/datasets/5', 'x.com', { href: 'https://data.x.com/table/5', external: true }],
  ['/agents/run/7', 'agents.x.com', { href: '/run/7', external: false }],
])('resolveLegacy(%s) on %s', (path, hostname, want) => {
  expect(resolveLegacy(path, { hosts, hostname })).toEqual(want);
});

test('resolveLegacy in prefix mode only renames aliases', () => {
  expect(resolveLegacy('/analysis/ask', { hosts: null })).toEqual({
    href: '/analyst/ask',
    external: false,
  });
  expect(resolveLegacy('/nope/x', { hosts: null })).toBeNull();
  expect(resolveLegacy('/admin/access/policies/5', { hosts: null })?.href).toBe(
    '/admin/policies/5',
  );
  expect(resolveLegacy('/data/datasets/5', { hosts: null })?.href).toBe('/data/table/5');
  expect(resolveLegacy('/agents/run/7/extra', { hosts: null })).toBeNull();
  expect(resolveLegacy('/needs-you', { hosts: null })?.href).toBe('/home?inbox=open');
  expect(resolveLegacy('/needs-you/proposal/p%201', { hosts: null })?.href).toBe(
    '/home/request/p%201',
  );
  expect(resolveLegacy('/needs-you/conflict/7', { hosts: null })?.href).toBe('/home?request=7');
  expect(resolveLegacy('/needs-you/other/7', { hosts: null })?.href).toBe('/home?inbox=open');
});

test("legacyTarget reads a link's query and names no page outside the app", () => {
  expect(legacyTarget('/home?inbox=open')).toEqual({
    area: 'home',
    page: undefined,
    id: undefined,
    query: { inbox: 'open' },
  });
  expect(legacyTarget('/needs-you/conflict/7?x=1')?.query).toEqual({ x: '1', request: '7' });
  for (const link of [
    'https://evil.example/data/source/1',
    '//evil.example/x',
    'javascript:alert(1)',
    '',
  ])
    expect(legacyTarget(link)).toBeNull();
});

describe('every route on its own host', () => {
  it('is the prefixed path minus the area', () => {
    const cases = Object.entries(ROUTE_MAP).flatMap(([area, pages]) =>
      Object.keys(pages)
        .filter((page) => page !== '_')
        .map((page) => [area, page] as const),
    );
    fc.assert(
      fc.property(fc.constantFrom(...cases), fc.string({ minLength: 1 }), ([area, page], id) => {
        const canonical = canonicalArea(area);
        const prefixed = routePath(canonical, page, id);
        const expected =
          appOfArea(canonical) === 'root' ? prefixed : prefixed.slice(`/${canonical}`.length);
        const got = hrefOf(area, page, id, { hosts, hostname: hostOf(area) });
        expect(got).toEqual({ href: expected, external: false });
      }),
    );
  });
});

test('resolveLegacy ignores prototype keys', () => {
  expect(resolveLegacy('/constructor/x', { hosts: null })).toBeNull();
});

test('resolveLegacy decodes the id once before hrefOf encodes it', () => {
  expect(resolveLegacy('/agents/run/r%201', { hosts: null })?.href).toBe('/agents/run/r%201');
});

test('appOfHost names the app a hostname serves', () => {
  expect(appOfHost('x.com', null)).toBeNull();
  expect(appOfHost('x.com', hosts)).toBe('root');
  expect(appOfHost('agents.x.com', hosts)).toBe('agents');
  expect(appOfHost('other.com', hosts)).toBeNull();
});

test('signing out lands on the root domain, or this origin without a host table', () => {
  expect(signedOutAddress()).toBe(window.location.origin);
  const config = window as Window & { __DATA_AGENT_CONFIG__?: Record<string, string> };
  config.__DATA_AGENT_CONFIG__ = { VITE_APP_HOSTS: JSON.stringify(hosts) };
  try {
    expect(signedOutAddress()).toBe('https://x.com');
  } finally {
    delete config.__DATA_AGENT_CONFIG__;
  }
});
