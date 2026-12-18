/**
 * Information architecture guards for the v3.1 navigation (Figma "Điều hướng v3.1").
 */
import fc from 'fast-check';
import type { AreaId } from '../components/shell/areas';
import { act, render, waitFor } from '@testing-library/react';
import { createMemoryHistory, RouterProvider } from '@tanstack/react-router';
import { createElement } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AREA_LANDING, AREA_RAILS, AREAS, firstPageOf, isRailPage, railItemOf } from '../constants';
import { ROUTE_MAP, screenOf, SINGLE_SCREEN } from '../routes';
import { AppStateProvider, landingFor, useAppState } from '../AppStateContext';
import { createAppRouter } from '../router';

vi.mock('../lib/AuthProvider', () => ({ useAuth: () => ({ user: null, me: null }) }));

describe('navigation', () => {
  it('shows the areas in order, with Cài đặt only behind the avatar', () => {
    expect(AREAS.filter((a) => !a.hidden).map((a) => a.label)).toEqual([
      'Trang chủ',
      'Agents',
      'Phân tích',
      'Dữ liệu',
      'Quản trị',
    ]);
    expect(AREAS.filter((a) => a.hidden).map((a) => a.id)).toEqual(['account']);
  });

  it('no route or rail entry names needs-you', () => {
    expect(Object.keys(ROUTE_MAP)).not.toContain('needs-you');
    expect(AREAS.map((a) => a.id)).not.toContain('needs-you');
    expect(Object.keys(AREA_RAILS)).not.toContain('needs-you');
  });

  it('routes every landing and every rail item to a real screen', () => {
    for (const area of AREAS) {
      if (AREA_LANDING.has(area.id))
        expect(ROUTE_MAP[area.id]?.[SINGLE_SCREEN], area.id).toBeDefined();
      for (const item of (AREA_RAILS[area.id] ?? []).flatMap((g) => g.items)) {
        expect(ROUTE_MAP[area.id]?.[item.id], `${area.id}/${item.id}`).toBeDefined();
      }
    }
  });

  it('draws the rail on rail pages only', () => {
    expect(isRailPage('analyst', undefined)).toBe(false);
    expect(isRailPage('analyst', 'ASK')).toBe(true);
    // A detail page draws its parent's rail: Tạo agent sits under Đội agent, as in Figma.
    expect(isRailPage('agents', 'BUILDER')).toBe(true);
    expect(isRailPage('analyst', 'REPORT')).toBe(true);
    expect(isRailPage('agents', 'UNKNOWN')).toBe(false);
  });

  it('keeps no rail item of the old Settings screens', () => {
    const adminIds = (AREA_RAILS.admin ?? []).flatMap((g) => g.items.map((i) => i.id));
    for (const old of [
      'IAM',
      'AUTH',
      'SECRETS',
      'SECURITY',
      'AI_PROVIDERS',
      'INFRASTRUCTURE',
      'STORAGE',
      'BILLING',
      'API',
      'ADVANCED',
    ]) {
      expect(adminIds).not.toContain(old);
    }
  });

  it('lands everyone on Hỏi', () => {
    expect(landingFor()).toEqual({ module: 'analyst', sub: 'ASK' });
  });

  it('opens each app on its first sidebar page and Trang chủ on its landing', () => {
    expect(firstPageOf('agents')).toBe('TEAM');
    expect(firstPageOf('analyst')).toBe('ASK');
    expect(firstPageOf('home')).toBeUndefined();
    expect(firstPageOf('account')).toBe('PROFILE');
  });

  it('lists the sections of Dữ liệu and keeps Quản trị as it was', () => {
    const ids = (area: 'data' | 'admin') =>
      (AREA_RAILS[area] ?? []).flatMap((group) => group.items.map((item) => item.id));
    expect((AREA_RAILS.data ?? []).map((group) => group.label)).toEqual([
      'Nguồn',
      'Tài liệu',
      'Ngữ nghĩa',
      'Chuẩn bị',
      'Kỳ chốt',
    ]);
    expect(ids('data')).toContain('ENTITIES');
    expect(ids('admin')).toEqual([
      'USERS',
      'DATA_SPACES',
      'POLICIES',
      'ACCESS_REQUESTS',
      'SYSTEM',
      'AUDIT',
      'PRIVACY',
    ]);
    expect(ROUTE_MAP.admin?.SYSTEM).toBeDefined();
    expect(ROUTE_MAP.analyst?.DASHBOARD).toBeDefined();
  });

  it('keeps a page that left the rail under its door', () => {
    expect(railItemOf('data', 'DRIFT')).toBe('SOURCES');
    expect(railItemOf('data', 'PIPELINE')).toBe('PIPELINES');
    expect(railItemOf('data', 'CATALOG')).toBe('METRIC_CATALOG');
    expect(railItemOf('data', 'DOC_VALIDITY')).toBe('COLLECTIONS');
    expect(railItemOf('data', 'COMPARE')).toBe('PERIOD');
    expect(railItemOf('admin', 'MODELS')).toBe('SYSTEM');
    expect(isRailPage('data', 'LINEAGE')).toBe(true);
    expect(ROUTE_MAP.data?.LINEAGE).toBeDefined();
  });
});

