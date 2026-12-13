/**
 * The forecast a model opens on, read from GET /v1/forecast-models/{id}/predictions as the api
 * answers it: one row per period ever forecast (the latest cut-off of each), oldest period first,
 * in pages of at most 500 with a next_page_token.
 */
import fc from 'fast-check';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { getForecast, getModelForecast, runScenario } from './forecast';

/** One forecast run: its cut-off and the periods it forecast. */
interface Run {
  cutoff: string;
  periods: string[];
}

const month = (index: number) => {
  const year = 2000 + Math.floor(index / 12);
  return `${year}-${String((index % 12) + 1).padStart(2, '0')}-01`;
};

const prediction = (run: Run, period: string, version = 'mv-1') => ({
  id: `p-${run.cutoff}-${period}`,
  model_version_id: version,
  job_id: null,
  scenario_id: null,
  cutoff_at: `${run.cutoff}T00:00:00Z`,
  period,
  point: '10',
  lo80: '9',
  hi80: '11',
  lo95: '8',
  hi95: '12',
  interval_method: 'conformal',
  exog_uncertainty: 'none',
  contributions: {},
  is_experimental: false,
  created_at: `${run.cutoff}T01:00:00Z`,
});

let runs: Run[] = [];
/** The model's released version; without one the api serves its newest version, mv-2. */
let current: string | null = 'mv-1';
const serving = () => current ?? 'mv-2';
/** The version each scenario was run on, and the version asked for when reading it back. */
const scenarios = new Map<string, string>();
let scenarioReadAs: string | null = null;
let scenarioPosts = 0;

/** The api's query: DISTINCT ON (period) the latest cut-off, ordered by period, keyset paged. */
function predictionsPage(url: URL) {
  const latest = new Map<string, Run>();
  for (const run of runs)
    for (const period of run.periods) {
      const seen = latest.get(period);
      if (!seen || seen.cutoff < run.cutoff) latest.set(period, run);
    }
  const from = url.searchParams.get('from');
  const after = url.searchParams.get('page_token');
  const size = Math.min(Number(url.searchParams.get('page_size') ?? 50), 500);
  const rows = [...latest.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .filter(([period]) => (!from || period >= from) && (!after || period > after));
  const page = rows.slice(0, size);
  return {
    items: page.map(([period, run]) => prediction(run, period)),
    next_page_token: rows.length > size ? page[page.length - 1][0] : null,
    model_version_id: 'mv-1',
    labels: [],
    assumptions: [],
  };
}

const versionView = (id: string) => ({
  id,
  model_id: 'fm-1',
  version: Number(id.slice(3)),
  algorithm: 'ETS',
  features: [{ name: 'Tỷ giá' }],
  training_from: '2000-01-01',
  training_to: '2020-01-01',
  n_points: 12,
  status: 'published',
  model_card: {},
});

const server = setupServer(
  http.get('*/v1/forecast-models/:id/predictions', ({ request }) => {
    const url = new URL(request.url);
    const scenario = url.searchParams.get('scenario_id');
    if (!scenario) return HttpResponse.json(predictionsPage(url));
    scenarioReadAs = url.searchParams.get('model_version_id');
    const ranOn = scenarios.get(scenario) as string;
    // The api reads the asked version's rows, else the serving version's.
    const readOn = scenarioReadAs ?? serving();
    const run = { cutoff: '2030-01-01', periods: [month(0), month(1)] };
    return HttpResponse.json({
      items: readOn === ranOn ? run.periods.map((p) => prediction(run, p, ranOn)) : [],
      next_page_token: null,
      model_version_id: readOn,
      notice: 'Kịch bản là phép tính có điều kiện.',
    });
  }),
  http.post('*/v1/forecast-models/:id/scenarios', async ({ request }) => {
    scenarioPosts += 1;
    const body = (await request.json()) as { name: string; assumptions: unknown };
    const id = `sc-${scenarioPosts}`;
    // ScenarioCreate names no version: the api runs the scenario on its serving version.
    scenarios.set(id, serving());
    return HttpResponse.json(
      {
        id,
        status: 'queued',
        poll_after_ms: 1,
        model_id: 'fm-1',
        model_version_id: serving(),
        name: body.name,
        assumptions: body.assumptions,
        notice: 'Kịch bản là phép tính có điều kiện.',
      },
      { status: 202 },
    );
  }),
  http.get('*/v1/forecasts/:id', ({ params }) => {
    const ranOn = String(params.id).replace('job-', '');
    const run = { cutoff: '2030-01-01', periods: [month(0), month(1)] };
    return HttpResponse.json({
      id: params.id,
      metric_code: 'DOANH_THU',
      frequency: 'month',
      horizon: 2,
      status: 'ready',
      cutoff_at: '2030-01-01T00:00:00Z',
      created_at: '2030-01-01T01:00:00Z',
      model_version_id: ranOn,
      data_space_id: 'ds-1',
      requested_by: 'u-1',
      scope: {},
      progress: {},
      notify_channels: [],
      predictions: run.periods.map((p) => prediction(run, p, ranOn)),
      labels: [],
    });
  }),
  http.get('*/v1/forecast-model-versions/:id', ({ params }) =>
    HttpResponse.json(versionView(String(params.id))),
  ),
  http.get('*/v1/forecast-models/:id/accuracy', () =>
    HttpResponse.json({ items: [], next_page_token: null }),
  ),
  http.get('*/v1/forecast-model-versions/:id/backtest', () =>
    HttpResponse.json({ code: 'not_found' }, { status: 404 }),
  ),
  http.get('*/v1/forecast-models/:id', () =>
    HttpResponse.json({
      id: 'fm-1',
      data_space_id: 'ds-1',
      metric_code: 'DOANH_THU',
      scope: {},
      frequency: 'month',
      owner_id: 'u-1',
      status: 'active',
      current_version_id: current,
      current_version: current ? versionView(current) : null,
      created_at: '2000-01-01T00:00:00Z',
      updated_at: '2000-01-01T00:00:00Z',
    }),
  ),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  current = 'mv-1';
});
afterAll(() => server.close());

