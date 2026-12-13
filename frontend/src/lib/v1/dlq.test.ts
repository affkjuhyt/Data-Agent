/**
 * Bản ghi lỗi against DlqRecordView as the api sends it: the totals are the jobs' dlq_pending,
 * not one page of records, records already queued for reload are not offered, and a bulk reload
 * or discard is one POST per job whose counts are the api's: what it did, what needed nothing,
 * what it refused and why. A job whose call fails does not hide what the others did.
 */
import fc from 'fast-check';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import {
  discardErrorGroups,
  listErrorGroups,
  reloadErrorGroups,
  type ErrorRecordGroup,
} from './sources';

const record = (i: number, kind = 'missing_key') => ({
  id: `r-${i}`,
  job_id: 'j-1',
  job_run_id: 'run-1',
  payload_ref: `dlq/r-${i}.json`,
  error_kind: kind,
  error: kind === 'missing_key' ? 'Thiếu customer_id' : 'Ngày ngoài khoảng',
  replay_count: 0,
  status: 'pending',
  discard_reason: null,
  expires_at: '2026-12-31T00:00:00Z',
  created_at: `2026-11-01T00:00:${String(i % 60).padStart(2, '0')}Z`,
});

const problem = (status: number, detail: string) =>
  HttpResponse.json(
    { status, code: 'invalid_state', detail },
    { status, headers: { 'Content-Type': 'application/problem+json' } },
  );

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const group = (ids: string[]): ErrorRecordGroup =>
  ({
    id: 'j-1|missing_key',
    cause: 'Thiếu customer_id',
    job_id: 'j-1',
    table_name: 'dbo.T',
    count: ids.length,
    retention_days: 30,
    batch_at: '2026-11-01T00:00:00Z',
    target_table: 'dbo.T',
    record_ids: ids,
  }) as ErrorRecordGroup;

