/** The dashboard's figures (AN-11): the latest complete month, never one the data stops in. */
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { getKpiBoard, kpiTiles, whyQuestion } from './kpiBoard';

const months = (code: string, values: Record<string, number>) =>
  Object.entries(values).map(([period, value]) => [code, period, String(value)]);

describe('kpiTiles', () => {
  it('reads the latest month, its change and the last twelve months', () => {
    const monthly = months(
      'DOANH_THU',
      Object.fromEntries(
        Array.from({ length: 14 }, (_, i) => [`2013-${String((i % 12) + 1).padStart(2, '0')}`, i]),
      ),
    ).concat(months('SO_DON', { '2013-11': 200, '2013-12': 150 }));
    const tiles = kpiTiles(monthly, []);
    const orders = tiles.get('SO_DON')!;
    expect(orders.period).toBe('2013-12');
    expect(orders.previous_period).toBe('2013-11');
    expect(orders.change).toBeCloseTo(-0.25);
    expect(orders.partial_note).toBeNull();
    expect(tiles.get('DOANH_THU')!.series).toHaveLength(12);
  });

  it('leaves out a month the data stops in, and names it', () => {
    const monthly = months('DOANH_THU', { '2013-11': 100, '2013-12': 120, '2014-01': 12 });
    const daily = [
      ['DOANH_THU', '2013-12-30', '1'],
      ['DOANH_THU', '2013-12-31', '1'],
      ['DOANH_THU', '2014-01-01', '1'],
      ['DOANH_THU', '2014-01-28', '2'],
    ];
    const tile = kpiTiles(monthly, daily).get('DOANH_THU')!;
    expect(tile.period).toBe('2013-12');
    expect(tile.value).toBe(120);
    expect(tile.change).toBeCloseTo(0.2);
    expect(tile.partial_note).toBe('Tháng 2014-01 chưa đủ dữ liệu (đến 28/01)');
  });

  it('keeps a month whose last day has data, and has no change without a month before', () => {
    const tile = kpiTiles(months('X', { '2014-01': 5 }), [['X', '2014-01-31', '1']]).get('X')!;
    expect(tile.period).toBe('2014-01');
    expect(tile.change).toBeNull();
    expect(tile.partial_note).toBeNull();
  });

  it('asks why the latest month moved from the one before, naming the months only', () => {
    const tile = kpiTiles(months('X', { '2013-11': 100, '2013-12': 80 }), []).get('X')!;
    expect(whyQuestion('Doanh thu Internet', tile)).toBe(
      'Vì sao Doanh thu Internet tháng 12/2013 giảm so với tháng 11/2013?',
    );
    const alone = kpiTiles(months('Y', { '2013-12': 80 }), []).get('Y')!;
    expect(whyQuestion('Y', alone)).toBeNull();
  });

  it('keeps a last month that stops where the month before stopped, or has none before it', () => {
    // Resellers order on the 29th: November ending on the 29th is whole.
    const resale = kpiTiles(months('R', { '2013-10': 3, '2013-11': 3.1 }), [
      ['R', '2013-10-29', '1'],
      ['R', '2013-11-29', '1'],
    ]).get('R')!;
    expect(resale.period).toBe('2013-11');
    expect(resale.partial_note).toBeNull();
    const calls = kpiTiles(months('C', { '2014-05': 43349 }), [['C', '2014-05-30', '1']]).get('C')!;
    expect(calls.period).toBe('2014-05');
  });

  it('does not show a total for a month one of its parts has not reached', () => {
    const monthly = [
      ...months('DOANH_THU', { '2013-10': 5, '2013-11': 5.2, '2013-12': 1.9 }),
      ...months('DT_INTERNET', { '2013-10': 1.7, '2013-11': 1.8, '2013-12': 1.9 }),
      ...months('DT_DAI_LY', { '2013-10': 3.3, '2013-11': 3.4 }),
    ];
    const sums = [
      {
        metric: 'DOANH_THU',
        parts: [
          { code: 'DT_INTERNET', name: 'Doanh thu Internet' },
          { code: 'DT_DAI_LY', name: 'Doanh thu đại lý' },
        ],
      },
    ];
    const total = kpiTiles(monthly, [], sums).get('DOANH_THU')!;
    expect(total.period).toBe('2013-11');
    expect(total.change).toBeCloseTo(0.04);
    expect(total.partial_note).toBe('Tháng 2013-12 thiếu Doanh thu đại lý');
  });

  it('keeps the last month of a series stamped once a month, however early its day', () => {
    const monthly = months('NGAN_SACH', { '2013-11': 50, '2013-12': 40 });
    const daily = [
      ['NGAN_SACH', '2013-11-01', '50'],
      ['NGAN_SACH', '2013-12-01', '40'],
    ];
    const tile = kpiTiles(monthly, daily).get('NGAN_SACH')!;
    expect(tile.period).toBe('2013-12');
    expect(tile.partial_note).toBeNull();
  });
});

describe('getKpiBoard', () => {
  const asked: { grain?: string; period?: string; metric_ids: string[] }[] = [];
  const server = setupServer(
    http.get('*/v1/metric-tree', () => HttpResponse.json({ identities: [] })),
    http.post('*/v1/explore/queries', async ({ request }) => {
      const body = (await request.json()) as (typeof asked)[number];
      asked.push(body);
      return HttpResponse.json(
        { id: `${body.grain}_${(body.period ?? '').replace(/\//g, '_')}`, status: 'succeeded' },
        { status: 202 },
      );
    }),
    http.get('*/v1/query-runs/:id/rows', ({ params }) => {
      const id = String(params.id);
      const items: unknown[][] = id.startsWith('month')
        ? [
            ['SALES', '2013-12', '100'],
            ['SALES', '2014-01', '3'],
            ['STOCK', '2014-05', '7'],
            ['STOCK', '2014-06', '8'],
          ]
        : id.includes('2013-12-01_2014-02-01')
          ? [
              ['SALES', '2013-12-30', '1'],
              ['SALES', '2013-12-31', '1'],
              ['SALES', '2014-01-28', '1'],
            ]
          : [];
      return HttpResponse.json({ columns: [], items, next_page_token: '' });
    }),
  );
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());

  it("reads each metric's own last month by day, not only the latest month of all", async () => {
    const tiles = await getKpiBoard([
      { id: 'm-sales', code: 'SALES' },
      { id: 'm-stock', code: 'STOCK' },
    ]);
    expect(asked.filter((a) => a.grain === 'day').map((a) => [a.period, a.metric_ids])).toEqual(
      expect.arrayContaining([
        ['2013-12-01/2014-02-01', ['m-sales']],
        ['2014-05-01/2014-07-01', ['m-stock']],
      ]),
    );
    expect(tiles.get('SALES')!.period).toBe('2013-12');
    expect(tiles.get('SALES')!.partial_note).toBe('Tháng 2014-01 chưa đủ dữ liệu (đến 28/01)');
    expect(tiles.get('STOCK')!.period).toBe('2014-06');
  });
});
