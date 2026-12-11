/** Trang chủ's "Chỉ số của bạn": the metrics of the viewer's own active monitors, with figures. */
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { getFollowedMetrics } from './home';

const monitor = (metric_id: string, owner_id: string, status = 'active') => ({
  id: `mon-${metric_id}-${owner_id}`,
  metric_id,
  owner_id,
  status,
});
const metric = (id: string, code: string, direction: string) => ({
  id,
  code,
  display_name: code === 'CHI_PHI' ? 'Chi phí vận hành' : 'Doanh thu',
  certified: true,
  current_version: 1,
  versions: [{ version: 1, direction, unit: 'USD', display_name: code }],
});
const rows: Record<string, unknown[][]> = {
  month: [
    ['CHI_PHI', '2013-11', '100'],
    ['CHI_PHI', '2013-12', '120'],
    ['DOANH_THU', '2013-11', '100'],
    ['DOANH_THU', '2013-12', '120'],
    ['DOANH_THU', '2014-01', '10'],
  ],
  day: [
    ['DOANH_THU', '2013-12-30', '1'],
    ['DOANH_THU', '2013-12-31', '1'],
    ['DOANH_THU', '2014-01-28', '1'],
  ],
};

const server = setupServer(
  http.get('*/v1/me', () => HttpResponse.json({ id: 'me' })),
  http.get('*/v1/metric-tree', () => HttpResponse.json({ identities: [] })),
  http.get('*/v1/monitors', () =>
    HttpResponse.json({
      items: [
        monitor('m-cost', 'me'),
        monitor('m-rev', 'me'),
        monitor('m-rev', 'someone-else'),
        monitor('m-other', 'me', 'paused'),
      ],
      next_page_token: '',
    }),
  ),
  http.get('*/v1/metrics/m-cost', () =>
    HttpResponse.json(metric('m-cost', 'CHI_PHI', 'lower_better')),
  ),
  http.get('*/v1/metrics/m-rev', () =>
    HttpResponse.json(metric('m-rev', 'DOANH_THU', 'higher_better')),
  ),
  http.post('*/v1/explore/queries', async ({ request }) => {
    const body = (await request.json()) as { grain: string };
    return HttpResponse.json({ id: body.grain, status: 'succeeded' }, { status: 202 });
  }),
  http.get('*/v1/query-runs/:id/rows', ({ params }) =>
    HttpResponse.json({ columns: [], items: rows[String(params.id)], next_page_token: '' }),
  ),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());

describe('getFollowedMetrics', () => {
  it('reads the metrics of my active monitors, a rise of a cost as bad, a cut month left out', async () => {
    const followed = await getFollowedMetrics();
    expect(followed.map((m) => m.metric_id)).toEqual(['m-cost', 'm-rev']);
    const [cost, revenue] = followed;
    expect(cost.delta).toMatchObject({ direction: 'up', good: false });
    expect(cost.delta.text).toContain('so với tháng 2013-11');
    expect(revenue.delta).toMatchObject({ direction: 'up', good: true });
    expect(revenue.note).toBe('Tháng 2014-01 chưa đủ dữ liệu (đến 28/01)');
    expect(revenue.series).toEqual([100, 120]);
    expect(revenue.why).toBe('Vì sao Doanh thu tháng 12/2013 tăng so với tháng 11/2013?');
  });
});