describe('the DLQ as the api pages it', () => {
  it('counts the pending records from dlq_pending and reads every page of them', async () => {
    const sizes = [500, 500, 200];
    server.use(
      http.get('*/v1/jobs', () =>
        HttpResponse.json({
          items: [
            {
              id: 'j-1',
              name: 'Nạp thẻ',
              source_object: 'dbo.T',
              status: 'active',
              dlq_pending: 12_000,
              dlq_retention_days: 30,
            },
          ],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/jobs/:id/dlq', ({ request }) => {
        const token = new URL(request.url).searchParams.get('page_token') ?? '';
        const page = token ? Number(token.slice(1)) : 0;
        const start = sizes.slice(0, page).reduce((a, b) => a + b, 0);
        return HttpResponse.json({
          items: Array.from({ length: sizes[page] }, (_, i) => record(start + i)),
          next_page_token: page + 1 < sizes.length ? `p${page + 1}` : '',
        });
      }),
    );
    const list = await listErrorGroups();
    expect(list.pending).toBe(12_000);
    expect(list.items).toHaveLength(1);
    expect(list.items[0].count).toBe(1200);
    expect(list.items[0].record_ids).toHaveLength(1200);
  });

  it('asks only for the records whose reload is not already on its way', async () => {
    const asked: (string | null)[] = [];
    server.use(
      http.get('*/v1/jobs', () =>
        HttpResponse.json({
          items: [{ id: 'j-1', source_object: 'dbo.T', status: 'active', dlq_pending: 2 }],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/jobs/:id/dlq', ({ request }) => {
        asked.push(new URL(request.url).searchParams.get('replay_queued'));
        return HttpResponse.json({ items: [record(0)], next_page_token: '' });
      }),
    );
    const list = await listErrorGroups();
    expect(asked).toEqual(['false']);
    expect(list.items[0].record_ids).toEqual(['r-0']);
  });

  it('posts each job once with its records and sums what the api answered', async () => {
    type Outcome = 'queued' | 'skipped' | 'invalid_state' | 'not_found';
    await fc.assert(
      fc.asyncProperty(
        fc.array(
          fc.record({
            job: fc.constantFrom('j-1', 'j-2', 'j-3'),
            outcomes: fc.array(
              fc.constantFrom<Outcome>('queued', 'skipped', 'invalid_state', 'not_found'),
              {
                minLength: 1,
                maxLength: 12,
              },
            ),
          }),
          { minLength: 1, maxLength: 5 },
        ),
        async (spec) => {
          const outcome = new Map<string, Outcome>();
          const groups = spec.map(({ job, outcomes }, g) => {
            const ids = outcomes.map((o, i) => {
              outcome.set(`${job}-g${g}-r${i}`, o);
              return `${job}-g${g}-r${i}`;
            });
            return { ...group(ids), id: `${job}|g${g}`, job_id: job };
          });
          const posts: { job: string; ids: string[] }[] = [];
          server.resetHandlers(
            http.post('*/v1/jobs/:id/dlq\\:replay', async ({ params, request }) => {
              const { record_ids } = (await request.json()) as { record_ids: string[] };
              posts.push({ job: String(params.id), ids: record_ids });
              const of = (o: Outcome) => record_ids.filter((id) => outcome.get(id) === o);
              const refused = (['invalid_state', 'not_found'] as const)
                .filter((code) => of(code).length > 0)
                .map((code) => ({ code, detail: `${code}.`, record_ids: of(code) }));
              return HttpResponse.json(
                {
                  id: params.id,
                  status: 'pending',
                  poll_after_ms: 2000,
                  queued: of('queued').length,
                  skipped: of('skipped').length,
                  refused,
                },
                { status: 202 },
              );
            }),
          );
          const done = await reloadErrorGroups(groups);
          // One call per job, carrying exactly that job's records.
          const jobs = [...new Set(spec.map((s) => s.job))];
          expect(posts.map((p) => p.job).sort()).toEqual([...jobs].sort());
          for (const post of posts)
            expect([...post.ids].sort()).toEqual(
              groups
                .filter((g) => g.job_id === post.job)
                .flatMap((g) => g.record_ids ?? [])
                .sort(),
            );
          const count = (o: Outcome) => [...outcome.values()].filter((v) => v === o).length;
          expect(done.done).toBe(count('queued'));
          expect(done.skipped).toBe(count('skipped'));
          for (const code of ['invalid_state', 'not_found'] as const)
            expect(done.refused.find((r) => r.code === code)?.count ?? 0).toBe(count(code));
        },
      ),
      { numRuns: 40 },
    );
  });

  it("counts a failed job's records as refused with its error, and rejects only when all fail", async () => {
    server.use(
      http.post('*/v1/jobs/:id/dlq\\:discard', ({ params }) =>
        params.id === 'j-2'
          ? problem(404, 'Ingestion job not found.')
          : HttpResponse.json({ discarded: 2, skipped: 1, refused: [] }),
      ),
    );
    const done = await discardErrorGroups(
      [
        { ...group(['r-0', 'r-1', 'r-2']), job_id: 'j-1' },
        { ...group(['r-3', 'r-4']), id: 'j-2|missing_key', job_id: 'j-2' },
      ],
      'Giao dịch thử',
    );
    expect(done).toEqual({
      done: 2,
      skipped: 1,
      refused: [{ code: 'invalid_state', detail: 'Ingestion job not found.', count: 2 }],
    });
    await expect(
      discardErrorGroups([{ ...group(['r-3']), job_id: 'j-2' }], 'Giao dịch thử'),
    ).rejects.toMatchObject({ status: 404 });
  });

  it('sends the reason with the records to discard', async () => {
    let sent: unknown;
    server.use(
      http.post('*/v1/jobs/:id/dlq\\:discard', async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({ discarded: 3, skipped: 0, refused: [] });
      }),
    );
    await discardErrorGroups([group(['r-0', 'r-1', 'r-2'])], 'Giao dịch thử');
    expect(sent).toEqual({ record_ids: ['r-0', 'r-1', 'r-2'], reason: 'Giao dịch thử' });
  });
});
