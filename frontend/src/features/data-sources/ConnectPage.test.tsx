/**
 * "Thêm nguồn" against the v1 mock: a connection is picked from the list and tested, and only then
 * is the source made on it, with the schemas chosen.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import ConnectPage from './ConnectPage';

const app = vi.hoisted(() => ({
  navigate: vi.fn(),
  routeId: 'conn-core' as string | undefined,
  dataSpace: undefined as { id: string } | undefined,
}));
vi.mock('../../AppStateContext', () => ({ useAppState: () => app }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.use(...createHandlers()));
afterEach(() => {
  // The flow keeps its draft in the tab's sessionStorage; each test starts without one.
  window.sessionStorage.clear();
  server.resetHandlers();
  app.navigate.mockReset();
  app.routeId = 'conn-core';
  app.dataSpace = undefined;
});
afterAll(() => server.close());

const pick = (combobox: string, option: string) => {
  fireEvent.click(screen.getByRole('button', { name: combobox }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};

const open = () =>
  render(
    <ToastProvider>
      <ConnectPage />
    </ToastProvider>,
  );
const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const enabled = async (name: string) => {
  const button = screen.getByRole('button', { name });
  await waitFor(() => expect(button).not.toHaveAttribute('aria-disabled', 'true'));
  return button;
};
const answer = (id: string, over: Record<string, unknown>) => ({
  id,
  data_space_id: 'ds-rui-ro-tin-dung',
  shared: false,
  name: 'ERP',
  kind: 'postgresql',
  host: 'db.noibo',
  port: 5432,
  database_name: 'core',
  config: {},
  has_credentials: true,
  status: 'ok',
  status_reason: null,
  last_checked_at: '2026-10-08T08:00:00+07:00',
  source_count: 0,
  sources: [],
  created_by: null,
  ...over,
});

describe('ConnectPage', () => {
  it('lists the connections to read through, and opens step 2 on the one clicked', async () => {
    // An older address named the kind: it opens the list, filtered to that kind.
    app.routeId = 'mysql';
    app.dataSpace = { id: 'ds-rui-ro-tin-dung' };
    server.use(
      http.get('*/v1/connections', () =>
        HttpResponse.json({
          items: [
            answer('conn-card', { name: 'Kho thẻ', kind: 'mysql', host: 'card-db.noibo' }),
            answer('conn-shared', {
              data_space_id: 'ds-khac',
              shared: true,
              name: 'Kho tập đoàn',
              status: 'failed',
            }),
          ],
          next_page_token: '',
        }),
      ),
    );
    open();
    expect(await screen.findByRole('heading', { name: 'Dữ liệu nằm ở đâu?' })).toBeInTheDocument();
    await screen.findByRole('button', { name: /^Kho thẻ/ });
    expect(screen.queryByRole('button', { name: /^Kho tập đoàn/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Bỏ lọc (1)' }));
    // Another Data Space's connection that has not passed is shown, not taken.
    fireEvent.click(await screen.findByRole('button', { name: /^Kho tập đoàn/ }));
    expect(await screen.findByText(/Data Space sở hữu chưa kiểm tra đạt/)).toBeInTheDocument();
    type('Tìm kết nối', 'card-db');
    expect(screen.queryByRole('button', { name: /^Kho tập đoàn/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /^Kho thẻ/ }));
    expect(app.navigate).toHaveBeenCalledWith('data', 'CONNECT', 'conn-card');
    fireEvent.click(screen.getByRole('button', { name: /^Tạo kết nối mới/ }));
    expect(app.navigate).toHaveBeenLastCalledWith('data', 'CONNECTION_SETUP', undefined, {
      query: { from: 'connect' },
    });
  });

  it('takes up a flow left by a reload, at its test', async () => {
    const first = open();
    await screen.findByRole('heading', { name: 'Thêm nguồn' });
    // The source is named as its connection until it is given a name of its own.
    expect(screen.getByLabelText('Tên nguồn')).toHaveValue('Core banking');
    type('Tên nguồn', 'Thẻ');
    fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra' }));
    expect(await screen.findByText('Kết quả kiểm tra')).toBeInTheDocument();
    first.unmount();

    open();
    expect(await screen.findByText('Kết quả kiểm tra')).toBeInTheDocument();
    expect(screen.getByText(/Đang tiếp tục thêm nguồn làm dở/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Bắt đầu lại' }));
    expect(await screen.findByLabelText('Tên nguồn')).toHaveValue('Core banking');
    expect(window.sessionStorage.getItem('connect-draft:conn-core')).toBeNull();
  });

  it('blocks a write-capable account, then saves once it is read-only', async () => {
    app.routeId = 'conn-card';
    open();
    expect(await screen.findByRole('heading', { name: 'Thêm nguồn' })).toBeInTheDocument();
    const next = screen.getByRole('button', { name: 'Kiểm tra' });
    type('Tên nguồn', '');
    fireEvent.click(next);
    expect(await screen.findByText('Nhập tên nguồn.')).toBeInTheDocument();

    type('Tên nguồn', 'Hệ thống thẻ tín dụng');
    fireEvent.click(next);

    expect(await screen.findByText('Kết quả kiểm tra')).toBeInTheDocument();
    expect(
      screen.getByText('agent_ro có quyền INSERT, UPDATE trên CARD.CARD_LIMITS'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('REVOKE INSERT, UPDATE ON CARD.CARD_LIMITS FROM agent_ro;'),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Chọn dữ liệu' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );

    fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra lại' }));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Chọn dữ liệu' })).not.toHaveAttribute(
        'aria-disabled',
        'true',
      ),
    );
    expect(screen.queryByText('Vì sao không đi tiếp được')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Chọn dữ liệu' }));
    // The tables appear once the structure scan has listed them.
    fireEvent.click(await screen.findByRole('checkbox', { name: /card_accounts/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Gán Data Space' }));

    const save = screen.getByRole('button', { name: 'Lưu và bắt đầu' });
    expect(save).toHaveAttribute('aria-disabled', 'true');
    const row = screen.getByText('dbo.card_accounts').closest('tr')!;
    expect(within(row).getByText('Số tài khoản · che')).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.getByRole('button', { name: 'Data Space của dbo.card_accounts' }),
      ).toBeInTheDocument(),
    );
    await screen.findAllByText('Chọn người');
    pick('Data Space của dbo.card_accounts', 'Rủi ro tín dụng');
    // Several Data Spaces may be picked: the list stays open until Esc.
    fireEvent.keyDown(screen.getByRole('listbox'), { key: 'Escape' });
    // Any person from the user list will do; the fixture's names are not what this test checks.
    fireEvent.click(screen.getByRole('button', { name: 'Người phụ trách dbo.card_accounts' }));
    fireEvent.click((await screen.findAllByRole('option'))[0]);
    expect(screen.getByText(/Tạo 1 job nạp/)).toBeInTheDocument();
    // A personal table is enabled only once its masking is confirmed (UC-04-04 step 3).
    expect(save).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(screen.getByRole('checkbox', { name: /xác nhận các cột dữ liệu cá nhân/ }));
    await waitFor(() => expect(save).not.toHaveAttribute('aria-disabled', 'true'));

    fireEvent.click(save);
    await waitFor(() => expect(app.navigate).toHaveBeenCalledWith('data', 'SOURCE', 'src-new-1'));
  });

  it('makes the source on a connection already there, reading the schemas chosen', async () => {
    const sent: unknown[] = [];
    server.use(
      http.post('*/v1/sources', async ({ request }) => {
        sent.push(await request.clone().json());
      }),
    );
    open();
    await screen.findByLabelText('Tên nguồn');
    type('Tên nguồn', 'Bán hàng');
    fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra' }));

    // The engine's default schema is chosen first; a name the api cannot enable is not offered.
    expect(await screen.findByRole('checkbox', { name: /^dbo/ })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: /^sales-2024/ })).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: /^sales\s*2 bảng/ }));
    expect(sent).toEqual([]);
    fireEvent.click(await enabled('Chọn dữ liệu'));
    expect(await screen.findByRole('checkbox', { name: /card_accounts/ })).toBeInTheDocument();
    expect(sent).toEqual([
      {
        name: 'Bán hàng',
        mode: 'ingest',
        connection_id: 'conn-core',
        scan_schemas: ['dbo', 'sales'],
      },
    ]);

    // The source is there: its connection and mode are settled.
    fireEvent.click(screen.getByRole('button', { name: 'Quay lại' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Quay lại' }));
    expect(await screen.findByText(/Nguồn đã tạo qua kết nối này/)).toBeInTheDocument();
    expect(screen.queryByRole('radio')).toBeNull();
  });

  it('lets the flow on past a TLS check that does not block', async () => {
    server.use(
      http.get('*/v1/connections/:id', ({ params }) =>
        HttpResponse.json(
          answer(String(params.id), {
            last_test: {
              checks: [
                { key: 'login', title: 'Đăng nhập', ok: true, detail: '12 ms' },
                { key: 'tls', title: 'Mã hoá TLS', ok: false, detail: 'tắt', blocking: false },
              ],
              fix: null,
              latency_ms: 5,
            },
          }),
        ),
      ),
    );
    open();
    await screen.findByLabelText('Tên nguồn');
    type('Tên nguồn', 'ERP');
    fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra' }));
    expect(await screen.findByLabelText('Cần chú ý')).toBeInTheDocument();
    await enabled('Chọn dữ liệu');
  });

  it("stops at another Data Space's connection that has not passed its test", async () => {
    app.routeId = 'conn-shared';
    app.dataSpace = { id: 'ds-rui-ro-tin-dung' };
    const shared = answer('conn-shared', {
      data_space_id: 'ds-khac',
      shared: true,
      name: 'Kho tập đoàn',
      status: 'failed',
      status_reason: 'Không tới được máy chủ.',
      last_test: null,
    });
    server.use(
      http.get('*/v1/connections', () =>
        HttpResponse.json({ items: [shared], next_page_token: '' }),
      ),
      http.get('*/v1/connections/:id', () => HttpResponse.json(shared)),
      // Its test is asked for only where it belongs.
      http.post('*/v1/connections/:action', () => HttpResponse.error()),
    );
    open();
    await screen.findByLabelText('Tên nguồn');
    fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra' }));
    expect(await screen.findByText(/Nhờ Data Space sở hữu nó kiểm tra lại/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Chọn dữ liệu' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });
});
