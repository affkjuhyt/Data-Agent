/**
 * Theo dõi and Cảnh báo as the api sends them, without the mock's display fields: a monitor named
 * by its metric and alerting while it has an open alert, pausing through PATCH status, and an
 * investigation that is a new workspace.
 */
import fc from 'fast-check';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { investigateAlert, listAlerts } from './alerts';
import { getMetricShape, listMonitors, muteMonitor } from './monitors';
import { askQuestion } from './questions';
import type { components } from './schema';

type Schemas = components['schemas'];

const monitor = (id: string, status: string): Schemas['MonitorView'] => ({
  id,
  data_space_id: 'ds-1',
  owner_id: 'u-me',
  agent_def_id: null,
  metric_id: 'm-npl',
  scope_filter: { split: 'region' },
  rule_kind: 'threshold',
  rule: { direction: 'above', value: 2, window: '1d' },
  schedule_cron: '0 7 * * *',
  notify_mode: 'alert_only',
  recipients: [{ principal_type: 'user', principal_id: 'u-me', channels: ['teams', 'email'] }],
  backtest: { periods: 12, fired: 5 },
  noise_warning: true,
  status,
  paused_reason: null,
  created_at: '2026-10-01T00:00:00Z',
  updated_at: '2026-10-01T00:00:00Z',
});

const alert = (id: string, monitorId: string, status: string, firedAt: string) => ({
  id,
  monitor_id: monitorId,
  fired_at: firedAt,
  period_label: null,
  value: '2.3',
  threshold_value: '2',
  summary: 'Nợ xấu vượt ngưỡng',
  skill_run_id: null,
  dedup_key: id,
  occurrences: 1,
  kind: 'threshold',
  status,
  assigned_to: null,
  close_note: null,
  closed_at: null,
  created_at: firedAt,
  updated_at: firedAt,
});

let patched: unknown;
let created: unknown;
let asked: unknown;
const server = setupServer(
  http.get('*/v1/monitors', () =>
    HttpResponse.json({
      items: [monitor('mon-1', 'active'), monitor('mon-2', 'paused')],
      next_page_token: '',
    }),
  ),
  http.get('*/v1/metrics', () =>
    HttpResponse.json({
      items: [{ id: 'm-npl', code: 'NPL_RATIO', display_name: 'Nợ xấu', current_version: 4 }],
      next_page_token: '',
    }),
  ),
  http.get('*/v1/me', () => HttpResponse.json({ id: 'u-me' })),
  http.get('*/v1/alerts', () =>
    HttpResponse.json({
      items: [
        alert('a-old', 'mon-1', 'closed', '2026-10-01T07:00:00Z'),
        alert('a-new', 'mon-1', 'open', '2026-10-10T07:00:00Z'),
      ],
      next_page_token: '',
    }),
  ),
  http.patch('*/v1/monitors/:id', async ({ request }) => {
    patched = await request.json();
    return HttpResponse.json(monitor('mon-1', 'paused'));
  }),
  http.post('*/v1/questions', async ({ request }) => {
    asked = await request.json();
    return HttpResponse.json(
      { id: 'q-1', status: 'received', question_id: 'q-1', conversation_id: 'c-1' },
      { status: 202 },
    );
  }),
  http.post('*/v1/workspaces', async ({ request }) => {
    created = await request.json();
    return HttpResponse.json({ id: 'ws-9' }, { status: 201 });
  }),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  patched = undefined;
  created = undefined;
  asked = undefined;
});
afterAll(() => server.close());

