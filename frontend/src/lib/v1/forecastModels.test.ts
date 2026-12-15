/**
 * A forecast model as the api sends it (ForecastModelDetail): the version waiting for approval is
 * the candidate with its card, and the model's MASE figures are its monitoring.
 */
import fc from 'fast-check';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { getForecastModel, rejectModelVersion } from './forecast';

let rejected: unknown;
const server = setupServer(
  http.get('*/v1/forecast-models/:id', () =>
    HttpResponse.json({
      id: 'fm-1',
      metric_code: 'GIA_XANG_RON95',
      frequency: 'week',
      status: 'active',
      degraded: true,
      rolling_mase: '1.234',
      backtest_mase: 0.91,
      current_version: {
        id: 'mv-7',
        version: 7,
        status: 'pending_approval',
        algorithm: 'ETS',
        training_from: '2023-01-01',
        training_to: '2026-09-30',
        model_card: { 'Mục tiêu': 'Giá kỳ điều hành tới', notes: { nested: true } },
      },
    }),
  ),
  http.post('*/v1/forecast-model-versions/:action', async ({ request }) => {
    rejected = await request.json();
    return HttpResponse.json({ id: 'mv-7', status: 'rejected' });
  }),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('forecast models from the api', () => {
  it('reads the candidate, its card and the model’s MASE', async () => {
    const m = await getForecastModel('fm-1');
    expect(m).toMatchObject({
      metric_name: 'GIA_XANG_RON95',
      frequency_label: 'tuần',
      status_text: 'v7 chờ duyệt · suy giảm',
    });
    expect(m.candidate?.card).toEqual([
      { label: 'Thuật toán', value: 'ETS' },
      { label: 'Dữ liệu huấn luyện', value: '2023-01-01 – 2026-09-30' },
      { label: 'Mục tiêu', value: 'Giá kỳ điều hành tới' },
    ]);
    expect(m.can_approve.allowed).toBe(true);
    expect(m.monitoring?.stats.map((s) => s.value)).toEqual(['1,23', '0,91']);
    expect(m.monitoring?.status).toBe('degraded');
  });

  it('offers the submitted version beside the published one: submit leaves current on v1', async () => {
    const v1 = {
      id: 'mv-1',
      version: 1,
      status: 'published',
      algorithm: 'ETS',
      training_from: '2023-01-01',
      training_to: '2026-06-30',
      model_card: {},
    };
    server.use(
      http.get('*/v1/forecast-models/:id', () =>
        HttpResponse.json({
          id: 'fm-1',
          metric_code: 'GIA_XANG_RON95',
          frequency: 'week',
          status: 'active',
          current_version_id: 'mv-1',
          current_version: v1,
          pending_version: { ...v1, id: 'mv-2', version: 2, status: 'pending_approval' },
        }),
      ),
    );
    const m = await getForecastModel('fm-1');
    expect(m.status_text).toBe('v1 đang dùng · v2 chờ duyệt');
    expect(m.candidate).toMatchObject({ version_id: 'mv-2', status: 'pending_review' });
    expect(m.can_approve.allowed).toBe(true);
    // Monitoring is about the version in use.
    expect(m.monitoring?.version_label).toBe('v1');
  });

  it('rejects with a reason', async () => {
    await rejectModelVersion('mv-7', 'Thiếu biến tỷ giá');
    expect(rejected).toEqual({ reason: 'Thiếu biến tỷ giá' });
  });
});

/*
 * GET /v1/forecast-models/{id}/accuracy logs every version of the model, newest period first;
 * one period may be scored by several versions. ?model_version_id reads one version's log; the
 * table is titled "Sai số của v1".
 */
describe('the accuracy of the version in use', () => {
  const accuracyRow = (n: number, versionId: string, period: string) => ({
    id: `acc-${n}`,
    model_version_id: versionId,
    period,
    actual: '10',
    point: '9',
    abs_scaled_error: '0.5',
    in80: true,
    in95: true,
    rolling_mase: null,
    recorded_at: `${period}T00:00:00Z`,
  });
  const rowsArb = fc
    .array(
      fc.record({
        version: fc.constantFrom('mv-1', 'mv-2', 'mv-7'),
        period: fc.constantFrom('2026-07-01', '2026-08-01', '2026-09-01'),
      }),
      { maxLength: 15 },
    )
    .map((rows) => rows.map((r, n) => accuracyRow(n, r.version, r.period)));
  const v1 = {
    id: 'mv-1',
    version: 1,
    status: 'published',
    algorithm: 'ETS',
    training_from: '2023-01-01',
    training_to: '2026-06-30',
    model_card: {},
  };
  // v1 in use, v2 submitted beside it.
  const modelOnV1 = http.get('*/v1/forecast-models/:id', () =>
    HttpResponse.json({
      id: 'fm-1',
      metric_code: 'GIA_XANG_RON95',
      frequency: 'month',
      status: 'active',
      current_version_id: 'mv-1',
      current_version: v1,
      pending_version: { ...v1, id: 'mv-2', version: 2, status: 'pending_approval' },
    }),
  );

  /** The api's filter: the asked version's rows alone. */
  let asked: string | null = null;
  const accuracyOf = (items: ReturnType<typeof accuracyRow>[]) =>
    http.get('*/v1/forecast-models/:id/accuracy', ({ request }) => {
      asked = new URL(request.url).searchParams.get('model_version_id');
      return HttpResponse.json({
        items: items.filter((r) => !asked || r.model_version_id === asked),
        next_page_token: null,
      });
    });

  it('lists only v1’s errors, each row once', async () => {
    await fc.assert(
      fc.asyncProperty(rowsArb, async (items) => {
        server.use(
          accuracyOf(items),
          http.get('*/v1/forecast-model-versions/:id/backtest', () =>
            HttpResponse.json({ code: 'not_found' }, { status: 404 }),
          ),
          modelOnV1,
        );
        const m = await getForecastModel('fm-1');
        const mine = items.filter((r) => r.model_version_id === 'mv-1');
        expect(asked).toBe('mv-1');
        expect(m.monitoring?.version_label).toBe('v1');
        expect(m.monitoring?.rows.map((r) => r.id)).toEqual(mine.map((r) => r.id));
        server.resetHandlers();
      }),
      { numRuns: 50 },
    );
  });

  it('regression: a period scored by v1 and v2 is one row under v1', async () => {
    server.use(
      accuracyOf([accuracyRow(1, 'mv-2', '2026-09-01'), accuracyRow(2, 'mv-1', '2026-09-01')]),
      http.get('*/v1/forecast-model-versions/:id/backtest', () =>
        HttpResponse.json({ code: 'not_found' }, { status: 404 }),
      ),
      modelOnV1,
    );
    const m = await getForecastModel('fm-1');
    expect(m.monitoring?.rows.map((r) => r.id)).toEqual(['acc-2']);
  });
});
