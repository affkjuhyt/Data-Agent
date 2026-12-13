/**
 * Separation of duties on the rail: an org admin holds `admin` only, so the compliance, audit and
 * write-back screens are not offered, and their counters are not loaded (each would be a 403).
 */
import { renderHook, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { AREA_RAILS, doorLinksFor, railFor } from '../../constants';
import { useRailCounts } from './useRailCounts';

const ids = (groups: ReturnType<typeof railFor>) =>
  (groups ?? []).flatMap((g) => g.items.map((i) => i.id));

const called: string[] = [];
const empty = () => HttpResponse.json({ items: [], next_page_token: '' });
const server = setupServer(
  http.get('*/v1/*', ({ request }) => {
    called.push(new URL(request.url).pathname);
    return undefined;
  }),
  http.get('*/v1/dsr', empty),
  http.get('*/v1/admin/users', empty),
  http.get('*/v1/data-spaces', empty),
  http.get('*/v1/policies', () => HttpResponse.json([])),
  http.get('*/v1/access-requests', empty),
  http.get('*/v1/integrations', empty),
  http.get('*/v1/admin/integrations', empty),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'bypass' }));
afterEach(() => {
  server.resetHandlers();
  called.length = 0;
});
afterAll(() => server.close());

describe('rail capabilities', () => {
  it('hides Kiểm toán and Quyền riêng tư from an admin, and shows each to its own role', () => {
    expect(ids(railFor(AREA_RAILS.admin, ['admin']))).not.toContain('AUDIT');
    expect(ids(railFor(AREA_RAILS.admin, ['admin']))).not.toContain('PRIVACY');
    expect(ids(railFor(AREA_RAILS.admin, ['audit_read']))).toContain('AUDIT');
    expect(ids(railFor(AREA_RAILS.admin, ['compliance']))).toContain('PRIVACY');
  });

  it('offers a member the admin pages the API answers them, and not admin-only ones', () => {
    // GET /v1/admin/users and the system pages (models, integrations, health) are admin's;
    // Data Space, policies and access requests answer any member their own share.
    const member = ids(railFor(AREA_RAILS.admin, ['ask', 'steward']));
    expect(member).toEqual(expect.arrayContaining(['DATA_SPACES', 'POLICIES', 'ACCESS_REQUESTS']));
    expect(member).not.toContain('USERS');
    expect(member).not.toContain('SYSTEM');
    expect(ids(railFor(AREA_RAILS.admin, ['admin']))).toEqual(
      expect.arrayContaining(['USERS', 'SYSTEM']),
    );
  });

  it('leads a compliance officer to Mô hình AI for its routing log, and nowhere admin-only', () => {
    // GET /v1/admin/model-route-decisions is compliance's; the rest of Hệ thống is admin's.
    const held = ['compliance', 'audit_read'];
    expect(ids(railFor(AREA_RAILS.admin, held))).toContain('SYSTEM');
    const doors = doorLinksFor('admin', 'SYSTEM', held).map((link) => link.id);
    expect(doors).toEqual(['MODELS']);
    expect(doorLinksFor('admin', 'SYSTEM', ['admin']).map((link) => link.id)).toEqual([
      'MODELS',
      'INTEGRATIONS',
      'MONITORING',
    ]);
  });

  it('loads no user count for a member', async () => {
    const rail = railFor(AREA_RAILS.admin, ['ask']);
    const { result } = renderHook(() => useRailCounts('admin', rail));
    await waitFor(() => expect(result.current).toHaveProperty('DATA_SPACES'));
    expect(result.current).not.toHaveProperty('USERS');
  });

  it('keeps Ghi ngược under SQL and only when the viewer may write back', () => {
    expect(ids(railFor(AREA_RAILS.data, ['writeback']))).not.toContain('WRITEBACK');
    expect(doorLinksFor('data', 'SQL', ['admin']).map((link) => link.id)).not.toContain(
      'WRITEBACK',
    );
    expect(doorLinksFor('data', 'LINEAGE', ['writeback']).map((link) => link.id)).toContain(
      'WRITEBACK',
    );
  });

  it('loads no counter for an item the viewer does not see', async () => {
    const rail = railFor(AREA_RAILS.admin, ['admin']);
    const { result } = renderHook(() => useRailCounts('admin', rail));
    await waitFor(() => expect(result.current).toHaveProperty('USERS'));
    expect(called).not.toContain('/v1/dsr');
    expect(result.current).not.toHaveProperty('PRIVACY');
  });

  it('counts an item the viewer sees', async () => {
    const rail = railFor(AREA_RAILS.admin, ['admin', 'compliance']);
    const { result } = renderHook(() => useRailCounts('admin', rail));
    await waitFor(() => expect(result.current).toHaveProperty('PRIVACY', 0));
  });
});