/*
 * Runs with distinct cut-offs, each forecasting a window of months. Horizons are biased to the
 * page edges (499, 500, 501) and windows overlap, so a period is forecast by several cut-offs.
 */
const runsArb = fc
  .uniqueArray(fc.integer({ min: 1, max: 28 }), { minLength: 1, maxLength: 4 })
  .chain((days) =>
    fc.tuple(
      ...days.map((day) =>
        fc
          .record({
            start: fc.integer({ min: 0, max: 40 }),
            horizon: fc.oneof(
              fc.constantFrom(1, 49, 50, 51, 499, 500, 501),
              fc.integer({ min: 1, max: 60 }),
            ),
          })
          .map(({ start, horizon }) => ({
            cutoff: `2030-01-${String(day).padStart(2, '0')}`,
            periods: Array.from({ length: horizon }, (_, i) => month(start + i)),
          })),
      ),
    ),
  );

describe('getModelForecast', () => {
  it('shows the newest cut-off’s forecast, every period of it, and that cut-off', async () => {
    await fc.assert(
      fc.asyncProperty(runsArb, async (generated) => {
        runs = generated;
        const newest = [...runs].sort((a, b) => b.cutoff.localeCompare(a.cutoff))[0];
        const forecast = await getModelForecast('fm-1');
        expect(forecast.points.map((p) => p.period)).toEqual([...newest.periods].sort());
        expect(forecast.data_cutoff).toBe(newest.cutoff);
      }),
      { numRuns: 60 },
    );
  });

  it('regression: a model forecast twice opens on the second forecast, not the first', async () => {
    runs = [
      { cutoff: '2030-01-01', periods: [month(0), month(1), month(2)] },
      { cutoff: '2030-02-01', periods: [month(1), month(2), month(3)] },
    ];
    const forecast = await getModelForecast('fm-1');
    expect(forecast.points.map((p) => p.period)).toEqual([month(1), month(2), month(3)]);
    expect(forecast.data_cutoff).toBe('2030-02-01');
  });
});

const VERSIONS = ['mv-1', 'mv-2'] as const;

describe('a scenario on a forecast', () => {
  it('is compared with the version the forecast was made by, or not run at all', async () => {
    await fc.assert(
      fc.asyncProperty(
        fc.constantFrom(...VERSIONS),
        fc.constantFrom<string | null>(...VERSIONS, null),
        async (job, released) => {
          current = released;
          scenarioReadAs = null;
          const forecast = await getForecast(`job-${job}`);
          const posts = scenarioPosts;
          const ran = await runScenario(forecast, {
            name: 'Tỷ giá tăng 1',
            feature: 'Tỷ giá',
            change_kind: 'tăng',
            value: 1,
            from_period: month(0),
          }).then(
            (scenario) => scenario,
            () => null,
          );
          if (serving() === job) {
            // The base and the scenario are one version's: "Chênh" compares like with like.
            expect(ran?.points.map((p) => p.period)).toEqual([month(0), month(1)]);
            expect(scenarioReadAs).toBe(job);
          } else {
            // The api would run it on another version: the screen says so instead of comparing.
            expect(ran).toBeNull();
            if (released !== null) {
              expect(forecast.scenario_blocked).toMatch(/v\d/);
              expect(scenarioPosts).toBe(posts);
            }
          }
        },
      ),
      { numRuns: 30 },
    );
  });

  it('regression: a v1 forecast after v2 is released runs no scenario on v2', async () => {
    current = 'mv-2';
    const forecast = await getForecast('job-mv-1');
    const posts = scenarioPosts;
    await expect(
      runScenario(forecast, {
        name: 'Tỷ giá tăng 1',
        feature: 'Tỷ giá',
        change_kind: 'tăng',
        value: 1,
        from_period: month(0),
      }),
    ).rejects.toThrow(/v2/);
    expect(forecast.scenario_blocked).toMatch(/v2/);
    expect(scenarioPosts).toBe(posts);
  });
});
