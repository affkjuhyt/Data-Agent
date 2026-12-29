/** Tạo kết nối against the v1 mock: one page makes and edits a connection, and tests it before leaving. */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import ConnectionSetupPage from './ConnectionSetupPage';

const app = vi.hoisted(() => ({
  navigate: vi.fn(),
  routeId: undefined as string | undefined,
  searchStr: '',
}));
vi.mock('../../AppStateContext', () => ({ useAppState: () => app }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.use(...createHandlers()));
afterEach(() => {
  cleanup();
  server.resetHandlers();
  app.navigate.mockReset();
  app.routeId = undefined;
  app.searchStr = '';
});
afterAll(() => server.close());

const open = () =>
  render(
    <ToastProvider>
      <ConnectionSetupPage />
    </ToastProvider>,
  );
const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const save = () => fireEvent.click(screen.getByRole('button', { name: 'Lưu và kiểm tra' }));

it('from Thêm nguồn: makes the kind chosen on the left, tests it and goes back to step 2', async () => {
  app.searchStr = '?from=connect';
  let sent: { kind?: string; sslmode?: string } | undefined;
  server.use(
    http.post('*/v1/connections', async ({ request }) => {
      sent = (await request.clone().json()) as typeof sent;
      return undefined;
    }),
  );
  open();
  expect(await screen.findByText(/Bạn đang thêm nguồn/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'SQL Server' }));
  expect(screen.getByLabelText('Cổng')).toHaveValue(1433);
  // SQL Server's driver cannot verify a certificate: only require and disable are offered.
  fireEvent.click(screen.getByRole('button', { name: 'Mã hoá TLS' }));
  expect(screen.getAllByRole('option').map((o) => o.textContent?.trim())).toEqual([
    'Bắt buộc, không xác minh chứng chỉ',
    'Tắt',
  ]);
  fireEvent.click(screen.getByRole('option', { name: 'Tắt' }));
  type('Tên kết nối', 'ERP');
  type('Máy chủ', 'erp-db.noibo');
  type('Tài khoản', 'agent_ro');
  // What the database team prepares is folded, and speaks of the address typed.
  fireEvent.click(screen.getByRole('button', { name: 'Cần chuẩn bị gì từ đội quản trị CSDL?' }));
  expect(
    screen.getByText('· Mở cổng từ máy chủ Data Agent tới erp-db.noibo:1433'),
  ).toBeInTheDocument();
  save();
  await waitFor(() =>
    expect(app.navigate).toHaveBeenCalledWith(
      'data',
      'CONNECT',
      expect.stringMatching(/^conn-new/),
      { query: { from: '' } },
    ),
  );
  expect(sent).toMatchObject({ kind: 'sqlserver', sslmode: 'disable' });
});

it('stays on a failed test, and the next try edits the same connection', async () => {
  const made: unknown[] = [];
  const patched: unknown[] = [];
  server.use(
    http.post('*/v1/connections', async ({ request }) => {
      made.push(await request.clone().json());
      return undefined;
    }),
    http.patch('*/v1/connections/:id', async ({ request }) => {
      patched.push(await request.clone().json());
      return undefined;
    }),
  );
  open();
  await screen.findByLabelText('Tên kết nối');
  type('Tên kết nối', 'Thẻ');
  type('Máy chủ', 'card-db.noibo');
  type('Tài khoản', 'agent_ro');
  save();
  await waitFor(() => expect(app.navigate).toHaveBeenCalled());
  const [, page, id, options] = app.navigate.mock.calls[0];
  expect([page, options]).toEqual(['CONNECTION_SETUP', { replace: true }]);

  // As the router would: the page opens again on the connection it made.
  cleanup();
  app.navigate.mockReset();
  app.routeId = id;
  open();
  expect(await screen.findByText(/Không kết nối được/)).toBeInTheDocument();
  expect(
    screen.getByText('agent_ro có quyền INSERT, UPDATE trên CARD.CARD_LIMITS'),
  ).toBeInTheDocument();
  type('Máy chủ', 'dung.noibo');
  type('Tài khoản', 'agent_ro');
  type('Mật khẩu', 'mk');
  save();
  await waitFor(
    () =>
      expect(app.navigate).toHaveBeenCalledWith('data', 'CONNECTIONS', id, {
        query: { from: '' },
      }),
    { timeout: 4000 },
  );
  expect(made).toHaveLength(1);
  expect(patched).toEqual([
    { host: 'dung.noibo', credentials: { username: 'agent_ro', password: 'mk' } },
  ]);
});

