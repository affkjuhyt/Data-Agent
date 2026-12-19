import userEvent from '@testing-library/user-event';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { setDataSpace } from '../../lib/v1/client';
import { queryClient } from '../../lib/v1/queryClient';
import type { Conversation } from '../../lib/v1/questions';
import { createQuestionHandlers } from '../../mocks/questions';
import ConversationsPage from './ConversationsPage';

const navigate = vi.fn();
vi.mock('../../AppStateContext', () => ({
  useAppState: () => ({ navigate, spaceScope: undefined }),
}));

const conversation = (id: string, title: string, extra: Partial<Conversation> = {}) => {
  const at = '2026-12-18T03:00:00Z';
  return {
    id,
    data_space_id: 'ds',
    api_client_id: null,
    channel: 'web',
    title,
    workspace_id: null,
    last_question_at: at,
    created_at: at,
    updated_at: at,
    pinned_at: null,
    deleted_at: null,
    question_count: 3,
    running: false,
    ...extra,
  } as Conversation;
};

const server = setupServer();
const requested: URL[] = [];
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  setDataSpace('ds-rr');
  requested.length = 0;
  navigate.mockClear();
  server.events.on('request:start', ({ request }) => requested.push(new URL(request.url)));
  server.use(
    ...createQuestionHandlers([
      conversation('c-1', 'Doanh thu hôm nay', { workspace_id: 'ws-1' }),
      conversation('c-2', 'Tồn kho tháng 11'),
      conversation('c-3', 'Đã bỏ', { deleted_at: '2026-12-18T04:00:00Z' }),
      conversation('c-4', 'Gọi từ api', { channel: 'api' }),
    ]),
  );
});
afterEach(() => {
  server.resetHandlers();
  server.events.removeAllListeners();
  queryClient.clear();
  setDataSpace(null);
});
afterAll(() => server.close());

const renderPage = () =>
  render(
    <ToastProvider>
      <ConversationsPage />
    </ToastProvider>,
  );

const lastList = () => requested.filter((url) => url.pathname.endsWith('/v1/conversations')).at(-1);

describe('ConversationsPage', () => {
  it('shows the columns and the count', async () => {
    renderPage();
    await screen.findByText('Doanh thu hôm nay');
    for (const header of ['Tiêu đề', 'Số câu', 'Lần hỏi cuối', 'Kênh', 'Phiên'])
      expect(screen.getByRole('columnheader', { name: new RegExp(header) })).toBeInTheDocument();
    expect(screen.getByText(/Tìm thấy/).textContent).toContain('3 / 3 hội thoại');
  });

  it('asks for deleted ones and offers only Mở and Khôi phục on them', async () => {
    renderPage();
    await screen.findByText('Doanh thu hôm nay');
    fireEvent.click(screen.getByRole('radio', { name: 'Đã xoá' }));
    await screen.findByText('Đã bỏ');
    expect(lastList()?.searchParams.get('state')).toBe('deleted');
    fireEvent.click(screen.getByRole('button', { name: 'Thao tác với Đã bỏ' }));
    expect(screen.getAllByRole('menuitem').map((item) => item.textContent)).toEqual([
      'Mở',
      'Khôi phục',
    ]);
  });

  it('sends the channel filter to the server', async () => {
    renderPage();
    await screen.findByText('Doanh thu hôm nay');
    fireEvent.click(screen.getByRole('button', { name: 'Kênh', expanded: false }));
    fireEvent.click(screen.getByRole('option', { name: 'API' }));
    await screen.findByText('Gọi từ api');
    expect(lastList()?.searchParams.getAll('channel')).toEqual(['api']);
  });

  it('deletes the chosen rows after a confirm and says how many', async () => {
    renderPage();
    await screen.findByText('Doanh thu hôm nay');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Chọn Doanh thu hôm nay' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Chọn Tồn kho tháng 11' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xoá' }));
    const dialog = await screen.findByRole('alertdialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xoá' }));
    await waitFor(() => expect(screen.queryByText('Doanh thu hôm nay')).not.toBeInTheDocument());
    expect(screen.queryByText('Tồn kho tháng 11')).not.toBeInTheDocument();
    expect(await screen.findByText(/Đã xoá 2 hội thoại/)).toBeInTheDocument();
  });

  it('searches on the server and keeps a row matched by its content', async () => {
    server.use(
      http.get('*/v1/conversations', ({ request }) => {
        const q = new URL(request.url).searchParams.get('q');
        return HttpResponse.json({
          items: q
            ? [conversation('c-9', 'Báo cáo quý')]
            : [conversation('c-1', 'Doanh thu hôm nay')],
          next_page_token: '',
        });
      }),
    );
    renderPage();
    await screen.findByText('Doanh thu hôm nay');
    fireEvent.change(screen.getByRole('textbox', { name: 'Tìm hội thoại' }), {
      target: { value: 'chi nhánh Huế' },
    });
    await screen.findByText('Báo cáo quý');
    expect(lastList()?.searchParams.get('q')).toBe('chi nhánh Huế');
  });

  it('loads more with the page token', async () => {
    server.use(
      http.get('*/v1/conversations', ({ request }) => {
        const token = new URL(request.url).searchParams.get('page_token');
        return HttpResponse.json(
          token
            ? { items: [conversation('c-2', 'Trang hai')], next_page_token: '' }
            : { items: [conversation('c-1', 'Trang một')], next_page_token: 'next' },
        );
      }),
    );
    renderPage();
    await screen.findByText('Trang một');
    fireEvent.click(screen.getByRole('button', { name: 'Tải thêm' }));
    await screen.findByText('Trang hai');
    expect(lastList()?.searchParams.get('page_token')).toBe('next');
  });

  it('sends the dates as bounds, the end day closed by the next day', async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText('Doanh thu hôm nay');
    const segments = screen.getAllByRole('spinbutton');
    await user.click(segments[0]);
    await user.keyboard('01012026');
    await user.click(segments[3]);
    await user.keyboard('31012026');
    await waitFor(() => expect(lastList()?.searchParams.get('to')).not.toBeNull());
    const params = lastList()?.searchParams;
    expect(params?.get('from')).toBe('2026-01-01T00:00:00+07:00');
    expect(params?.get('to')).toBe('2026-02-01T00:00:00+07:00');
  });

  it('sends the pin filter', async () => {
    renderPage();
    await screen.findByText('Doanh thu hôm nay');
    fireEvent.click(screen.getByRole('button', { name: 'Ghim', expanded: false }));
    fireEvent.click(screen.getByRole('option', { name: 'Đã ghim' }));
    await waitFor(() => expect(lastList()?.searchParams.get('pinned')).toBe('true'));
  });

  it('opens a conversation in Agent Chat', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Thao tác với Tồn kho tháng 11' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Mở' }));
    expect(navigate).toHaveBeenCalledWith('analyst', 'ASK', 'c-2');
  });
});
