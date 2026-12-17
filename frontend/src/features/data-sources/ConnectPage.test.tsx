/**
 * The connect flow against the v1 mock: the first test fails the read-only check and blocks the
 * flow; after "Kiểm tra lại" it passes, tables are chosen and assigned, and saving opens the source.
 * The second: the TLS mode chosen is what the api receives, and a check that fails without
 * blocking (TLS the owner turned off) does not hold the flow back.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import ConnectPage from './ConnectPage';

const app = vi.hoisted(() => ({ navigate: vi.fn(), routeId: 'oracle' as string | undefined }));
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
});
afterAll(() => server.close());

const pick = (combobox: string, option: string) => {
  fireEvent.click(screen.getByRole('button', { name: combobox }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};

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

    // After it: the source made is read again at its test, and its account is kept.
    render(page());
    expect(await screen.findByText('Kết quả kiểm tra')).toBeInTheDocument();
    expect(screen.getByText(/Tài khoản và mật khẩu đã lưu được giữ/)).toBeInTheDocument();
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
    expect(next).toHaveAttribute('aria-disabled', 'true');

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
    await waitFor(() => expect(next).not.toHaveAttribute('aria-disabled', 'true'));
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
    expect(screen.getByText('Nạp lần đầu khoảng 2 triệu dòng')).toBeInTheDocument();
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
      http.post('*/v1/sources', async ({ request }) => {
        sent = (await request.clone().json()) as { sslmode?: string };
      }),
      http.post('*/v1/sources/:action', () =>
        HttpResponse.json({
          checked_at: new Date().toISOString(),
          checks: [
            { key: 'login', title: 'Đăng nhập', ok: true, detail: '12 ms' },
            { key: 'tls', title: 'Mã hoá TLS', ok: false, detail: 'tắt', blocking: false },
            { key: 'read_only', title: 'Không có quyền ghi', ok: true, detail: 'chỉ đọc' },
          ],
          fix: null,
          schema: 'dbo',
          table_count: 0,
          tables: [],
          scan_minutes: null,
          initial_load_hours: null,
        }),
      ),
    );
    render(
      <ToastProvider>
        <ConnectPage />
      </ToastProvider>,
    );
    expect(await screen.findByRole('heading', { name: 'Kết nối SQL Server' })).toBeInTheDocument();
    // SQL Server's driver cannot verify a certificate: only require and disable are offered.
    fireEvent.click(screen.getByRole('button', { name: 'Mã hoá TLS' }));
    expect(screen.getAllByRole('option').map((o) => o.textContent?.trim())).toEqual([
      'Bắt buộc, không xác minh chứng chỉ',
      'Tắt',
    ]);
    fireEvent.click(screen.getByRole('option', { name: 'Tắt' }));
    fireEvent.change(screen.getByLabelText('Tên hiển thị'), { target: { value: 'ERP' } });
    fireEvent.change(screen.getByLabelText('Máy chủ'), { target: { value: 'erp-db.noibo' } });
    fireEvent.change(screen.getByLabelText('Tài khoản'), { target: { value: 'agent_ro' } });
    const next = screen.getByRole('button', { name: 'Kiểm tra' });
    await waitFor(() => expect(next).not.toHaveAttribute('aria-disabled', 'true'));
    fireEvent.click(next);

    expect(await screen.findByLabelText('Cần chú ý')).toBeInTheDocument();
    expect(sent?.sslmode).toBe('disable');
    expect(screen.getByRole('button', { name: 'Chọn dữ liệu' })).not.toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });
});
