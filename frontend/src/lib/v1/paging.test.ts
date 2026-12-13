/**
 * Lists that a screen counts and searches as whole are read to their last page. A1.4 caps
 * page_size at 500, so the api hands back a longer list in pages linked by next_page_token; a
 * page may even be empty and still carry a token (rows the caller may not see are skipped).
 * Each plan below is the size of every page the api answers, biased to the edges: 0, 1, 499,
 * 500 rows and an empty page with a token in the middle.
 */
import fc from 'fast-check';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { listCatalog } from './catalog';
import { listQualityRules } from './dataProducts';
import { getSource, listJobs, listSourceRows } from './sources';

const at = '2026-10-12T08:00:00Z';

const pageSize = fc.oneof(
  fc.constantFrom(0, 1, 499, 500),
  fc.integer({ min: 0, max: 500 }),
);
/** Page sizes of one list: every page but the last carries a token. */
const plan = fc.array(pageSize, { minLength: 1, maxLength: 4 });

/**
 * An msw resolver that answers the plan's pages in order, the n-th page's token being `p<n>`.
 * A page past 500 rows or an unknown token fails the test as the api would refuse it.
 */
function paged<T>(sizes: number[], make: (index: number) => T) {
  const starts = sizes.map((_, i) => sizes.slice(0, i).reduce((a, b) => a + b, 0));
  return ({ request }: { request: Request }) => {
    const query = new URL(request.url).searchParams;
    if (Number(query.get('page_size') ?? 50) > 500)
      return HttpResponse.json({ status: 422, code: 'invalid_request' }, { status: 422 });
    const token = query.get('page_token') ?? '';
    const page = token ? Number(token.slice(1)) : 0;
    if (Number.isNaN(page) || page >= sizes.length)
      return HttpResponse.json({ status: 400, code: 'invalid_request' }, { status: 400 });
    return HttpResponse.json({
      items: Array.from({ length: sizes[page] }, (_, i) => make(starts[page] + i)),
      next_page_token: page + 1 < sizes.length ? `p${page + 1}` : '',
    });
  };
}

const total = (sizes: number[]) => sizes.reduce((a, b) => a + b, 0);

const source = (i: number) => ({
  id: `s-${i}`,
  data_space_id: 'ds-1',
  name: `Nguồn ${i}`,
  kind: 'postgresql',
  mode: 'federated',
  status: 'active',
  status_reason: null,
  host: 'db',
  port: 5432,
  database_name: 'dw',
  conn_options: {},
  scan_schemas: [],
  created_at: at,
  updated_at: at,
});
const dataset = (i: number) => ({
  id: `d-${i}`,
  data_space_id: 'ds-1',
  source_id: 's-0',
  origin: 'source',
  schema_name: 'public',
  table_name: `t_${i}`,
  display_name: null,
  description: null,
  row_estimate: i,
});
const job = (i: number) => ({
  id: `j-${i}`,
  name: `Job ${i}`,
  source_id: 's-0',
  mode: 'cdc',
  source_object: `dbo.t_${i}`,
  status: 'active',
  paused_reason: null,
  lag_seconds: 5,
  last_run: null,
  dlq_pending: 0,
});
const empty = () => HttpResponse.json({ items: [], next_page_token: '' });

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const runs = { numRuns: 25 };

describe('lists read to their last page', () => {
  it('lists every source, however the api pages them', async () => {
    await fc.assert(
      fc.asyncProperty(plan, async (sizes) => {
        server.resetHandlers(
          http.get('*/v1/sources', paged(sizes, source)),
          http.get('*/v1/data-spaces', empty),
          http.get('*/v1/schema-drifts', empty),
          http.get('*/v1/jobs', empty),
        );
        const rows = (await listSourceRows()).items;
        expect(rows).toHaveLength(total(sizes));
        expect(new Set(rows.map((r) => r.id)).size).toBe(total(sizes));
      }),
      runs,
    );
  });

  it('lists every table of a source', async () => {
    await fc.assert(
      fc.asyncProperty(plan, async (sizes) => {
        server.resetHandlers(
          http.get('*/v1/sources/:id', () => HttpResponse.json(source(0))),
          http.get('*/v1/datasets', paged(sizes, dataset)),
          http.get('*/v1/data-spaces', empty),
          http.get('*/v1/schema-drifts', empty),
          http.get('*/v1/jobs', empty),
        );
        expect((await getSource('s-0')).tables).toHaveLength(total(sizes));
      }),
      runs,
    );
  });

  it('lists every job', async () => {
    await fc.assert(
      fc.asyncProperty(plan, async (sizes) => {
        server.resetHandlers(
          http.get('*/v1/jobs', paged(sizes, job)),
          http.get('*/v1/sources', empty),
          http.get('*/v1/job-runs', empty),
        );
        expect((await listJobs()).items).toHaveLength(total(sizes));
      }),
      runs,
    );
  });

  it('puts every table of the Data Space in the catalog', async () => {
    // One case at the edge: the 501st table is on the second page, behind an empty one.
    const sizes = [500, 0, 1];
    server.use(
      http.get('*/v1/datasets', paged(sizes, dataset)),
      http.get('*/v1/datasets/:id', () => HttpResponse.json({ columns: [] })),
      http.get('*/v1/documents', empty),
      http.get('*/v1/sources', empty),
      http.get('*/v1/forecast-ledger', empty),
      http.get('*/v1/formula-models', empty),
    );
    const assets = (await listCatalog()).items.filter((a) => a.kind === 'table');
    expect(assets).toHaveLength(501);
  });

  it('reads a rule’s week of results past the first page', async () => {
    await fc.assert(
      fc.asyncProperty(plan, async (sizes) => {
        const n = total(sizes);
        // The newest results come first; the one rule's only result is the very last row.
        const result = (i: number) => ({
          id: `r-${i}`,
          rule_id: i === n - 1 ? 'qr-old' : 'qr-busy',
          passed: true,
          severity: 'high',
          violations: 0,
          checked_at: new Date(Date.now() - 3_600_000).toISOString(),
        });
        server.resetHandlers(
          http.get('*/v1/quality-rules', () =>
            HttpResponse.json({
              items: ['qr-busy', 'qr-old'].map((id) => ({
                id,
                dataset_id: 'd-1',
                column_name: null,
                kind: 'not_null',
                params: {},
                severity: 'high',
                origin: 'user',
                status: 'active',
              })),
              next_page_token: '',
            }),
          ),
          http.get('*/v1/datasets', empty),
          http.get('*/v1/quality-results', paged(sizes, result)),
        );
        const old = (await listQualityRules()).items.find((r) => r.id === 'qr-old');
        expect(old?.current?.state ?? null).toBe(n > 0 ? 'pass' : null);
      }),
      runs,
    );
  });
});
