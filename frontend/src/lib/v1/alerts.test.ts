/**
 * One alert by id: GET /v1/alerts/{id}. The list is newest first in pages of at most 500; an
 * alert past its first page used to be searched for page by page, and now is read by its id.
 */
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { getAlert } from './alerts';

const alert = (n: number) => ({
  id: `a-${n}`,
  monitor_id: 'mon-1',
  fired_at: new Date(Date.UTC(2026, 0, 1) + n * 60_000).toISOString(),
  period_label: null,
  value: '2.3',
  threshold_value: '2',
  summary: `Cảnh báo ${n}`,
  skill_run_id: null,
  dedup_key: `a-${n}`,
  occurrences: 1,
  kind: 'threshold',
  status: 'closed',
  assigned_to: null,
  close_note: null,
  closed_at: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
});

const total = 501;
// No handler for GET /v1/alerts: onUnhandledRequest fails a read that pages through the list.
const server = setupServer(
  http.get('*/v1/alerts/:id', ({ params }) => {
    const n = Number(String(params.id).replace('a-', ''));
    return Number.isInteger(n) && n >= 0 && n < total
      ? HttpResponse.json(alert(n))
      : HttpResponse.json({ code: 'not_found' }, { status: 404 });
  }),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());

describe('getAlert', () => {
  it('regression: the 501st newest alert opens, by its id', async () => {
    await expect(getAlert('a-0')).resolves.toMatchObject({ id: 'a-0', title: 'Cảnh báo 0' });
  });

  it('says an alert that is not there is not found', async () => {
    await expect(getAlert('a-missing')).rejects.toMatchObject({ status: 404 });
  });
});
