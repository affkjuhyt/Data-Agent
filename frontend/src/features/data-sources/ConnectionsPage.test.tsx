/** Dữ liệu › Kết nối against the v1 mock: find, delete, and an address that takes its account along. */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';
import type { RailGroup } from '../../components/shell/areas';
import { useRailCounts } from '../../components/shell/useRailCounts';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import ConnectionsPage from './ConnectionsPage';

const app = vi.hoisted(() => ({
  navigate: vi.fn(),
  dataSpace: { id: 'ds-rui-ro-tin-dung', name: 'Rủi ro tín dụng' },
}));
vi.mock('../../AppStateContext', () => ({ useAppState: () => app }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.use(...createHandlers()));
afterEach(() => {
  cleanup();
  window.history.replaceState(null, '', '/');
  server.resetHandlers();
});
afterAll(() => server.close());

const open = async () => {
  render(
    <ToastProvider>
      <ConnectionsPage />
    </ToastProvider>,
  );
  await screen.findByRole('row', { name: 'Mở Core banking' });
};
const menuOf = async (name: string, item: string) => {
  fireEvent.click(screen.getByRole('button', { name: `Thao tác với ${name}` }));
  fireEvent.click(await screen.findByRole('menuitem', { name: item }));
};
const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

it('finds by host and deletes the free ones, naming what keeps the other', async () => {
  await open();
  for (const name of ['Core banking', 'Kho thẻ'])
    fireEvent.click(screen.getByRole('checkbox', { name: `Chọn ${name}` }));
  fireEvent.click(screen.getByRole('button', { name: 'Xoá' }));
  const confirm = await screen.findByRole('alertdialog', { name: 'Xoá 2 kết nối?' });
  fireEvent.click(within(confirm).getByRole('button', { name: 'Xoá' }));
  const kept = await screen.findByRole('alertdialog', { name: 'Xoá Core banking?' });
  expect(kept).toHaveTextContent('còn 1 nguồn dùng (Core banking)');
  fireEvent.click(within(kept).getByRole('button', { name: 'Huỷ' }));
  await waitFor(() => expect(screen.queryByRole('row', { name: 'Mở Kho thẻ' })).toBeNull());

  type('Tìm kết nối', 'edw');
  expect(screen.queryByRole('row', { name: 'Mở Core banking' })).toBeNull();
  expect(screen.getByRole('row', { name: 'Mở Kho tập đoàn' })).toBeInTheDocument();
});

it('asks for the account again when the host changes, and sends only what changed', async () => {
  let sent: unknown;
  server.use(
    http.patch('*/v1/connections/:id', async ({ request }) => {
      sent = await request.clone().json();
      return undefined;
    }),
  );
  await open();
  await menuOf('Core banking', 'Sửa');
  await screen.findByRole('dialog', { name: 'Sửa Core banking' });
  expect(
    await screen.findByText('Đang lưu một tài khoản; để trống nếu không đổi.'),
  ).toBeInTheDocument();
  type('Máy chủ', 'new-db.noibo');
  expect(await screen.findByText(/Đổi máy chủ hoặc cổng thì phải nhập lại/)).toBeInTheDocument();
  expect(screen.getByText(/1 nguồn đang dùng kết nối này sẽ tạm dừng/)).toBeInTheDocument();
  const save = screen.getByRole('button', { name: 'Lưu và kiểm tra' });
  fireEvent.click(save);
  expect(await screen.findByText('Nhập tài khoản.')).toBeInTheDocument();
  expect(sent).toBeUndefined();

  type('Tài khoản', 'agent_ro');
  type('Mật khẩu', 'mat-khau-moi');
  fireEvent.click(save);
  await waitFor(() =>
    expect(sent).toEqual({
      host: 'new-db.noibo',
      credentials: { username: 'agent_ro', password: 'mat-khau-moi' },
    }),
  );
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
});

it('creates a connection and tests it', async () => {
  await open();
  fireEvent.click(screen.getByRole('button', { name: 'Tạo kết nối' }));
  await screen.findByRole('dialog', { name: 'Tạo kết nối' });
  type('Tên', 'Kho mới');
  type('Máy chủ', 'moi.noibo');
  type('Tài khoản', 'agent_ro');
  fireEvent.click(screen.getByRole('button', { name: 'Lưu và kiểm tra' }));
  expect(await screen.findByText('Kho mới: kết nối được.')).toBeInTheDocument();
  expect(await screen.findByRole('row', { name: 'Mở Kho mới' })).toHaveTextContent('Kết nối được');
});

it("only shows another Data Space's shared connection", async () => {
  await open();
  fireEvent.click(screen.getByRole('row', { name: 'Mở Kho tập đoàn' }));
  const panel = await screen.findByRole('complementary', { name: 'Chi tiết kết nối' });
  expect(await within(panel).findByText('2 nguồn thuộc Data Space khác.')).toBeInTheDocument();
  expect(within(panel).queryByRole('button', { name: 'Sửa' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Thao tác với Kho tập đoàn' }));
  await screen.findByRole('menuitem', { name: 'Xem chi tiết' });
  expect(screen.queryByRole('menuitem', { name: 'Xoá' })).toBeNull();
});

it('never saves over a change someone made while the form was open', async () => {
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
  await open();
  await menuOf('Core banking', 'Sửa');
  await screen.findByText('Đang lưu một tài khoản; để trống nếu không đổi.');
  type('Tên', 'Core mới');
  for (const times of [1, 2]) {
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và kiểm tra' }));
    await waitFor(() => expect(sent).toHaveLength(times));
    expect(await screen.findByText(/Người khác vừa sửa kết nối này/)).toBeInTheDocument();
  }
  // The second try too carries the version the form was read at, not one read since.
  expect(sent).toEqual(['"2026-10-01T09:00:00+07:00"', '"2026-10-01T09:00:00+07:00"']);
});

it('brings the sidebar count down with a delete', async () => {
  const rail = [{ items: [{ id: 'CONNECTIONS' }] }] as RailGroup[];
  const Count = () => <output>{useRailCounts('data', rail).CONNECTIONS}</output>;
  render(<Count />);
  await open();
  await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('3'));
  await menuOf('Kho thẻ', 'Xoá');
  const confirm = await screen.findByRole('alertdialog', { name: 'Xoá Kho thẻ?' });
  fireEvent.click(within(confirm).getByRole('button', { name: 'Xoá' }));
  await waitFor(() => expect(screen.getByText('2', { selector: 'output' })).toBeInTheDocument());
});