describe('screenOf', () => {
  it('opens every route of the map and nothing else', () => {
    // An unknown page used to fall back to the area's landing, so /data/foo or an old bookmark
    // (/analyst/vault) silently showed Dữ liệu or Phân tích as if the link had worked.
    const areas = Object.keys(ROUTE_MAP) as AreaId[];
    fc.assert(
      fc.property(fc.constantFrom(...areas), fc.string({ minLength: 1 }), (area, page) => {
        expect(screenOf(area, page) !== undefined).toBe(Object.hasOwn(ROUTE_MAP[area], page));
      }),
    );
    for (const area of areas)
      for (const page of Object.keys(ROUTE_MAP[area])) expect(screenOf(area, page)).toBeDefined();
    expect(screenOf('data', 'FOO')).toBeUndefined();
    expect(screenOf('analyst', 'VAULT')).toBeUndefined();
  });
});

describe('navigate across app hosts', () => {
  const hosts = {
    root: 'x.com',
    agents: 'agents.x.com',
    data: 'data.x.com',
    analyst: 'analyst.x.com',
    admin: 'admin.x.com',
  };
  type Config = { __DATA_AGENT_CONFIG__?: Record<string, string> };

  afterEach(() => {
    vi.unstubAllGlobals();
    delete (window as Window & Config).__DATA_AGENT_CONFIG__;
  });

  function onAgentsHost() {
    (window as Window & Config).__DATA_AGENT_CONFIG__ = { VITE_APP_HOSTS: JSON.stringify(hosts) };
    const assign = vi.fn();
    vi.stubGlobal('location', { ...window.location, hostname: 'agents.x.com', search: '', assign });
    const state: { current?: ReturnType<typeof useAppState> } = {};
    const Probe = () => {
      state.current = useAppState();
      return null;
    };
    const router = createAppRouter({
      history: createMemoryHistory({ initialEntries: ['/team'] }),
      layout: () => createElement(AppStateProvider, null, createElement(Probe)),
      hosts,
      hostname: 'agents.x.com',
    });
    render(createElement(RouterProvider, { router }));
    return { assign, router, state };
  }

  it('opens another app on its host with the Data Space, outside the router', async () => {
    const { assign, router, state } = onAgentsHost();
    await waitFor(() => expect(state.current).toBeDefined());
    act(() => state.current!.setDataSpace({ id: 'ds1', name: 'AW' }));
    const before = router.history.length;
    act(() => state.current!.navigate('data', 'SOURCES'));
    expect(assign).toHaveBeenCalledWith('https://data.x.com/sources?space=ds1');
    expect(router.history.length).toBe(before);
  });

  it('carries a query to another app with the Data Space', async () => {
    const { assign, state } = onAgentsHost();
    await waitFor(() => expect(state.current).toBeDefined());
    act(() => state.current!.setDataSpace({ id: 'ds1', name: 'AW' }));
    act(() => state.current!.navigate('analyst', 'ASK', undefined, { query: { q: 'a b' } }));
    expect(assign).toHaveBeenCalledWith('https://analyst.x.com/ask?space=ds1&q=a+b');
  });

  it('carries a query to a page of its own app', async () => {
    const { router, state } = onAgentsHost();
    await waitFor(() => expect(router.history.location.pathname).toBe('/team'));
    act(() => state.current!.navigate('agents', 'RUNS', undefined, { query: { q: 'a b' } }));
    await waitFor(() => expect(router.history.location.pathname).toBe('/runs'));
    expect(new URLSearchParams(router.history.location.search).get('q')).toBe('a b');
  });

  it('carries Toàn tổ chức to another app', async () => {
    const { assign, state } = onAgentsHost();
    await waitFor(() => expect(state.current).toBeDefined());
    act(() => state.current!.setDataSpace(null));
    act(() => state.current!.navigate('data', 'SOURCES'));
    expect(assign).toHaveBeenCalledWith('https://data.x.com/sources?space=__organisation__');
  });

  it('keeps navigate the same function when the Data Space changes', async () => {
    const { state } = onAgentsHost();
    await waitFor(() => expect(state.current).toBeDefined());
    const before = state.current!.navigate;
    act(() => state.current!.setDataSpace({ id: 'ds1', name: 'AW' }));
    expect(state.current!.navigate).toBe(before);
  });

  it('stays in the router for a page of its own app', async () => {
    const { assign, router, state } = onAgentsHost();
    await waitFor(() => expect(router.history.location.pathname).toBe('/team'));
    act(() => state.current!.navigate('agents', 'RUNS'));
    await waitFor(() => expect(router.history.location.pathname).toBe('/runs'));
    expect(assign).not.toHaveBeenCalled();
  });
});
