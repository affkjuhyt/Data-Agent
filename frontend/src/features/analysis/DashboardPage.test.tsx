/**
 * Dashboard lists the Data Space's certified metrics so a person can ask one, each with its
 * latest complete month read through the explorer, and why it moved (AN-11).
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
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

function cardFor(name: string): HTMLElement {
  const item = screen.getByText(name).closest('li');
  if (!item) throw new Error(`no card for ${name}`);
  return item;
}

function catalogItem(index: number, name: string, code: string, certified = true) {
  return {
    id: `metric-${index}`,
    code,
    name,
    display_name: name,
    certified,
    status: 'active',
    current_version: 1,
    version: 1,
    domain: 'Ngân hàng',
    usage_text: '',
    data_space_id: 'ds-rui-ro-tin-dung',
    owner_id: 'u-long',
    canonical_dataset_id: null,
    consumer_group: null,
    in_filed_report: false,
    created_at: '2026-01-05T09:00:00+07:00',
    updated_at: '2026-01-05T09:00:00+07:00',
  };
}

describe('DashboardPage', () => {
  it('asks a certified metric and can open its definition', async () => {
    const replaceState = vi.spyOn(window.history, 'replaceState').mockImplementation(() => {});
    render(<DashboardPage />);

    expect(await screen.findByText('Tỷ lệ nợ xấu')).toBeInTheDocument();
    expect(
      screen.getByText(
        'Các chỉ số đã chứng nhận của Data Space này, với số tháng gần nhất. Hỏi một chỉ số để xem chi tiết.',
      ),
    ).toBeInTheDocument();
    const card = cardFor('Tỷ lệ nợ xấu');
    expect(card).toHaveTextContent('NPL_RATIO');
    expect(screen.queryByText('Chi phí rủi ro tín dụng')).not.toBeInTheDocument();
    expect(screen.queryByRole('searchbox', { name: 'Tìm chỉ số' })).not.toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Hỏi chỉ số này' })).toHaveLength(5);

    fireEvent.click(within(card).getByRole('button', { name: 'Hỏi chỉ số này' }));
    expect(replaceState).toHaveBeenCalledWith(
      null,
      '',
      `/analysis/ask?q=${encodeURIComponent('Cho tôi Tỷ lệ nợ xấu')}`,
    );
    expect(navigate).toHaveBeenCalledWith('analysis', 'ASK');

    fireEvent.click(within(card).getByRole('button', { name: 'Xem định nghĩa' }));
    expect(navigate).toHaveBeenCalledWith('data', 'METRIC', 'metric-npl-ratio');
    replaceState.mockRestore();
  });

  it('points at the catalog when nothing is certified', async () => {
    server.use(
      http.get('*/v1/metrics', () => HttpResponse.json({ items: [], next_page_token: '' })),
    );
    render(<DashboardPage />);
    expect(
      await screen.findByRole('heading', { name: 'Chưa có chỉ số để hỏi' }),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Khi một chỉ số được chứng nhận, bạn hỏi giá trị của nó ở đây.'),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Mở danh mục chỉ số' }));
    expect(navigate).toHaveBeenCalledWith('data', 'METRIC_CATALOG');
  });

  it('filters a long certified list by name and code without another request', async () => {
    let calls = 0;
    const items = [
      catalogItem(0, 'Tỷ lệ nợ xấu', 'NPL_RATIO'),
      catalogItem(1, 'Tỷ lệ tiền gửi không kỳ hạn', 'CASA_RATIO'),
      catalogItem(2, 'Tỷ lệ cho vay trên huy động', 'LDR'),
      catalogItem(3, 'Biên lợi nhuận gộp', 'GROSS_MARGIN'),
      catalogItem(4, 'Tuổi nợ phải thu', 'AR_AGING'),
      catalogItem(5, 'Dư nợ cho vay', 'LOAN_BALANCE'),
      catalogItem(6, 'Thu nhập lãi thuần', 'NII'),
      catalogItem(7, 'Bản nháp đặc biệt', 'DRAFT_ONLY', false),
    ];
    server.use(
      http.get('*/v1/metrics', () => {
        calls += 1;
        return HttpResponse.json({ items, next_page_token: '' });
      }),
    );
    render(<DashboardPage />);
    const search = await screen.findByRole('searchbox', { name: 'Tìm chỉ số' });
    expect(calls).toBe(1);
    expect(screen.getAllByRole('button', { name: 'Hỏi chỉ số này' })).toHaveLength(7);

    fireEvent.change(search, { target: { value: 'no xau' } });
    expect(screen.getByText('Tỷ lệ nợ xấu')).toBeInTheDocument();
    expect(screen.queryByText('Tỷ lệ tiền gửi không kỳ hạn')).not.toBeInTheDocument();
    expect(calls).toBe(1);

    fireEvent.change(search, { target: { value: 'ldr' } });
    expect(screen.getByText('Tỷ lệ cho vay trên huy động')).toBeInTheDocument();
    expect(screen.getByText('LDR')).toBeInTheDocument();
    expect(screen.queryByText('Tỷ lệ nợ xấu')).not.toBeInTheDocument();

    fireEvent.change(search, { target: { value: 'ngan hang' } });
    expect(screen.getByText('Không có chỉ số khớp.')).toBeInTheDocument();
    expect(screen.queryByText('Bản nháp đặc biệt')).not.toBeInTheDocument();
    expect(calls).toBe(1);
  });

  it('shows each metric latest complete month and asks why it moved', async () => {
    const replaceState = vi.spyOn(window.history, 'replaceState').mockImplementation(() => {});
    const run = (id: string) => ({ id, status: 'succeeded', data_space_id: 'ds' });
    const rows: Record<string, unknown[][]> = {
      month: [
        ['NPL_RATIO', '2026-08', '2.0'],
        ['NPL_RATIO', '2026-09', '2.5'],
      ],
      day: [
        ['NPL_RATIO', '2026-08-31', '0.1'],
        ['NPL_RATIO', '2026-09-30', '0.1'],
      ],
    };
    server.use(
      http.post('*/v1/explore/queries', async ({ request }) => {
        const body = (await request.json()) as { grain: string };
        return HttpResponse.json(run(body.grain), { status: 202 });
      }),
      http.get('*/v1/query-runs/:id/rows', ({ params }) =>
        HttpResponse.json({
          columns: [],
          items: rows[String(params.id)],
          next_page_token: '',
          truncated: false,
          expires_at: '2026-11-08T09:00:00+07:00',
        }),
      ),
    );
    render(<DashboardPage />);
    await screen.findByText('Tỷ lệ nợ xấu');
    const card = cardFor('Tỷ lệ nợ xấu');
    const figure = await within(card).findByLabelText('Số tháng 2026-09');
    expect(figure).toHaveTextContent('2,5');
    expect(figure).toHaveTextContent('so với tháng 2026-08');
    fireEvent.click(within(card).getByRole('button', { name: 'Vì sao thay đổi?' }));
    expect(replaceState).toHaveBeenLastCalledWith(
      null,
      '',
      `/analysis/ask?q=${encodeURIComponent('Vì sao Tỷ lệ nợ xấu tháng 9/2026 tăng so với tháng 8/2026?')}`,
    );
    expect(navigate).toHaveBeenCalledWith('analysis', 'ASK');
    replaceState.mockRestore();
  });
});
