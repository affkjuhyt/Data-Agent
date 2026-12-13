/**
 * One alert by id. A2 has no GET /v1/alerts/{id}, so an alert is found in GET /v1/alerts, which
 * answers newest first in pages of at most 500 with a next_page_token.
 */
import fc from 'fast-check';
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

let total = 0;
const server = setupServer(
  http.get('*/v1/alerts', ({ request }) => {
    const url = new URL(request.url);
    const size = Math.min(Number(url.searchParams.get('page_size') ?? 50), 500);
    const start = Number(url.searchParams.get('page_token') ?? 0);
    // Newest first: alert total-1 is on the first page.
    const page = Array.from(
      { length: Math.max(0, Math.min(size, total - start)) },
      (_, i) => alert(total - 1 - start - i),
    );
    return HttpResponse.json({
      items: page,
      next_page_token: start + size < total ? String(start + size) : null,
    });
  }),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());

const sizes = fc.oneof(
  fc.constantFrom(1, 499, 500, 501, 1000, 1001),
  fc.integer({ min: 1, max: 1600 }),
);

describe('getAlert', () => {
  it('finds an alert however many newer ones there are', async () => {
    await fc.assert(
      fc.asyncProperty(
        sizes.chain((n) =>
          fc.tuple(fc.constant(n), fc.oneof(fc.constantFrom(0, n - 1), fc.nat(n - 1))),
        ),
        async ([n, k]) => {
          total = n;
          const found = await getAlert(`a-${k}`);
          expect(found.id).toBe(`a-${k}`);
        },
      ),
      { numRuns: 40 },
    );
  });

  it('regression: the 501st newest alert opens', async () => {
    total = 501;
    await expect(getAlert('a-0')).resolves.toMatchObject({ id: 'a-0' });
  });

  it('says an alert that is not there is not found', async () => {
    total = 3;
    await expect(getAlert('a-missing')).rejects.toMatchObject({ status: 404 });
  });
});
