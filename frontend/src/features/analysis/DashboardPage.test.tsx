/**
 * Dashboard lists the Data Space's certified metrics, each with its latest complete month read
 * through the explorer (AN-11). Pinning a result is a later API.
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { createHandlers } from '../../mocks/handlers';
import DashboardPage from './DashboardPage';

const navigate = vi.fn();
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate, routeId: '' }) }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.resetHandlers(...createHandlers()));
afterEach(() => navigate.mockReset());
afterAll(() => server.close());

describe('DashboardPage', () => {
  it('lists certified metrics and opens one', async () => {
    render(<DashboardPage />);
    const card = await screen.findByRole('button', { name: /Tỷ lệ nợ xấu/ });
    expect(card).toHaveTextContent('NPL_RATIO');
    expect(
      screen.queryByRole('button', { name: /Chi phí rủi ro tín dụng/ }),
    ).not.toBeInTheDocument();
    fireEvent.click(card);
    expect(navigate).toHaveBeenCalledWith('data', 'METRIC', 'metric-npl-ratio');
  });

  it('shows each metric latest complete month and its change, read through the explorer', async () => {
    const run = (id: string) => ({ id, status: 'succeeded', data_space_id: 'ds' });
    const rows: Record<string, unknown[][]> = {
      month: [
        ['NPL_RATIO', '2026-08', '2.0'],
        ['NPL_RATIO', '2026-09', '2.5'],
      ],
      day: [['NPL_RATIO', '2026-09-30', '0.1']],
    };
    server.use(
      http.post('*/v1/explore/queries', async ({ request }) => {
        const body = (await request.json()) as { grain: string };
        return HttpResponse.json(run(body.grain), { status: 202 });
      }),
      http.get('*/v1/query-runs/:id/rows', ({ params }) =>
        HttpResponse.json({
          columns: [
            { name: 'metric', type: 'text' },
            { name: 'thang', type: 'text' },
            { name: 'value', type: 'numeric' },
          ],
          items: rows[String(params.id)],
          next_page_token: '',
          truncated: false,
          expires_at: '2026-11-08T09:00:00+07:00',
        }),
      ),
    );
    render(<DashboardPage />);
    const card = await screen.findByRole('button', { name: /Tỷ lệ nợ xấu/ });
    const figure = await within(card).findByLabelText('Số tháng 2026-09');
    expect(figure).toHaveTextContent('2,5');
    expect(figure).toHaveTextContent('▲');
    expect(figure).toHaveTextContent('so với tháng 2026-08');
    fireEvent.click(screen.getByRole('button', { name: 'Vì sao thay đổi?' }));
    expect(window.location.search).toBe(
      `?q=${encodeURIComponent('Vì sao Tỷ lệ nợ xấu tháng 9/2026 tăng so với tháng 8/2026?')}`,
    );
    expect(navigate).toHaveBeenCalledWith('analysis', 'ASK');
  });
});