describe('listMonitors', () => {
  it('reads MonitorView with its metric, the viewer and its newest alert', async () => {
    const { items } = await listMonitors();
    expect(items[0]).toMatchObject({
      name: 'Nợ xấu',
      metric_text: 'NPL_RATIO v4 · tách theo region',
      condition_text: '> 2 trong 1 ngày',
      state: 'alerting',
      last_alert_id: 'a-new',
      channels_text: 'Teams, Email',
      owner_is_me: true,
      last_checked_at: null,
      noise_warning: true,
    });
    expect(items[1]).toMatchObject({ state: 'muted', last_alert_id: null });
  });

  it('names another person’s monitor by its owner, not "Người khác"', async () => {
    server.use(
      http.get('*/v1/monitors', () =>
        HttpResponse.json({
          items: [{ ...monitor('mon-3', 'active'), owner_id: 'u-linh' }],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/principals', () =>
        HttpResponse.json({
          items: [{ id: 'u-linh', kind: 'user', display_name: 'Nguyễn Linh' }],
          next_page_token: '',
        }),
      ),
    );
    const [mine] = (await listMonitors()).items;
    expect(mine).toMatchObject({ owner_name: 'Nguyễn Linh', owner_is_me: false });
    server.resetHandlers();
  });

  it('pauses and resumes through PATCH status', async () => {
    await muteMonitor('mon-1', true);
    expect(patched).toEqual({ status: 'paused' });
    await muteMonitor('mon-1', false);
    expect(patched).toEqual({ status: 'active' });
  });
});

describe('investigateAlert', () => {
  it('creates a workspace from the alert', async () => {
    const result = await investigateAlert({
      id: 'a-new',
      code: '#A-1',
      title: 'Nợ xấu vượt ngưỡng',
      summary: 'Nợ xấu vượt ngưỡng',
    });
    expect(result).toEqual({ workspace_id: 'ws-9' });
    expect(created).toMatchObject({
      title: 'Điều tra #A-1 · Nợ xấu vượt ngưỡng',
      created_from: 'alert',
      created_from_ref: 'a-new',
    });
  });
});

describe('alert explanation (F-20)', () => {
  it('reads the model’s paragraph, and null when none was written', async () => {
    server.use(
      http.get('*/v1/alerts', () =>
        HttpResponse.json({
          items: [
            {
              ...alert('a-1', 'mon-1', 'open', '2026-10-10T07:00:00Z'),
              explanation: 'Nợ xấu kỳ 2026-09 là 10%.',
            },
            alert('a-2', 'mon-1', 'open', '2026-10-11T07:00:00Z'),
          ],
          next_page_token: '',
        }),
      ),
    );
    const { items } = await listAlerts();
    expect(items.map((a) => a.explanation)).toEqual(['Nợ xấu kỳ 2026-09 là 10%.', null]);
    server.resetHandlers();
  });
});

describe('running an investigation (AL-11)', () => {
  it('puts the new conversation in the investigation’s session', async () => {
    await askQuestion('Vì sao Nợ xấu kỳ 2026-09 thay đổi so với kỳ trước?', null, {
      sessionId: 'ws-9',
    });
    expect(asked).toMatchObject({ conversation_id: null, workspace_id: 'ws-9' });
  });

  it('sends no session with an ordinary question', async () => {
    await askQuestion('Doanh thu 2013', 'c-1');
    expect(asked).not.toHaveProperty('workspace_id');
  });
});

/*
 * MetricVersion.allowed_dimensions are ids of context.semantic_dimension; a monitor's split is
 * read by the worker as a dimension code (group_by), so the form offers codes, named.
 */
describe('getMetricShape', () => {
  const dimensionArb = fc.record({
    id: fc.uuid(),
    code: fc.stringMatching(/^[a-z][a-z_]{1,10}$/),
    name: fc.string({ minLength: 1, maxLength: 12 }),
    is_time: fc.boolean(),
  });
  const shapeArb = fc
    .uniqueArray(dimensionArb, { selector: (d) => d.id, minLength: 1, maxLength: 6 })
    .chain((dimensions) =>
      fc.record({
        dimensions: fc.constant(dimensions),
        // Two entities, each with some of the dimensions.
        split: fc.nat(dimensions.length),
        allowed: fc.subarray(dimensions.map((d) => d.id)),
        stale: fc.boolean(),
      }),
    );

  it('offers each allowed dimension by its code and name, never by its id', async () => {
    await fc.assert(
      fc.asyncProperty(shapeArb, async ({ dimensions, split, allowed, stale }) => {
        const entities = [
          { key: 'customer', dimensions: dimensions.slice(0, split) },
          { key: 'product', dimensions: dimensions.slice(split) },
        ];
        // An id no entity names any more (a dimension since removed) offers nothing to split by.
        const allowedIds = stale ? [...allowed, '00000000-0000-4000-8000-000000000000'] : allowed;
        server.use(
          http.get('*/v1/metrics/:id', () =>
            HttpResponse.json({
              id: 'm-npl',
              code: 'NPL_RATIO',
              current_version: 1,
              versions: [{ version: 1, unit: '%', allowed_dimensions: allowedIds }],
            }),
          ),
          http.get('*/v1/entities', () =>
            HttpResponse.json({
              items: entities.map((e) => ({ key: e.key })),
              next_page_token: null,
            }),
          ),
          http.get('*/v1/entities/:key', ({ params }) =>
            HttpResponse.json(entities.find((e) => e.key === params.key)),
          ),
        );
        const shape = await getMetricShape('m-npl');
        const expected = dimensions
          .filter((d) => !d.is_time && allowed.includes(d.id))
          .map((d) => ({ value: d.code, label: d.name }));
        expect(shape.splits[0]).toEqual({ value: 'none', label: 'Không tách' });
        expect(shape.splits.slice(1)).toEqual(expected);
        server.resetHandlers();
      }),
      { numRuns: 60 },
    );
  });
});
