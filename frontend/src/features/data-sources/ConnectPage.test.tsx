/**
 * The connect flow against the v1 mock: a connection is made or picked and tested, and only then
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
  routeId: 'oracle' as string | undefined,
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
  app.routeId = 'oracle';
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
  it('takes up a flow left by a reload, at its test, keeping the stored account', async () => {
    const page = () => (
      <ToastProvider>
        <ConnectPage />
      </ToastProvider>
    );
    const first = render(page());
    await screen.findByRole('heading', { name: 'Kết nối Oracle' });
    fireEvent.change(screen.getByLabelText('Tên hiển thị'), { target: { value: 'Thẻ' } });
    fireEvent.change(screen.getByLabelText('Máy chủ'), { target: { value: 'card-db.noibo' } });
    fireEvent.change(screen.getByLabelText('Tài khoản'), { target: { value: 'agent_ro' } });
    fireEvent.change(screen.getByLabelText('Mật khẩu'), { target: { value: 'secret' } });
    first.unmount();

    // Before the test: the form is back, the password is not.
    const second = render(page());
    expect(await screen.findByText(/Đang tiếp tục kết nối làm dở/)).toBeInTheDocument();
    expect(screen.getByLabelText('Tên hiển thị')).toHaveValue('Thẻ');
    expect(screen.getByLabelText('Mật khẩu')).toHaveValue('');
    expect(window.sessionStorage.getItem('connect-draft:oracle')).not.toContain('secret');
    fireEvent.change(screen.getByLabelText('Mật khẩu'), { target: { value: 'secret' } });
    fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra' }));
    expect(await screen.findByText('Kết quả kiểm tra')).toBeInTheDocument();
    second.unmount();

    // After it: the connection made is read again at its test, and its account is kept.
    render(page());
    expect(await screen.findByText('Kết quả kiểm tra')).toBeInTheDocument();
    expect(
      screen.getByText(/Tài khoản và mật khẩu đã lưu của kết nối được giữ/),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Bắt đầu lại' }));
    expect(await screen.findByLabelText('Tên hiển thị')).toHaveValue('');
    expect(window.sessionStorage.getItem('connect-draft:oracle')).toBeNull();
  });

  it('blocks a write-capable account, then saves once it is read-only', async () => {
    render(
      <ToastProvider>
        <ConnectPage />
      </ToastProvider>,
    );
    expect(await screen.findByRole('heading', { name: 'Kết nối Oracle' })).toBeInTheDocument();
    const next = screen.getByRole('button', { name: 'Kiểm tra' });
    fireEvent.click(next);
    expect(await screen.findByText('Nhập máy chủ.')).toBeInTheDocument();
    expect(screen.getByText('Nhập tên hiển thị.')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Tên hiển thị'), {
      target: { value: 'Hệ thống thẻ tín dụng' },
    });
    fireEvent.change(screen.getByLabelText('Máy chủ'), { target: { value: 'card-db.noibo' } });
    fireEvent.change(screen.getByLabelText('Tài khoản'), { target: { value: 'agent_ro' } });
    expect(
      screen.getByText('· Mở cổng từ máy chủ Data Agent tới card-db.noibo:1521'),
    ).toBeInTheDocument();
    // A source with no password (the public ClickHouse playground) can continue.
    const password = screen.getByLabelText('Mật khẩu');
    expect(password).toHaveAttribute('type', 'password');
    expect(password).toHaveValue('');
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

  it('sends the chosen TLS mode, and a TLS check that does not block lets the flow on', async () => {
    app.routeId = 'sqlserver';
    let sent: { sslmode?: string } | undefined;
    server.use(
      http.post('*/v1/connections', async ({ request }) => {
        sent = (await request.clone().json()) as { sslmode?: string };
      }),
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
              schemas: [{ name: 'dbo', tables: 1 }],
            },
          }),
        ),
      ),
    );
    open();
    expect(await screen.findByRole('heading', { name: 'Kết nối SQL Server' })).toBeInTheDocument();
    // SQL Server's driver cannot verify a certificate: only require and disable are offered.
    fireEvent.click(screen.getByRole('button', { name: 'Mã hoá TLS' }));
    expect(screen.getAllByRole('option').map((o) => o.textContent?.trim())).toEqual([
      'Bắt buộc, không xác minh chứng chỉ',
      'Tắt',
    ]);
    fireEvent.click(screen.getByRole('option', { name: 'Tắt' }));
    type('Tên hiển thị', 'ERP');
    // The connection is called as the source unless it is named.
    expect(screen.getByLabelText('Tên kết nối')).toHaveValue('ERP');
    type('Máy chủ', 'erp-db.noibo');
    type('Tài khoản', 'agent_ro');
    fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra' }));

    expect(await screen.findByLabelText('Cần chú ý')).toBeInTheDocument();
    expect(sent?.sslmode).toBe('disable');
    await enabled('Chọn dữ liệu');
  });

  it('makes the source on a connection already there, reading the schemas chosen', async () => {
    app.routeId = 'postgresql';
    const sent: unknown[] = [];
    server.use(
      http.post('*/v1/sources', async ({ request }) => {
        sent.push(await request.clone().json());
      }),
    );
    open();
    await screen.findByLabelText('Tên hiển thị');
    type('Tên hiển thị', 'Bán hàng');
    expect(screen.queryByLabelText('Máy chủ')).toBeNull();
    pick('Kết nối có sẵn', 'Core banking · core-db.noibo:5432/core · Kết nối được');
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
    expect(await screen.findByText(/Nguồn đã tạo qua kết nối Core banking/)).toBeInTheDocument();
    expect(screen.queryByRole('radio')).toBeNull();
  });

  it('tests the corrected host after going back, on the same connection', async () => {
    const patched: unknown[] = [];
    server.use(
      http.patch('*/v1/connections/:id', async ({ request }) => {
        patched.push(await request.clone().json());
      }),
    );
    open();
    await screen.findByRole('heading', { name: 'Kết nối Oracle' });
    type('Tên hiển thị', 'Thẻ');
    type('Máy chủ', 'sai.noibo');
    type('Tài khoản', 'agent_ro');
    fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra' }));
    await screen.findByText('Kết quả kiểm tra');
    fireEvent.click(screen.getByRole('button', { name: 'Quay lại' }));

    expect(await screen.findByLabelText('Máy chủ')).toHaveValue('sai.noibo');
    type('Máy chủ', 'dung.noibo');
    type('Tài khoản', 'agent_ro');
    type('Mật khẩu', 'mk');
    fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra' }));
    await screen.findByText('Kết quả kiểm tra');
    expect(patched).toEqual([
      { host: 'dung.noibo', credentials: { username: 'agent_ro', password: 'mk' } },
    ]);
  });

  it('keeps the connection it made while another is tried, also after a reload', async () => {
    app.routeId = 'postgresql';
    const first = open();
    await screen.findByLabelText('Tên hiển thị');
    fireEvent.click(screen.getByRole('radio', { name: 'Tạo kết nối mới' }));
    type('Tên hiển thị', 'Kho mới');
    type('Máy chủ', 'moi.noibo');
    type('Tài khoản', 'agent_ro');
    fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra' }));
    await screen.findByText('Kết quả kiểm tra');
    fireEvent.click(await enabled('Quay lại'));
    fireEvent.click(await screen.findByRole('radio', { name: 'Dùng kết nối có sẵn' }));
    pick('Kết nối có sẵn', 'Core banking · core-db.noibo:5432/core · Kết nối được');
    fireEvent.click(await enabled('Kiểm tra'));
    await screen.findByText('Kết quả kiểm tra');
    first.unmount();

    open();
    await screen.findByText('Kết quả kiểm tra');
    fireEvent.click(await enabled('Quay lại'));
    fireEvent.click(await screen.findByRole('radio', { name: 'Tạo kết nối mới' }));
    expect(screen.getByLabelText('Máy chủ')).toHaveValue('moi.noibo');
    expect(screen.getByText(/Đang lưu một tài khoản/)).toBeInTheDocument();
  });

  it("stops at another Data Space's connection that has not passed its test", async () => {
    app.routeId = 'postgresql';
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
    await screen.findByLabelText('Tên hiển thị');
    type('Tên hiển thị', 'Kho');
    pick('Kết nối có sẵn', 'Kho tập đoàn · db.noibo:5432/core · Không kết nối được · Dùng chung');
    fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra' }));
    expect(await screen.findByText(/Nhờ Data Space sở hữu nó kiểm tra lại/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Chọn dữ liệu' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });
});
