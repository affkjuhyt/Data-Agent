/**
 * Connect step 5 in ingest mode: "Lưu và bắt đầu" makes one load job per chosen table in the Data
 * Space it is assigned to, with the cursor, schedule, lag and schema-change choice of the step,
 * and skips a table that already has its job there (a flow resumed after a reload mid-save).
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import ConnectPage from './ConnectPage';

const app = vi.hoisted(() => ({ navigate: vi.fn(), routeId: 'oracle' as string | undefined }));
vi.mock('../../AppStateContext', () => ({ useAppState: () => app }));

const SPACE = 'ds-rui-ro-tin-dung';
const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.use(...createHandlers()));
afterEach(() => {
  window.sessionStorage.clear();
  server.resetHandlers();
  app.navigate.mockReset();
});
afterAll(() => server.close());

const pick = (combobox: string, option: string) => {
  fireEvent.click(screen.getByRole('button', { name: combobox }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};

it('saves an ingest source with one load job per table, skipping one already made', async () => {
  let activated: Record<string, unknown> | undefined;
  const made: { space: string | null; body: Record<string, unknown> }[] = [];
  server.use(
    // The scanned tables: personal columns already confirmed, card_accounts offers a cursor.
    http.get('*/v1/datasets/:id', ({ params }) =>
      HttpResponse.json({
        id: String(params.id),
        columns: [],
        cursor_candidates:
          params.id === 'src-new-1-t1'
            ? [{ name: 'updated_at', data_type: 'timestamp', hint: null }]
            : [],
      }),
    ),
    http.post('*/v1/sources/:action', async ({ params, request }) => {
      if (!String(params.action).endsWith(':activate')) return undefined;
      activated = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json({ id: 'src-new-1' });
    }),
    http.get('*/v1/jobs', () =>
      HttpResponse.json({
        items: [{ id: 'job-old', source_id: 'src-new-1', source_object: 'dbo.card_limits' }],
        next_page_token: '',
      }),
    ),
    http.post('*/v1/sources/:id/jobs', async ({ request }) => {
      made.push({
        space: request.headers.get('X-Data-Space'),
        body: (await request.json()) as Record<string, unknown>,
      });
      return HttpResponse.json({ id: `job-${made.length}` }, { status: 201 });
    }),
  );
  render(
    <ToastProvider>
      <ConnectPage />
    </ToastProvider>,
  );
  await screen.findByRole('heading', { name: 'Kết nối Oracle' });
  fireEvent.change(screen.getByLabelText('Tên hiển thị'), { target: { value: 'Thẻ' } });
  fireEvent.change(screen.getByLabelText('Máy chủ'), { target: { value: 'card-db.noibo' } });
  fireEvent.change(screen.getByLabelText('Tài khoản'), { target: { value: 'agent_ro' } });
  const check = screen.getByRole('button', { name: 'Kiểm tra' });
  await waitFor(() => expect(check).not.toHaveAttribute('aria-disabled', 'true'));
  fireEvent.click(check);
  await screen.findByText('Kết quả kiểm tra');
  fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra lại' }));
  const choose = screen.getByRole('button', { name: 'Chọn dữ liệu' });
  await waitFor(() => expect(choose).not.toHaveAttribute('aria-disabled', 'true'));
  fireEvent.click(choose);
  fireEvent.click(await screen.findByRole('checkbox', { name: /card_accounts/ }));
  fireEvent.click(screen.getByRole('checkbox', { name: /card_limits/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Gán Data Space' }));

  for (const table of ['dbo.card_accounts', 'dbo.card_limits']) {
    await waitFor(() =>
      expect(screen.getByRole('button', { name: `Data Space của ${table}` })).toBeInTheDocument(),
    );
    fireEvent.click(screen.getByRole('button', { name: `Data Space của ${table}` }));
    fireEvent.click(await screen.findByRole('option', { name: 'Rủi ro tín dụng' }));
    fireEvent.keyDown(screen.getByRole('listbox'), { key: 'Escape' });
    fireEvent.click(screen.getByRole('button', { name: `Người phụ trách ${table}` }));
    fireEvent.click((await screen.findAllByRole('option'))[0]);
  }
  // The suggested cursor is chosen; a table without one is read whole.
  await waitFor(() =>
    expect(
      screen.getByRole('button', { name: 'Nạp tăng dần theo của dbo.card_accounts' }),
    ).toHaveTextContent('updated_at'),
  );
  expect(
    screen.getByRole('button', { name: 'Nạp tăng dần theo của dbo.card_limits' }),
  ).toHaveTextContent('Toàn bảng');
  expect(screen.getByText(/Tạo 2 job nạp · nạp lần đầu ngay/)).toBeInTheDocument();
  pick('Lịch nạp', 'Mỗi giờ');
  pick('Cảnh báo trễ', 'Trễ quá 8 giờ');
  pick('Khi cấu trúc thay đổi', 'Nạp tiếp và báo người phụ trách');

  const save = screen.getByRole('button', { name: 'Lưu và bắt đầu' });
  await waitFor(() => expect(save).not.toHaveAttribute('aria-disabled', 'true'));
  fireEvent.click(save);
  await waitFor(() => expect(app.navigate).toHaveBeenCalledWith('data', 'SOURCE', 'src-new-1'));

  expect(activated).not.toHaveProperty('on_schema_change');
  // card_limits already has its job: only card_accounts gets one, in the Data Space it went to.
  expect(made).toEqual([
    {
      space: SPACE,
      body: expect.objectContaining({
        source_object: 'dbo.card_accounts',
        mode: 'incremental',
        cursor_column: 'updated_at',
        schedule_cron: '0 * * * *',
        freshness_sla: 'PT8H',
        on_schema_change: 'continue_and_notify',
      }),
    },
  ]);
});
