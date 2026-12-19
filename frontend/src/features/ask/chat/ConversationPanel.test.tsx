import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../../design-system/Toast';
import { setDataSpace } from '../../../lib/v1/client';
import { queryClient } from '../../../lib/v1/queryClient';
import type { Conversation } from '../../../lib/v1/questions';
import { createQuestionHandlers } from '../../../mocks/questions';
import { ConversationPanel } from './ConversationPanel';

vi.mock('../../../AppStateContext', () => ({
  useAppState: () => ({ navigate: vi.fn(), spaceScope: undefined }),
}));

const conversation = (id: string, title: string, extra: Partial<Conversation> = {}) => {
  const at = new Date().toISOString();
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
    question_count: 1,
    running: false,
    ...extra,
  } as Conversation;
};

const server = setupServer();
const requested: string[] = [];
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  setDataSpace('ds-rr');
  requested.length = 0;
  server.events.on('request:start', ({ request }) => requested.push(request.url));
  server.use(
    ...createQuestionHandlers([
      conversation('c-pin', 'Ghim: tồn kho', { pinned_at: new Date().toISOString() }),
      conversation('c-today', 'Doanh thu hôm nay'),
      conversation('c-run', 'Đang chạy việc', { running: true }),
      conversation('c-ws', 'Có phiên', { workspace_id: 'ws-1' }),
      conversation('c-north', 'Doanh số miền bắc'),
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

const renderPanel = (onOpen = vi.fn()) =>
  render(
    <ToastProvider>
      <ConversationPanel activeId={null} onNew={vi.fn()} onOpen={onOpen} />
    </ToastProvider>,
  );

const rowOf = (title: string) => screen.getByText(title).closest('li') as HTMLElement;

describe('ConversationPanel', () => {
  it('lists pinned ones first and not again under Hôm nay', async () => {
    renderPanel();
    await screen.findByText('Ghim: tồn kho');
    const headings = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent);
    expect(headings).toEqual(['Đã ghim', 'Hôm nay']);
    expect(screen.getAllByText('Ghim: tồn kho')).toHaveLength(1);
  });

  it('marks a running row and a row in a session', async () => {
    renderPanel();
    await screen.findByText('Đang chạy việc');
    expect(within(rowOf('Đang chạy việc')).getByLabelText('Đang chạy')).toBeInTheDocument();
    expect(within(rowOf('Có phiên')).getByText('Phiên')).toBeInTheDocument();
  });

  it('renames in place: Enter saves, Esc keeps the old title', async () => {
    renderPanel();
    await screen.findByText('Doanh thu hôm nay');
    const rename = async (title: string) => {
      fireEvent.click(within(rowOf(title)).getByRole('button', { name: /Tác vụ/ }));
      fireEvent.click(await screen.findByRole('menuitem', { name: 'Đổi tên' }));
      return screen.findByRole('textbox', { name: 'Tên cuộc trò chuyện' });
    };
    let box = await rename('Doanh thu hôm nay');
    fireEvent.change(box, { target: { value: 'Tên mới' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(await screen.findByText('Tên mới')).toBeInTheDocument();

    box = await rename('Tên mới');
    fireEvent.change(box, { target: { value: 'Bỏ đi' } });
    fireEvent.keyDown(box, { key: 'Escape' });
    expect(screen.getByText('Tên mới')).toBeInTheDocument();
    expect(screen.queryByText('Bỏ đi')).not.toBeInTheDocument();
  });

  it('commits a rename once: Enter then a blur with the stale draft saves a single time, Esc never', async () => {
    const patches: string[] = [];
    server.events.on('request:start', ({ request }) => {
      if (request.method === 'PATCH') patches.push(request.url);
    });
    renderPanel();
    await screen.findByText('Doanh thu hôm nay');
    const edit = async (title: string) => {
      fireEvent.click(within(rowOf(title)).getByRole('button', { name: /Tác vụ/ }));
      fireEvent.click(await screen.findByRole('menuitem', { name: 'Đổi tên' }));
      return screen.findByRole('textbox', { name: 'Tên cuộc trò chuyện' });
    };
    // One act: the input is still mounted, with its handlers' closure, when the blur arrives.
    let box = await edit('Doanh thu hôm nay');
    fireEvent.change(box, { target: { value: 'Một lần' } });
    act(() => {
      fireEvent.keyDown(box, { key: 'Enter' });
      fireEvent.blur(box);
    });
    await screen.findByText('Một lần');
    expect(patches).toHaveLength(1);

    box = await edit('Một lần');
    fireEvent.change(box, { target: { value: 'Không lưu' } });
    act(() => {
      fireEvent.keyDown(box, { key: 'Escape' });
      fireEvent.blur(box);
    });
    expect(patches).toHaveLength(1);
    expect(screen.queryByText('Không lưu')).not.toBeInTheDocument();
  });

  it('keeps the empty text while a refetch of an empty list is in flight', async () => {
    server.use(...createQuestionHandlers([]));
    renderPanel();
    expect(await screen.findByText('Chưa có cuộc trò chuyện nào.')).toBeInTheDocument();
    let release = () => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    server.use(
      http.get('*/v1/conversations', async () => {
        await held;
        return HttpResponse.json({ items: [], next_page_token: '' });
      }),
    );
    const refetch = queryClient.refetchQueries({ queryKey: ['v1', 'ds-rr', 'conversations'] });
    await waitFor(() => expect(queryClient.isFetching()).toBeGreaterThan(0));
    await act(async () => {});
    expect(screen.getByText('Chưa có cuộc trò chuyện nào.')).toBeInTheDocument();
    expect(screen.queryByRole('status', { name: 'Đang tải' })).not.toBeInTheDocument();
    release();
    await act(async () => {
      await refetch;
    });
    expect(screen.getByText('Chưa có cuộc trò chuyện nào.')).toBeInTheDocument();
  });

  it('deletes with an undo toast that brings the row back', async () => {
    renderPanel();
    await screen.findByText('Doanh thu hôm nay');
    fireEvent.click(within(rowOf('Doanh thu hôm nay')).getByRole('button', { name: /Tác vụ/ }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Xoá' }));
    await waitFor(() => expect(screen.queryByText('Doanh thu hôm nay')).not.toBeInTheDocument());
    fireEvent.click(await screen.findByRole('button', { name: 'Hoàn tác' }));
    expect(await screen.findByText('Doanh thu hôm nay')).toBeInTheDocument();
  });

  it('searches after 250 ms through ?q=', async () => {
    renderPanel();
    await screen.findByText('Doanh số miền bắc');
    fireEvent.change(screen.getByRole('searchbox', { name: 'Tìm cuộc trò chuyện' }), {
      target: { value: 'miền bắc' },
    });
    await waitFor(() =>
      expect(requested.some((url) => url.includes('q=mi%E1%BB%81n+b%E1%BA%AFc'))).toBe(true),
    );
    await waitFor(() => expect(screen.queryByText('Doanh thu hôm nay')).not.toBeInTheDocument());
    expect(screen.getByText('Doanh số miền bắc')).toBeInTheDocument();
  });

  it('links Tất cả to the conversations page', async () => {
    renderPanel();
    expect(await screen.findByRole('link', { name: 'Tất cả' })).toHaveAttribute(
      'href',
      '/analyst/conversations',
    );
  });
});
