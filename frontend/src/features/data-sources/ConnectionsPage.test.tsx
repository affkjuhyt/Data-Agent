/** Dữ liệu › Kết nối against the v1 mock: find, delete, and the ways to the setup page and Thêm nguồn. */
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

it('opens the setup page to make or edit one, and adds a source from a connection', async () => {
  await open();
  fireEvent.click(screen.getByRole('button', { name: 'Tạo kết nối' }));
  expect(app.navigate).toHaveBeenLastCalledWith('data', 'CONNECTION_SETUP', undefined, {
    query: { from: 'connections' },
  });
  await menuOf('Core banking', 'Sửa');
  expect(app.navigate).toHaveBeenLastCalledWith('data', 'CONNECTION_SETUP', 'conn-core', {
    query: { from: 'connections' },
  });
  await menuOf('Core banking', 'Thêm nguồn từ kết nối này');
  expect(app.navigate).toHaveBeenLastCalledWith('data', 'CONNECT', 'conn-core');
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
