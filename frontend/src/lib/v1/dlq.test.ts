/**
 * Bản ghi lỗi against DlqRecordView as the api sends it: the totals are the jobs' dlq_pending,
 * not one page of records, and a bulk reload or discard is one POST per record whose outcome is
 * counted record by record: a partial failure says how many went through instead of hiding them
 * behind the first error.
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

  it('counts each record of a bulk reload as queued or failed, posting each once', async () => {
    await fc.assert(
      fc.asyncProperty(
        fc.array(fc.oneof(fc.constant(true), fc.constant(false)), { minLength: 1, maxLength: 40 }),
        async (outcomes) => {
          const posted: string[] = [];
          server.resetHandlers(
            http.post('*/v1/dlq/:id', ({ params }) => {
              const id = String(params.id).replace(/:replay$/, '');
              posted.push(id);
              return outcomes[Number(id.slice(2))]
                ? HttpResponse.json({ id, status: 'pending', poll_after_ms: 1000 }, { status: 202 })
                : problem(409, 'The record is locked after three failed replays.');
            }),
          );
          const ids = outcomes.map((_, i) => `r-${i}`);
          const ok = outcomes.filter(Boolean).length;
          const run = reloadErrorGroups([group(ids)]);
          if (ok === 0) {
            await expect(run).rejects.toMatchObject({ status: 409 });
          } else {
            const done = await run;
            expect(done.reloaded).toBe(ok);
            expect(done.failed).toBe(outcomes.length - ok);
            expect(done.error ?? null).toBe(
              ok < outcomes.length ? 'The record is locked after three failed replays.' : null,
            );
          }
          expect([...posted].sort()).toEqual([...ids].sort());
        },
      ),
      { numRuns: 40 },
    );
  });

  it('counts a bulk discard the same way', async () => {
    server.use(
      http.post('*/v1/dlq/:id', ({ params }) =>
        String(params.id).startsWith('r-1')
          ? problem(422, 'Bỏ quá 1% lần chạy cần chủ Data Space duyệt.')
          : HttpResponse.json({}),
      ),
    );
    const done = await discardErrorGroups([group(['r-0', 'r-1', 'r-2'])], 'Giao dịch thử');
    expect(done).toEqual({
      discarded: 2,
      failed: 1,
      error: 'Bỏ quá 1% lần chạy cần chủ Data Space duyệt.',
    });
  });
});