it('keeps the connection it made when its test does not answer, and tests it again as it is', async () => {
  let tests = 0;
  server.use(
    http.post('*/v1/connections/:action', () => {
      tests += 1;
      return tests === 1 ? HttpResponse.error() : undefined;
    }),
  );
  open();
  await screen.findByLabelText('Tên kết nối');
  type('Tên kết nối', 'Kho mới');
  type('Máy chủ', 'moi.noibo');
  type('Tài khoản', 'agent_ro');
  save();
  await waitFor(() => expect(app.navigate).toHaveBeenCalled());
  const [, page, id, options] = app.navigate.mock.calls[0];
  expect([page, options]).toEqual(['CONNECTION_SETUP', { replace: true }]);

  cleanup();
  app.navigate.mockReset();
  app.routeId = id;
  open();
  // Nothing changed, nothing to save: the button tests the connection again.
  await screen.findByRole('heading', { name: 'Sửa Kho mới' });
  save();
  await waitFor(() =>
    expect(app.navigate).toHaveBeenCalledWith('data', 'CONNECTIONS', id, {
      query: { from: '' },
    }),
  );
  expect(tests).toBe(2);
});

it('asks for the account again when the host changes, and sends only what changed', async () => {
  app.routeId = 'conn-core';
  let sent: unknown;
  server.use(
    http.patch('*/v1/connections/:id', async ({ request }) => {
      sent = await request.clone().json();
      return undefined;
    }),
  );
  open();
  expect(await screen.findByRole('heading', { name: 'Sửa Core banking' })).toBeInTheDocument();
  // The kind of a connection is not changed: only its own is listed, and not pressable.
  expect(screen.queryByRole('button', { name: 'MySQL' })).toBeNull();
  expect(screen.getByText('Đang lưu một tài khoản; để trống nếu không đổi.')).toBeInTheDocument();
  type('Máy chủ', 'new-db.noibo');
  expect(await screen.findByText(/Đổi máy chủ hoặc cổng thì phải nhập lại/)).toBeInTheDocument();
  expect(screen.getByText(/1 nguồn đang dùng kết nối này sẽ tạm dừng/)).toBeInTheDocument();
  save();
  expect(await screen.findByText('Nhập tài khoản.')).toBeInTheDocument();
  expect(sent).toBeUndefined();

  type('Tài khoản', 'agent_ro');
  type('Mật khẩu', 'mat-khau-moi');
  save();
  await waitFor(() =>
    expect(sent).toEqual({
      host: 'new-db.noibo',
      credentials: { username: 'agent_ro', password: 'mat-khau-moi' },
    }),
  );
});

it('never saves over a change someone made while the page was open', async () => {
  app.routeId = 'conn-core';
  const sent: (string | null)[] = [];
  server.use(
    http.patch('*/v1/connections/:id', ({ request }) => {
      sent.push(request.headers.get('If-Match'));
      return HttpResponse.json(
        { title: 'precondition_failed', status: 412, code: 'precondition_failed', detail: 'x' },
        { status: 412, headers: { 'Content-Type': 'application/problem+json' } },
      );
    }),
  );
  open();
  await screen.findByText('Đang lưu một tài khoản; để trống nếu không đổi.');
  type('Tên kết nối', 'Core mới');
  for (const times of [1, 2]) {
    save();
    await waitFor(() => expect(sent).toHaveLength(times));
    expect(await screen.findByText(/Người khác vừa sửa kết nối này/)).toBeInTheDocument();
  }
  // The second try too carries the version the page was read at, not one read since.
  expect(sent).toEqual(['"2026-10-01T09:00:00+07:00"', '"2026-10-01T09:00:00+07:00"']);
});
