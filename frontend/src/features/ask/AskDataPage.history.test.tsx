import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { HttpResponse, delay, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { setDataSpace } from '../../lib/v1/client';
import { queryClient } from '../../lib/v1/queryClient';
import { listConversations, type Conversation } from '../../lib/v1/questions';
import { createQuestionHandlers } from '../../mocks/questions';
import AskDataPage from './AskDataPage';

const route = vi.hoisted(() => ({ id: undefined as string | undefined }));

vi.mock('../../AppStateContext', () => ({
  useAppState: () => ({
    user: { id: 'u1', name: 'Yến' },
    navigate: vi.fn(),
    routeId: route.id,
    spaceScope: undefined,
  }),
}));

const at = '2026-12-19T00:00:00Z';
const deleted = {
  id: 'c-gone',
  data_space_id: 'ds',
  api_client_id: null,
  channel: 'web',
  title: 'Đã xoá nhầm',
  workspace_id: null,
  last_question_at: at,
  created_at: at,
  updated_at: at,
  pinned_at: null,
  deleted_at: at,
  question_count: 1,
  running: false,
} as Conversation;

const problem = (status: number, code: string, detail?: string) =>
  HttpResponse.json(
    { type: 'about:blank', title: code, status, code, ...(detail ? { detail } : {}) },
    { status, headers: { 'Content-Type': 'application/problem+json' } },
  );

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'bypass' }));
beforeEach(() => {
  route.id = undefined;
  setDataSpace('ds-rr');
  server.use(...createQuestionHandlers([deleted]));
});
afterEach(() => {
  server.resetHandlers();
  queryClient.clear();
  setDataSpace(null);
});
afterAll(() => server.close());

const renderPage = () =>
  render(
    <ToastProvider>
      <AskDataPage />
    </ToastProvider>,
  );

const panel = () => screen.getByRole('navigation', { name: 'Cuộc trò chuyện' });

const ask = (text: string) => {
  const box = screen.getByPlaceholderText(/Hỏi về dữ liệu/);
  fireEvent.change(box, { target: { value: text } });
  fireEvent.keyDown(box, { key: 'Enter' });
};

describe('AskDataPage and the conversation history', () => {
  it('Khôi phục waits for the restore before reopening the thread', async () => {
    route.id = 'c-gone';
    let restored = false;
    server.use(
      http.post('*/v1/conversations/:idRestore', async () => {
        await delay(200);
        restored = true;
        return HttpResponse.json({ ...deleted, deleted_at: null });
      }),
      http.get('*/v1/conversations/:id', () =>
        restored
          ? HttpResponse.json({
              ...deleted,
              deleted_at: null,
              user_id: 'u1',
              turns: [
                {
                  question_id: 'q-1',
                  seq: 1,
                  text: 'Câu đã hỏi trước',
                  status: 'answered',
                  answer_id: null,
                  received_at: at,
                  answered_at: at,
                },
              ],
            })
          : problem(410, 'gone'),
      ),
    );
    renderPage();
    expect(await screen.findByText('Hội thoại này đã xoá')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Khôi phục' }));
    expect(await screen.findAllByText('Câu đã hỏi trước')).not.toHaveLength(0);
    expect(screen.queryByText('Hội thoại này đã xoá')).not.toBeInTheDocument();
  });

  it('a failed restore says why and keeps the notice', async () => {
    route.id = 'c-gone';
    server.use(
      http.post('*/v1/conversations/:idRestore', () => problem(503, 'unavailable', 'Thử lại sau.')),
    );
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Khôi phục' }));
    expect(await screen.findByText('Không khôi phục được: Thử lại sau.')).toBeInTheDocument();
    expect(screen.getByText('Hội thoại này đã xoá')).toBeInTheDocument();
  });

  it('the panel reads the list again once a question is sent', async () => {
    renderPage();
    expect(await within(panel()).findByText('Chưa có cuộc trò chuyện nào.')).toBeInTheDocument();
    ask('Doanh thu tháng 9?');
    expect(await within(panel()).findByText('Doanh thu tháng 9?')).toBeInTheDocument();
  });

  it('deleting the open conversation from the panel leaves its thread', async () => {
    renderPage();
    await within(panel()).findByText('Chưa có cuộc trò chuyện nào.');
    ask('Tồn kho cuối kỳ?');
    const title = await within(panel()).findByText('Tồn kho cuối kỳ?');
    expect(screen.queryByText('Xin chào Yến')).not.toBeInTheDocument();
    const row = title.closest('li') as HTMLElement;
    fireEvent.click(within(row).getByRole('button', { name: /Tác vụ/ }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Xoá' }));
    expect(await screen.findByText('Xin chào Yến')).toBeInTheDocument();
    await waitFor(() =>
      expect(within(panel()).queryByText('Tồn kho cuối kỳ?')).not.toBeInTheDocument(),
    );
  });

  it('a question goes as its chips say, keeps their labels, and has them when reopened', async () => {
    const user = userEvent.setup();
    const sent: Record<string, unknown>[] = [];
    server.use(
      http.post('*/v1/questions', async ({ request }) => {
        sent.push((await request.clone().json()) as Record<string, unknown>);
      }),
    );
    const page = renderPage();
    const plus = () => screen.getByRole('button', { name: 'Thêm vào câu hỏi' });
    await user.click(plus());
    await user.click(screen.getByRole('menuitemcheckbox', { name: 'Trả lời kỹ' }));
    await user.click(plus());
    await user.click(screen.getByRole('menuitem', { name: 'Cách đọc dữ liệu' }));
    await user.click(await screen.findByRole('menuitemradio', { name: 'Số đã chốt của kỳ' }));
    ask('Doanh thu quý 3?');
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ answer_depth: 'careful', knowledge_mode: 'period_close' });
    expect(sent[0]).not.toHaveProperty('knowledge_at');
    const labels = (question: string) =>
      within(screen.getByText(question, { selector: 'p' }).parentElement as HTMLElement);
    expect(labels('Doanh thu quý 3?').getByText('Kỹ')).toBeInTheDocument();
    expect(labels('Doanh thu quý 3?').getByText('Số đã chốt')).toBeInTheDocument();
    // The chips stay for the next question until removed.
    expect(screen.getByRole('button', { name: 'Bỏ Số đã chốt' })).toBeInTheDocument();

    const { items } = await listConversations();
    page.unmount();
    route.id = items[0].id;
    renderPage();
    await screen.findByText('Doanh thu quý 3?', { selector: 'p' });
    expect(labels('Doanh thu quý 3?').getByText('Số đã chốt')).toBeInTheDocument();
    expect(labels('Doanh thu quý 3?').getByText('Kỹ')).toBeInTheDocument();
  });
});
