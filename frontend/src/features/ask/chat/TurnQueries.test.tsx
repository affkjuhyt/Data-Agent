import { fireEvent, render, screen, within } from '@testing-library/react';
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import type { TurnStep } from '../steps';
import type { AskMessage } from '../types';
import { TurnQueries, turnQueries } from './TurnQueries';

const refused = (status: number) =>
  HttpResponse.json(
    { type: 'about:blank', title: 'Refused', status, code: 'refused', detail: '' },
    { status, headers: { 'Content-Type': 'application/problem+json' } },
  );

const run = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  data_space_id: 'ds',
  caller_kind: 'question',
  caller_id: 'u',
  principal_id: 'u',
  source_id: null,
  route: 'live',
  period_close_id: null,
  policies_applied: [],
  metric_version_ids: [],
  as_of: null,
  row_count: 3,
  result_hash: null,
  duration_ms: 420,
  status: 'succeeded',
  error: null,
  started_at: '2026-11-02T10:00:01+07:00',
  ...over,
});

const server = setupServer(
  http.get('*/v1/query-runs/:id', ({ params }) =>
    params.id === 'run-legacy'
      ? undefined
      : HttpResponse.json(
          params.id === 'run-failed'
            ? run('run-failed', { status: 'failed', error: 'Bảng không tồn tại', row_count: null })
            : run(String(params.id)),
        ),
  ),
  http.get('*/v1/query-runs/run-1/rows', ({ request }) => {
    const cursor = new URL(request.url).searchParams.get('cursor');
    return HttpResponse.json({
      columns: [
        { name: 'Vùng', type: 'text' },
        { name: 'Doanh thu', type: 'numeric' },
      ],
      items: cursor ? [['Miền Nam', 2]] : [['Miền Bắc', 1]],
      next_page_token: cursor ? '' : 'p2',
      truncated: !!cursor,
      expires_at: '2026-12-02T10:00:00Z',
    });
  }),
  http.get('*/v1/query-runs/run-running/rows', () => refused(409)),
  http.get('*/v1/query-runs/run-old/rows', () => refused(410)),
  http.get('*/v1/query-runs/run-other/rows', () => refused(404)),
  // As the api: a run that ended without a result has nothing stored, so /rows says 410.
  http.get('*/v1/query-runs/run-failed/rows', () => refused(410)),
  http.get('*/v1/query-runs/:id/sql', ({ params }) =>
    params.id === 'run-1'
      ? HttpResponse.json({
          sql_executed: 'SELECT nam, sum(x) FROM t GROUP BY nam',
          sql_generated: '',
          policies_applied: [],
        })
      : refused(403),
  ),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const step = (stepId: string, runId: string | null, over: Partial<TurnStep> = {}): TurnStep => ({
  stepId,
  seq: Number(stepId.slice(1)),
  action: 'query',
  title: 'Truy vấn chỉ số',
  target: 'Doanh thu Internet',
  chips: [],
  status: 'done',
  startedAt: '',
  durationMs: 10,
  detail: runId ? { query_run_id: runId } : null,
  summary: null,
  parent: null,
  children: [],
  ...over,
});

const turn = (over: Partial<AskMessage> = {}): AskMessage => ({
  id: 'a1',
  role: 'assistant',
  content: '',
  timestamp: '',
  status: 'done',
  steps: [
    step('s1', null, { action: 'understand', title: 'Hiểu câu hỏi', target: '' }),
    step('s2', 'run-1'),
    step('s3', 'run-2', { title: 'Khám phá', target: 'năm có dữ liệu' }),
    step('s4', 'run-1'),
  ],
  blocks: [
    {
      type: 'table',
      composed: true,
      query_run_ids: ['run-1'],
      trust_label: 'Theo chỉ số chuẩn',
    } as never,
  ],
  ...over,
});

describe('turnQueries', () => {
  it('lists the steps that ran a query, in order and once each', () => {
    const queries = turnQueries(turn());
    expect(queries.map((q) => [q.id, q.title, q.trust, q.used])).toEqual([
      ['run-1', 'Truy vấn chỉ số · Doanh thu Internet', 'Theo chỉ số chuẩn', true],
      ['run-2', 'Khám phá · năm có dữ liệu', '', false],
    ]);
  });

  it('an older answer whose steps name no query has its evidence runs', () => {
    const queries = turnQueries(
      turn({
        steps: [],
        blocks: [],
        evidence: {
          runs: [
            {
              id: 'run-old',
              kind: 'sql',
              sql: '',
              generated_by: 'semantic_layer',
              columns: ['Vùng', 'Giá trị'],
              rows: [{ Vùng: 'Bắc', 'Giá trị': 1 }],
            },
          ],
          clarifications: [],
          warnings: [],
        },
      }),
    );
    expect(queries).toHaveLength(1);
    expect(queries[0]).toMatchObject({
      id: 'run-old',
      used: true,
      attached: { columns: ['Vùng', 'Giá trị'], rows: [{ Vùng: 'Bắc', 'Giá trị': 1 }] },
    });
  });

  it('a composed answer never lends its rows: with no steps its queries go through /rows', () => {
    const queries = turnQueries(
      turn({
        steps: [],
        evidence: {
          runs: [
            {
              id: 'run-1',
              kind: 'sql',
              sql: '',
              generated_by: 'semantic_layer',
              columns: ['Vùng'],
              rows: [{ Vùng: 'Bắc' }],
            },
          ],
          clarifications: [],
          warnings: [],
        },
      }),
    );
    expect(queries).toHaveLength(1);
    expect(queries[0].attached).toBeUndefined();
  });

  it("a query only a block names, as a comparison's second run, has its card too", () => {
    const queries = turnQueries(
      turn({
        blocks: [
          {
            type: 'chart',
            composed: true,
            title: 'Doanh thu 2013 so với 2012',
            query_run_ids: ['run-1', 'run-3'],
          } as never,
        ],
      }),
    );
    expect(queries.map((q) => [q.id, q.title, q.used])).toEqual([
      ['run-1', 'Truy vấn chỉ số · Doanh thu Internet', true],
      ['run-2', 'Khám phá · năm có dữ liệu', false],
      ['run-3', 'Doanh thu 2013 so với 2012', true],
    ]);
  });
});

describe('TurnQueries', () => {
  it('says which query the answer does not use, and draws the focused one open', async () => {
    render(<TurnQueries queries={turnQueries(turn())} focus="run-1" />);
    const unused = screen.getByRole('region', { name: 'Khám phá · năm có dữ liệu' });
    expect(within(unused).getByText('Không dùng trong câu trả lời')).toBeInTheDocument();
    expect(within(unused).getByRole('button', { expanded: false })).toBeInTheDocument();
    const used = screen.getByRole('region', { name: 'Truy vấn chỉ số · Doanh thu Internet' });
    expect(within(used).queryByText('Không dùng trong câu trả lời')).not.toBeInTheDocument();
    expect(await within(used).findByRole('cell', { name: 'Miền Bắc' })).toBeInTheDocument();
    expect(await within(used).findByText(/3 dòng · 0,4 giây/)).toBeInTheDocument();
  });

  it('loads the next page of rows on Tải thêm, and says when the result was cut', async () => {
    render(<TurnQueries queries={turnQueries(turn())} focus="run-1" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tải thêm' }));
    expect(await screen.findByRole('cell', { name: 'Miền Nam' })).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: 'Miền Bắc' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Tải thêm' })).not.toBeInTheDocument();
    expect(screen.getByText('Kết quả bị cắt ở 10.000 dòng')).toBeInTheDocument();
  });

  it('rows loaded with Tải thêm stay when the cards are drawn again', async () => {
    const { unmount } = render(<TurnQueries queries={turnQueries(turn())} focus="run-1" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tải thêm' }));
    await screen.findByRole('cell', { name: 'Miền Nam' });
    unmount();
    server.use(http.get('*/v1/query-runs/run-1/rows', () => refused(500)));
    render(<TurnQueries queries={turnQueries(turn())} focus="run-1" />);
    expect(await screen.findByRole('cell', { name: 'Miền Nam' })).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: 'Miền Bắc' })).toBeInTheDocument();
  });

  it.each([
    ['run-running', 'Truy vấn đang chạy'],
    ['run-old', 'Kết quả chỉ giữ 30 ngày; hỏi lại để chạy lại'],
    ['run-other', 'Chỉ người hỏi xem được dòng của truy vấn này'],
  ])('rows of %s refused: says why', async (id, words) => {
    render(<TurnQueries queries={turnQueries(turn({ steps: [step('s2', id)] }))} focus={id} />);
    expect(await screen.findByText(words)).toBeInTheDocument();
  });

  it('a failed run says only why it failed, not that its result expired', async () => {
    render(
      <TurnQueries
        queries={turnQueries(turn({ steps: [step('s2', 'run-failed')] }))}
        focus="run-failed"
      />,
    );
    expect(await screen.findByText('Lỗi: Bảng không tồn tại')).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByText(/Kết quả chỉ giữ 30 ngày/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Đang tải dòng kết quả/)).not.toBeInTheDocument();
  });

  it('opens the SQL on request, and says when it may not be read', async () => {
    render(
      <TurnQueries
        queries={turnQueries(turn({ steps: [step('s2', 'run-1'), step('s3', 'run-other')] }))}
        focus="run-1"
      />,
    );
    const [mine, other] = screen.getAllByRole('region');
    fireEvent.click(within(mine).getByRole('button', { name: 'SQL' }));
    expect(await within(mine).findByText(/GROUP BY nam/)).toBeInTheDocument();
    fireEvent.click(within(other).getByRole('button', { expanded: false }));
    fireEvent.click(within(other).getByRole('button', { name: 'SQL' }));
    expect(await within(other).findByText(/Bạn không có quyền xem SQL/)).toBeInTheDocument();
  });

  it('an older answer draws the rows it carried, without asking for them', () => {
    const queries = turnQueries(
      turn({
        steps: [],
        blocks: [],
        evidence: {
          runs: [
            {
              id: 'run-legacy',
              kind: 'sql',
              sql: '',
              generated_by: 'semantic_layer',
              columns: ['Vùng'],
              rows: [{ Vùng: 'Đông Nam Bộ' }],
            },
          ],
          clarifications: [],
          warnings: [],
        },
      }),
    );
    // Nothing serves run-legacy's rows: a request for them would fail the test.
    render(<TurnQueries queries={queries} focus="run-legacy" />);
    expect(screen.getByRole('cell', { name: 'Đông Nam Bộ' })).toBeInTheDocument();
  });
});
