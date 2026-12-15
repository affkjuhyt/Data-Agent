/**
 * Quy tắc chất lượng as the api sends it: the rule named by its check, applied to a catalog table
 * and column, its level from A3's severity, its state from the rule's own last result however
 * old, and the past week from the rule's checks per UTC day; a new rule is sent as
 * QualityRuleCreate. The list reads no quality result: GET /v1/quality-results is not mocked, so
 * a call to it fails the test.
 */
import fc from 'fast-check';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { createQualityRule, listQualityRules } from './dataProducts';

const DAY = 86_400_000;
const at = (daysAgo: number) => new Date(Date.now() - daysAgo * DAY).toISOString();
const dayOf = (daysAgo: number) => at(daysAgo).slice(0, 10);

const rule = (over: Record<string, unknown> = {}) => ({
  id: 'qr-1',
  data_space_id: 'sp-1',
  dataset_id: 'ds-1',
  column_name: 'outstanding_amt',
  kind: 'range',
  params: { min: 0, max: 1000 },
  severity: 'high',
  origin: 'agent_suggested',
  status: 'active',
  created_at: at(30),
  updated_at: at(30),
  last_result: null,
  recent_days: [],
  ...over,
});

let rules: unknown[] = [rule()];
let created: unknown;
let askedStatus: string | null = null;
const server = setupServer(
  http.get('*/v1/quality-rules', ({ request }) => {
    askedStatus = new URL(request.url).searchParams.get('status');
    return HttpResponse.json({ items: rules, next_page_token: '' });
  }),
  http.get('*/v1/datasets', () =>
    HttpResponse.json({
      items: [{ id: 'ds-1', table_name: 'loans_retail', display_name: 'Dư nợ bán lẻ' }],
      next_page_token: '',
    }),
  ),
  http.post('*/v1/quality-rules', async ({ request }) => {
    created = await request.json();
    return HttpResponse.json({ id: 'qr-2' }, { status: 201 });
  }),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  rules = [rule()];
});
afterAll(() => server.close());

describe('quality rules from the api', () => {
  it('names a rule by its check and reads its week from its days', async () => {
    rules = [
      rule({
        last_result: {
          id: 'r-2',
          run_kind: 'scheduled',
          passed: false,
          violations: 3,
          checked_at: at(0),
        },
        recent_days: [
          { day: dayOf(2), checks: 1, failed: 0 },
          { day: dayOf(0), checks: 2, failed: 1 },
        ],
      }),
    ];
    const [read] = (await listQualityRules()).items;
    expect(read).toMatchObject({
      name: 'Trong khoảng 0 – 1000',
      target: 'Dư nợ bán lẻ.outstanding_amt',
      severity: 'block',
      owner: { name: 'Agent đề xuất' },
      current: { state: 'fail', value_text: '3 dòng vi phạm' },
    });
    expect(read.last_7d).toEqual([null, null, null, null, 'pass', null, 'fail']);
    // A draft or disabled rule does not run: only active ones are listed and counted.
    expect(askedStatus).toBe('active');
  });

  it('keeps the state of a rule last run before the week', async () => {
    rules = [
      rule({
        severity: 'medium',
        last_result: {
          id: 'r-9',
          run_kind: 'job_run',
          passed: false,
          violations: 12,
          checked_at: at(40),
        },
      }),
    ];
    const [read] = (await listQualityRules()).items;
    expect(read.current).toEqual({ state: 'warn', value_text: '12 dòng vi phạm' });
    expect(read.last_7d).toEqual(Array(7).fill(null));
  });

  it('reads any last result and any week the api sends', async () => {
    const lastResult = fc.option(
      fc.record({
        passed: fc.boolean(),
        violations: fc.nat({ max: 10_000 }),
        daysAgo: fc.integer({ min: 0, max: 400 }),
      }),
      { nil: null },
    );
    // The days of the week that ran (0 = today), each with its checks and failures.
    const week = fc.uniqueArray(
      fc
        .record({ ago: fc.integer({ min: 0, max: 6 }), checks: fc.integer({ min: 1, max: 50 }) })
        .chain(({ ago, checks }) =>
          fc.record({
            ago: fc.constant(ago),
            checks: fc.constant(checks),
            failed: fc.integer({ min: 0, max: checks }),
          }),
        ),
      { selector: (d) => d.ago, maxLength: 7 },
    );
    await fc.assert(
      fc.asyncProperty(
        fc.array(fc.tuple(fc.constantFrom('high', 'medium', 'low'), lastResult, week), {
          maxLength: 20,
        }),
        async (specs) => {
          rules = specs.map(([severity, last, days], i) =>
            rule({
              id: `qr-${i}`,
              severity,
              last_result: last && {
                id: `r-${i}`,
                run_kind: 'scheduled',
                passed: last.passed,
                violations: last.passed ? 0 : last.violations,
                checked_at: at(last.daysAgo),
              },
              recent_days: [...days]
                .sort((a, b) => b.ago - a.ago)
                .map((d) => ({ day: dayOf(d.ago), checks: d.checks, failed: d.failed })),
            }),
          );
          const read = (await listQualityRules()).items;
          expect(read.map((r) => r.id)).toEqual(specs.map((_, i) => `qr-${i}`));
          specs.forEach(([severity, last, days], i) => {
            const failure = severity === 'high' ? 'fail' : 'warn';
            expect(read[i].current?.state ?? null).toBe(
              last ? (last.passed ? 'pass' : failure) : null,
            );
            const strip = Array.from({ length: 7 }, (_, slot) => {
              const day = days.find((d) => d.ago === 6 - slot);
              return day ? (day.failed ? failure : 'pass') : null;
            });
            expect(read[i].last_7d).toEqual(strip);
          });
        },
      ),
      { numRuns: 50 },
    );
  });

  it('sends a new rule as QualityRuleCreate', async () => {
    await createQualityRule({
      dataset_id: 'ds-1',
      kind: 'not_null',
      column_name: 'rate',
      severity: 'warn',
    });
    expect(created).toEqual({
      dataset_id: 'ds-1',
      kind: 'not_null',
      column_name: 'rate',
      severity: 'medium',
    });
  });
});
