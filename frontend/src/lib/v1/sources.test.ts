/**
 * Sources as the api sends them (catalog SourceView, DatasetView): the list rows derive what the
 * PROPOSAL fields would say, a source's detail is GET /sources/{id} plus its datasets, the connect form is
 * sent as SourceCreate and the connection test is read back from the source after the 202.
 */
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import {
  createSource,
  getColumnStats,
  durationSeconds,
  getSource,
  listJobs,
  listSourceDrifts,
  listSourceRows,
  previewTable,
  testSource,
} from './sources';

const at = '2026-10-12T08:00:00Z';
const source = (extra: object = {}) => ({
  id: 's-1',
  data_space_id: 'ds-1',
  name: 'Core banking',
  kind: 'oracle',
  mode: 'federated',
  status: 'active',
  status_reason: null,
  authority_level: 'level_1',
  conn_options: {},
  connector_icon: null,
  host: 'core-db.noibo',
  port: 1521,
  database_name: 'CORE',
  db_version: null,
  freshness_sla: null,
  max_concurrency: 4,
  query_timeout_s: 60,
  profile_cron: null,
  scan_cron: null,
  scan_schemas: [],
  scan_window: null,
  work_calendar_id: null,
  last_checked_at: at,
  created_at: at,
  updated_at: at,
  ...extra,
});

let rows = [source()];
const server = setupServer(
  http.get('*/v1/sources', () => HttpResponse.json({ items: rows, next_page_token: '' })),
  http.get('*/v1/sources/:id', ({ params }) => {
    const row = rows.find((r) => r.id === params.id);
    return row
      ? HttpResponse.json(row)
      : HttpResponse.json(
          { status: 404, code: 'not_found', detail: 'Không tìm thấy nguồn.' },
          { status: 404, headers: { 'Content-Type': 'application/problem+json' } },
        );
  }),
  http.get('*/v1/schema-drifts', () => HttpResponse.json({ items: [], next_page_token: '' })),
  http.get('*/v1/jobs', () => HttpResponse.json({ items: [], next_page_token: '' })),
  http.get('*/v1/job-runs', () => HttpResponse.json({ items: [], next_page_token: '' })),
  http.get('*/v1/data-spaces', () =>
    HttpResponse.json({ items: [{ id: 'ds-1', name: 'Rủi ro tín dụng' }], next_page_token: '' }),
  ),
  http.get('*/v1/datasets', ({ request }) =>
    HttpResponse.json({
      items:
        new URL(request.url).searchParams.get('source_id') === 's-1'
          ? [
              {
                id: 'd-1',
                schema_name: 'CORE',
                table_name: 'LOAN',
                description: 'Khoản vay',
                row_estimate: 1200,
                display_name: null,
              },
            ]
          : [],
      next_page_token: '',
    }),
  ),
  http.get('*/v1/datasets/:id', ({ params }) =>
    params.id === 'd-1'
      ? HttpResponse.json({
          id: 'd-1',
          data_space_id: 'ds-1',
          source_id: 's-1',
          origin: 'source',
          schema_name: 'CORE',
          table_name: 'LOAN',
          display_name: 'Loan',
          row_estimate: 1200,
          columns: [
            {
              id: 'c-1',
              name: 'balance',
              data_type: 'NUMBER',
              normalized_type: 'number',
              profile: {
                sample_rows: 1200,
                null_ratio: '0.1',
                distinct_est: 900,
                min_value: '10',
                max_value: '1000',
                top_values: [{ value: '100', count: 4 }],
                created_at: at,
              },
            },
          ],
        })
      : undefined,
  ),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  rows = [source()];
});
afterAll(() => server.close());

