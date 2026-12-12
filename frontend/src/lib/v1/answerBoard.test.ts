/** An answer kept as a board (AN-11): its tile, then one query tile per single-query block. */
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { saveAnswerAsBoard } from './questions';

const tiles: { kind: string; title: string; spec: Record<string, unknown> }[] = [];
const server = setupServer(
  http.post('*/v1/workspaces/:id/tiles', async ({ request }) => {
    tiles.push((await request.json()) as (typeof tiles)[number]);
    return HttpResponse.json({ id: `t${tiles.length}` }, { status: 201 });
  }),
  http.get('*/v1/query-runs/:id/sql', ({ params }) =>
    params.id === 'q-gone'
      ? HttpResponse.json({ code: 'not_found' }, { status: 404 })
      : HttpResponse.json({
          sql_generated: `SELECT ${params.id}`,
          sql_executed: `SELECT ${params.id} WHERE policy`,
        }),
  ),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());

describe('saveAnswerAsBoard', () => {
  it('keeps the answer, then each chart and table read by one query as a tile of its own', async () => {
    const made = await saveAnswerAsBoard('ws-1', {
      answerId: 'a-1',
      title: 'Kênh Internet 2013',
      blocks: [
        { type: 'kpi', items: [] },
        { type: 'chart', spec: { title: 'Doanh thu theo tháng' }, query_run_ids: ['q-month'] },
        { type: 'table', title: 'Theo nhóm sản phẩm', query_run_ids: ['q-cat'] },
        // A split computed from two runs has no one query to run again.
        { type: 'chart', title: 'Đóng góp', query_run_ids: ['q-a', 'q-b'] },
        { type: 'table', title: 'Đã xoá', query_run_ids: ['q-gone'] },
      ],
    });
    expect(made).toBe(2);
    expect(tiles.map((t) => [t.kind, t.title, t.spec.sql ?? t.spec.answer_id])).toEqual([
      ['question', 'Kênh Internet 2013', 'a-1'],
      ['chart', 'Doanh thu theo tháng', 'SELECT q-month'],
      ['sql', 'Theo nhóm sản phẩm', 'SELECT q-cat'],
    ]);
  });
});
