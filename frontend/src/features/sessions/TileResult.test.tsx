/** A board's query tile drawn from its latest snapshot (AN-11). */
import { render, screen } from '@testing-library/react';
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { TileResult, tileChart } from './TileResult';

const snapshot = (summary: unknown = {}) => ({
  items: [{ id: 's1', is_latest: true, status: 'ok', query_run_ids: ['q1'], summary }],
  next_page_token: '',
});
const rows = {
  columns: [
    { name: 'Tháng', type: 'text' },
    { name: 'Doanh thu', type: 'numeric' },
  ],
  items: [
    ['2013-11', '1780920.06'],
    ['2013-12', '1874360.29'],
  ],
  next_page_token: '',
};
const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('tileChart', () => {
  it('draws months as a line and a category as bars, and nothing without a measure', () => {
    const months = tileChart(
      'Doanh thu',
      ['Tháng', 'Doanh thu'],
      [
        ['2013-11', '1'],
        ['2013-12', '2'],
      ],
    );
    expect(months).toMatchObject({ chart_type: 'line', x_key: 'Tháng', y_keys: ['Doanh thu'] });
    expect(months?.data[1]).toEqual({ Tháng: '2013-12', 'Doanh thu': 2 });
    const cats = tileChart(
      'Theo nhóm',
      ['Nhóm', 'Doanh thu'],
      [
        ['Bikes', 9],
        ['Clothing', 1],
      ],
    );
    expect(cats?.chart_type).toBe('bar');
    expect(
      tileChart(
        'Chữ',
        ['A', 'B'],
        [
          ['x', 'y'],
          ['z', 'w'],
        ],
      ),
    ).toBeNull();
  });
});

describe('TileResult', () => {
  it('says to refresh when the result was someone else’s run', async () => {
    server.use(
      http.get('*/v1/tiles/:id/snapshots', () => HttpResponse.json(snapshot())),
      http.get('*/v1/query-runs/:id/rows', () =>
        HttpResponse.json({ code: 'not_found' }, { status: 404 }),
      ),
    );
    render(<TileResult tileId="t1" title="Doanh thu" />);
    expect(
      await screen.findByText(/làm mới phiên để xem số theo quyền của bạn/),
    ).toBeInTheDocument();
  });

  it('says the result could not be loaded, with Thử lại, instead of drawing nothing', async () => {
    server.use(
      http.get('*/v1/tiles/:id/snapshots', () =>
        HttpResponse.json(
          { type: 'about:blank', title: 'Not found', status: 404, detail: 'Không tìm thấy ô.' },
          { status: 404 },
        ),
      ),
    );
    render(<TileResult tileId="t-missing" title="Doanh thu" />);
    expect(await screen.findByRole('alert')).toHaveTextContent(/Không tải được kết quả của ô/);
    expect(screen.getByRole('button', { name: 'Thử lại' })).toBeInTheDocument();
  });

  it('shows a chart the check blocked as its table', async () => {
    server.use(
      http.get('*/v1/tiles/:id/snapshots', () =>
        HttpResponse.json(snapshot({ chart: { drawable: false } })),
      ),
      http.get('*/v1/query-runs/:id/rows', () => HttpResponse.json(rows)),
    );
    render(<TileResult tileId="t2" title="Doanh thu" />);
    expect(await screen.findByRole('columnheader', { name: 'Doanh thu' })).toBeInTheDocument();
    expect(screen.getByText('2013-12')).toBeInTheDocument();
  });
});