describe('sources from the api', () => {
  it('derives the connector, endpoint, status and Data Space of a row', async () => {
    rows = [source({ status: 'needs_fix', status_reason: 'Mật khẩu hết hạn' })];
    const [row] = (await listSourceRows()).items;
    expect(row).toMatchObject({
      connector: 'oracle',
      connector_label: 'Oracle',
      endpoint: 'core-db.noibo:1521/CORE',
      status_label: 'Cần sửa, Mật khẩu hết hạn',
      schema_drift: false,
      data_spaces: [{ id: 'ds-1', name: 'Rủi ro tín dụng' }],
    });
  });

  it('says why a source waits for a test, and nothing of why an active one passed', async () => {
    rows = [
      source({ status: 'draft', status_reason: 'restored' }),
      source({ id: 's-2', status: 'active', status_reason: 'Kết nối được, tài khoản chỉ đọc.' }),
    ];
    const labels = (await listSourceRows()).items.map((row) => row.status_label);
    expect(labels).toEqual(['Nháp, vừa khôi phục, cần kiểm tra lại', 'Đang hoạt động']);
  });

  it('reads a source as its row and the datasets read from it', async () => {
    const detail = await getSource('s-1');
    expect(detail.name).toBe('Core banking');
    expect(detail.tables).toEqual([
      {
        id: 'd-1',
        name: 'CORE.LOAN',
        description: 'Khoản vay',
        description_suggested: false,
        row_count: 1200,
        column_count: null,
        refreshed_at: null,
        enabled: true,
      },
    ]);
    await expect(getSource('s-missing')).rejects.toMatchObject({ status: 404 });
  });

  it('sends the connect form as SourceCreate', async () => {
    let body: Record<string, unknown> = {};
    server.use(
      http.post('*/v1/sources', async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(source({ id: 's-2', status: 'draft', kind: 'rest_api' }), {
          status: 201,
        });
      }),
    );
    await createSource({
      name: 'Core banking',
      connector: 'rest',
      mode: 'ingest',
      config: {
        host: 'api.noibo',
        port: 443,
        database: '',
        username: 'agent_ro',
        password: '',
      },
    });
    expect(body).toEqual({
      name: 'Core banking',
      kind: 'rest_api',
      mode: 'ingest',
      host: 'api.noibo',
      port: 443,
      database_name: null,
      credentials: { username: 'agent_ro', password: '' },
    });
  });

  it('says a taken name in words, not as a bare conflict', async () => {
    server.use(
      http.post('*/v1/sources', () =>
        HttpResponse.json({ code: 'conflict', detail: 'Conflict' }, { status: 409 }),
      ),
    );
    await expect(
      createSource({
        name: 'test-mysql',
        connector: 'mysql',
        mode: 'federated',
        config: { host: 'h', port: 3306, database: 'shop', username: 'ro', password: 'pw' },
      }),
    ).rejects.toThrow('Đã có nguồn tên "test-mysql"');
  });

  it('reads the connection test back from the source once the worker wrote it', async () => {
    rows = [source({ status: 'testing' })];
    server.use(
      http.post('*/v1/sources/:action', () => {
        // The worker finishes while the client waits.
        setTimeout(
          () => (rows = [source({ status: 'needs_fix', status_reason: 'Sai mật khẩu' })]),
          5,
        );
        return HttpResponse.json(
          { id: 's-1', status: 'testing', poll_after_ms: 10 },
          { status: 202 },
        );
      }),
    );
    const test = await testSource('s-1');
    expect(test.checks).toEqual([
      { key: 'login', title: 'Kết nối tới nguồn', ok: false, detail: 'Sai mật khẩu' },
    ]);
    expect(test.tables).toEqual([]);
  });

  it('leaves the crawl sources’ drifts out of the connected sources’ list', async () => {
    server.use(
      http.get('*/v1/schema-drifts', () =>
        HttpResponse.json({
          items: [{ id: 'd-1', source_id: 'cs-1', drift_kind: 'structural', severity: 'major' }],
          next_page_token: '',
        }),
      ),
    );
    expect((await listSourceDrifts()).items).toEqual([]);
  });

  it('asks for each source’s drifts by source_id, the filter the api has', async () => {
    const asked: URLSearchParams[] = [];
    server.use(
      http.get('*/v1/schema-drifts', ({ request }) => {
        asked.push(new URL(request.url).searchParams);
        return HttpResponse.json({ items: [], next_page_token: '' });
      }),
    );
    await listSourceDrifts();
    expect(asked.map((q) => q.get('source_id'))).toEqual(rows.map((r) => r.id));
    expect(asked.some((q) => q.has('origin'))).toBe(false);
  });

  it('reads a table preview through the canonical query run', async () => {
    const run = {
      id: 'qr-1',
      data_space_id: 'ds-1',
      caller_kind: 'ad_hoc',
      caller_id: 'u-1',
      principal_id: 'u-1',
      source_id: 's-1',
      route: 'live',
      period_close_id: null,
      policies_applied: [],
      metric_version_ids: [],
      as_of: null,
      row_count: 1,
      result_hash: null,
      duration_ms: 12,
      status: 'succeeded',
      error: null,
      started_at: at,
    };
    server.use(
      http.post('*/v1/query-runs', () => HttpResponse.json(run, { status: 202 })),
      http.get('*/v1/query-runs/:id', () => HttpResponse.json(run)),
      http.get('*/v1/query-runs/:id/rows', () =>
        HttpResponse.json({
          columns: [{ name: 'balance', type: 'number' }],
          items: [[100]],
          next_page_token: '',
          truncated: false,
          expires_at: at,
        }),
      ),
    );
    // With a filter, the run counts the matching rows.
    await expect(
      previewTable('d-1', [{ column: 'balance', op: 'gte', value: '0' }]),
    ).resolves.toMatchObject({
      name: 'Loan',
      matched_rows: 1,
      matched_capped: false,
      rows: [[100]],
    });
    // A run that read its whole limit says "at least": its row_count is what it returned.
    run.row_count = 50;
    await expect(
      previewTable('d-1', [{ column: 'balance', op: 'gte', value: '0' }]),
    ).resolves.toMatchObject({ matched_rows: 50, matched_capped: true });
  });

  it('derives column statistics from the dataset profile when the stats route is absent', async () => {
    server.use(
      http.get('*/v1/datasets/:id/columns/:column', () =>
        HttpResponse.json(
          { status: 404, code: 'not_found', detail: 'Not served.' },
          { status: 404 },
        ),
      ),
    );
    await expect(getColumnStats('d-1', 'balance')).resolves.toMatchObject({
      name: 'balance',
      distinct: 900,
      min: '10',
      max: '1000',
    });
  });

  it('reads a job in the api vocabulary: failing and drifted are errors, late is lag past the SLA', async () => {
    const now = new Date().toISOString();
    const job = (extra: object) => ({
      id: 'j',
      name: 'Core',
      mode: 'cdc',
      source_object: 'dbo.T',
      status: 'active',
      paused_reason: null,
      lag_seconds: 30,
      freshness_sla: 'PT1H',
      last_run: { status: 'succeeded', rows_written: 12, started_at: now },
      ...extra,
    });
    server.use(
      http.get('*/v1/jobs', () =>
        HttpResponse.json({
          items: [
            job({ id: 'ok' }),
            job({
              id: 'failing',
              status: 'failing',
              last_run: { status: 'failed', started_at: now },
            }),
            job({
              id: 'drift',
              status: 'schema_drift',
              last_run: { status: 'schema_drift', started_at: now },
            }),
            job({ id: 'late', lag_seconds: 7200 }),
            job({ id: 'running', last_run: { status: 'running', started_at: now } }),
            job({ id: 'draft', status: 'draft', last_run: null }),
            job({
              id: 'old',
              last_run: {
                status: 'succeeded',
                rows_written: 9,
                started_at: '2020-01-01T00:00:00Z',
              },
            }),
          ],
          next_page_token: '',
        }),
      ),
    );
    // Without its runs a job draws no strip and counts its last run's rows, if of today.
    server.use(http.get('*/v1/job-runs', () => HttpResponse.error()));
    const byId = Object.fromEntries((await listJobs()).items.map((j) => [j.id, j]));
    expect(byId.ok).toMatchObject({ status: 'on_time', late: false, rows_today: 12, hours: null });
    expect(byId.failing).toMatchObject({ status: 'error', late: true });
    expect(byId.drift).toMatchObject({ status: 'error', status_reason: 'cấu trúc nguồn thay đổi' });
    expect(byId.late).toMatchObject({ status: 'on_time', late: true });
    expect(byId.running.status).toBe('running');
    expect(byId.draft.status).toBe('draft');
    expect(byId.old.rows_today).toBe(0);
  });

  it('reads a job of a gone source as stopped, and a failed last run as an error with its cause', async () => {
    const job = (extra: object) => ({
      name: 'customers',
      mode: 'incremental',
      source_object: 'shop.customers',
      source_name: 'demo-shop',
      source_state: 'in_use',
      status: 'active',
      paused_reason: null,
      last_run: { status: 'failed', failure_kind: 'config', error: 'no such table' },
      ...extra,
    });
    server.use(
      http.get('*/v1/jobs', () =>
        HttpResponse.json({
          items: [
            job({ id: 'deleted', source_state: 'deleted' }),
            job({ id: 'archived', source_state: 'archived', status: 'paused', paused_reason: 'x' }),
            job({ id: 'failed' }),
            job({
              id: 'retried',
              last_run: { status: 'failed', failure_kind: 'transient' },
              retry_at: '2026-12-21T09:05:00',
            }),
          ],
          next_page_token: '',
        }),
      ),
    );
    const byId = Object.fromEntries((await listJobs()).items.map((j) => [j.id, j]));
    expect(byId.deleted).toMatchObject({
      status: 'stopped',
      status_reason: 'nguồn đã xoá',
      source_name: 'demo-shop',
      late: false,
    });
    expect(byId.archived).toMatchObject({
      status: 'stopped',
      status_reason: 'nguồn đã lưu trữ',
    });
    expect(byId.failed).toMatchObject({
      status: 'error',
      status_reason: 'cấu hình cần sửa',
      error: 'no such table',
    });
    expect(byId.retried.status_reason).toBe('nguồn không phản hồi, thử lại lúc 09:05');
  });

  it('draws the 24-hour strip and today rows from the job runs, and names the source', async () => {
    const hoursAgo = (h: number) => new Date(Date.now() - h * 3_600_000).toISOString();
    server.use(
      http.get('*/v1/jobs', () =>
        HttpResponse.json({
          items: [
            {
              id: 'j-1',
              name: 'Nạp khoản vay',
              source_id: 's-1',
              mode: 'cdc',
              source_object: 'dbo.T',
              status: 'active',
              paused_reason: null,
              lag_seconds: 5,
              last_run: { status: 'succeeded', rows_written: 7, started_at: hoursAgo(0.1) },
            },
          ],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/job-runs', () =>
        HttpResponse.json({
          items: [
            { job_id: 'j-1', status: 'succeeded', started_at: hoursAgo(0.1), rows_written: 7 },
            { job_id: 'j-1', status: 'failed', started_at: hoursAgo(2.5), rows_written: 0 },
            { job_id: 'j-1', status: 'succeeded', started_at: hoursAgo(2.6), rows_written: 0 },
            { job_id: 'other', status: 'failed', started_at: hoursAgo(1.5), rows_written: 99 },
          ],
          next_page_token: '',
        }),
      ),
    );
    const [job] = (await listJobs()).items;
    expect(job.source_name).toBe('Core banking');
    expect(job.hours).toHaveLength(24);
    expect(job.hours!.at(-1)).toBe('ok');
    expect(job.hours!.at(-2)).toBe('none');
    expect(job.hours!.at(-3)).toBe('error');
    expect(job.hours!.filter((h) => h !== 'none')).toHaveLength(2);
  });

  it('reads an open drift and the jobs of a source into its row', async () => {
    rows = [source({ mode: 'ingest' })];
    server.use(
      http.get('*/v1/schema-drifts', () =>
        HttpResponse.json({
          items: [{ id: 'dr-1', source_id: 's-1', resolution: null }],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/jobs', () =>
        HttpResponse.json({
          items: [
            {
              id: 'j-1',
              source_id: 's-1',
              target_dataset_id: 'd-1',
              mode: 'cdc',
              lag_seconds: 30,
              dlq_pending: 4,
              last_run: {
                status: 'succeeded',
                started_at: at,
                finished_at: '2026-10-12T08:05:00Z',
              },
            },
          ],
          next_page_token: '',
        }),
      ),
    );
    const [row] = (await listSourceRows()).items;
    expect(row).toMatchObject({
      schema_drift: true,
      drift_id: 'dr-1',
      refresh_text: 'CDC',
      last_refreshed_at: '2026-10-12T08:05:00Z',
      lag_seconds: 30,
      held_records: 4,
    });
    const detail = await getSource('s-1');
    expect(detail.drift_id).toBe('dr-1');
    expect(detail.tables[0].refreshed_at).toBe('2026-10-12T08:05:00Z');
  });

  it('reads an ISO 8601 duration as seconds', () => {
    expect(durationSeconds('PT4H')).toBe(14_400);
    expect(durationSeconds('P1DT30M')).toBe(88_200);
    expect(durationSeconds('PT45S')).toBe(45);
    expect(durationSeconds(90)).toBe(90);
    expect(durationSeconds(null)).toBeNull();
    expect(durationSeconds('PT')).toBeNull();
    expect(durationSeconds('4 hours')).toBeNull();
  });
});
