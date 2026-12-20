import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { setDataSpace } from '../../lib/v1/client';
import type { FeedbackRow } from '../../lib/v1/feedback';
import { queryClient } from '../../lib/v1/queryClient';
import { createFeedbackHandlers } from '../../mocks/feedback';
import FeedbackPage from './FeedbackPage';

const navigate = vi.fn();
let routeId: string | undefined;
vi.mock('../../AppStateContext', () => ({
  useAppState: () => ({
    navigate,
    routeId,
    openRequest: vi.fn(),
    user: { id: 'u-steward', name: 'Trần Minh' },
  }),
}));

const YESTERDAY = new Date(Date.now() - 86_400_000).toISOString();
const feedback = (id: string, extra: Partial<FeedbackRow> = {}): FeedbackRow => ({
  id,
  answer_id: `ans-${id}`,
  user_id: 'u-reader',
  rating: 'wrong',
  error_kind: 'wrong_period',
  expected_value: '16.351.550 USD',
  comment: 'Hỏi năm tài chính',
  status: 'in_review',
  reviewer_id: null,
  decided_at: null,
  reason: null,
  proposal_id: null,
  eval_item_id: null,
  created_at: YESTERDAY,
  updated_at: YESTERDAY,
  question: 'Doanh thu Internet năm 2013 là bao nhiêu?',
  answer_summary: 'Doanh thu Internet năm 2013 là 16.351.550,34 USD.',
  conversation_deleted: false,
  reporter_name: 'Lê Hoa',
  numbers_hidden: false,
  has_receipt: true,
  ...extra,
});

const ROWS = [
  feedback('f-1'),
  feedback('f-2', {
    rating: 'up',
    error_kind: null,
    expected_value: null,
    comment: null,
    status: 'open',
    question: 'Tồn kho cuối kỳ tháng 11?',
  }),
  feedback('f-3', {
    rating: 'down',
    error_kind: 'wrong_metric',
    status: 'open',
    question: 'Lãi gộp đại lý năm 2013?',
    conversation_deleted: true,
  }),
  feedback('f-mine', { user_id: 'u-steward', question: 'Câu tôi tự báo' }),
  feedback('f-confirmed', { status: 'confirmed', question: 'Số đơn hàng quý 3?' }),
  feedback('f-hidden', {
    rating: 'down',
    status: 'open',
    question: 'Doanh thu … tháng …?',
    expected_value: '…',
    numbers_hidden: true,
    has_receipt: false,
  }),
  feedback('f-old', {
    created_at: '2025-01-02T03:00:00Z',
    question: 'Câu hỏi của năm ngoái',
  }),
];
const OPEN_DOWN = 'Lãi gộp đại lý năm 2013?';

const server = setupServer();
const requests: { method: string; url: URL; body: unknown }[] = [];
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  setDataSpace('ds-aw');
  routeId = undefined;
  requests.length = 0;
  navigate.mockClear();
  server.events.on('request:start', async ({ request }) => {
    const body = request.method === 'GET' ? null : await request.clone().json();
    requests.push({ method: request.method, url: new URL(request.url), body });
  });
  server.use(
    ...createFeedbackHandlers(ROWS),
    http.get('*/v1/eval-sets', () =>
      HttpResponse.json({
        items: [
          { id: 'set-aw', name: 'Câu hỏi AdventureWorks', status: 'active' },
          { id: 'set-old', name: 'Bộ cũ', status: 'archived' },
        ],
        next_page_token: '',
      }),
    ),
    http.get('*/v1/inbox', () => HttpResponse.json({ items: [], next_page_token: '' })),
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
      <FeedbackPage />
    </ToastProvider>,
  );

const lastList = () =>
  requests.filter((r) => r.method === 'GET' && r.url.pathname.endsWith('/v1/feedback')).at(-1);
const writes = () => requests.filter((r) => r.method !== 'GET');

const openPanel = async (question: string) => {
  fireEvent.click(await screen.findByRole('row', { name: `Mở ${question}` }));
  return screen.findByRole('complementary', { name: 'Chi tiết phản hồi' });
};

describe('FeedbackPage', () => {
  it('shows counts and rows', async () => {
    renderPage();
    const counts = await screen.findByRole('group', { name: /Số phản hồi/ });
    await waitFor(() => expect(within(counts).getByText('Tốt').nextSibling).toHaveTextContent('1'));
    expect(within(counts).getByText('Chưa tốt').nextSibling).toHaveTextContent('2');
    expect(within(counts).getByText('Báo sai').nextSibling).toHaveTextContent('3');
    const row = screen.getByRole('row', { name: 'Mở Doanh thu Internet năm 2013 là bao nhiêu?' });
    expect(within(row).getByText('Báo sai')).toBeInTheDocument();
    expect(within(row).getByText('Sai kỳ')).toBeInTheDocument();
    expect(within(row).getByText('Đang xem xét')).toBeInTheDocument();
    expect(within(row).getByText('Lê Hoa')).toBeInTheDocument();
    expect(screen.getByText(/\(hội thoại đã xoá\)/)).toBeInTheDocument();
  });

  it('filters go to the server', async () => {
    renderPage();
    await screen.findByText('Tồn kho cuối kỳ tháng 11?');
    fireEvent.click(screen.getByRole('button', { name: 'Đánh giá', expanded: false }));
    fireEvent.click(screen.getByRole('option', { name: 'Báo sai' }));
    await waitFor(() =>
      expect(screen.queryByText('Tồn kho cuối kỳ tháng 11?')).not.toBeInTheDocument(),
    );
    expect(lastList()?.url.searchParams.get('rating')).toBe('wrong');
  });

  it('reject needs a reason', async () => {
    renderPage();
    const panel = await openPanel(OPEN_DOWN);
    fireEvent.click(within(panel).getByRole('button', { name: 'Từ chối' }));
    expect(await within(panel).findByText('Nhập lý do từ chối.')).toBeInTheDocument();
    expect(writes()).toEqual([]);

    fireEvent.change(within(panel).getByLabelText('Lý do từ chối'), {
      target: { value: 'Câu hỏi nói năm lịch' },
    });
    fireEvent.click(within(panel).getByRole('button', { name: 'Từ chối' }));
    await waitFor(() =>
      expect(writes().map((w) => w.body)).toEqual([
        { status: 'rejected', reason: 'Câu hỏi nói năm lịch' },
      ]),
    );
  });

  it('confirm and add sends PATCH then to-eval with the chosen set', async () => {
    renderPage();
    const panel = await openPanel(OPEN_DOWN);
    fireEvent.click(within(panel).getByRole('button', { name: 'Xác nhận và thêm vào bộ eval' }));
    const dialog = await screen.findByRole('dialog', { name: 'Thêm vào bộ eval' });
    fireEvent.click(within(dialog).getByRole('button', { name: /Bộ eval/, expanded: false }));
    const set = await screen.findByRole('option', { name: 'Câu hỏi AdventureWorks' });
    // An archived set takes no new item.
    expect(screen.queryByRole('option', { name: 'Bộ cũ' })).not.toBeInTheDocument();
    fireEvent.click(set);
    expect(within(dialog).getByLabelText('Đáp án')).toHaveValue('16.351.550 USD');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xác nhận và thêm' }));

    await waitFor(() => expect(writes()).toHaveLength(2));
    const [patch, toEval] = writes();
    expect(patch.method).toBe('PATCH');
    expect(patch.url.pathname).toMatch(/\/v1\/feedback\/f-3$/);
    expect(patch.body).toEqual({ status: 'confirmed' });
    expect(toEval.method).toBe('POST');
    expect(toEval.url.pathname).toMatch(/\/v1\/feedback\/f-3:to-eval$/);
    expect(toEval.body).toEqual({
      eval_set_id: 'set-aw',
      expected: '16.351.550 USD',
      expected_action: 'answer',
    });
  });

  it('a failed to-eval is retried without confirming twice', async () => {
    let refused = true;
    server.use(
      http.post('*/v1/feedback/:idToEval', () => {
        if (!refused) return HttpResponse.json({ id: 'item-1' }, { status: 202 });
        refused = false;
        return HttpResponse.json(
          { title: 'unavailable', status: 503, detail: 'Tạm dừng.' },
          { status: 503, headers: { 'Content-Type': 'application/problem+json' } },
        );
      }),
    );
    renderPage();
    const panel = await openPanel(OPEN_DOWN);
    fireEvent.click(within(panel).getByRole('button', { name: 'Xác nhận và thêm vào bộ eval' }));
    const dialog = await screen.findByRole('dialog', { name: 'Thêm vào bộ eval' });
    // The only open set is chosen already.
    expect((await within(dialog).findAllByText('Câu hỏi AdventureWorks')).length).toBeGreaterThan(
      0,
    );
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xác nhận và thêm' }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Chưa thêm được');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm' }));
    await waitFor(() => expect(writes().map((w) => w.method)).toEqual(['PATCH', 'POST', 'POST']));
  });

  it('a report in review is decided on its inbox request, not here', async () => {
    server.use(
      http.get('*/v1/inbox', ({ request }) => {
        const query = new URL(request.url).searchParams;
        const mine = query.get('subject_kind') === 'feedback' && query.get('subject_id') === 'f-1';
        return HttpResponse.json({
          items: mine
            ? [{ id: 'req-1', title: 'Câu trả lời bị báo sai', risk: 'medium', can_decide: true }]
            : [],
          next_page_token: '',
        });
      }),
    );
    renderPage();
    const panel = await openPanel('Doanh thu Internet năm 2013 là bao nhiêu?');
    expect(
      await within(panel).findByRole('button', { name: 'Xem và quyết định' }),
    ).toBeInTheDocument();
    expect(within(panel).getByText(/quyết ở yêu cầu đó/)).toBeInTheDocument();
    expect(within(panel).queryByRole('button', { name: 'Từ chối' })).not.toBeInTheDocument();
    expect(within(panel).queryByRole('button', { name: /^Xác nhận/ })).not.toBeInTheDocument();
  });

  it('a confirmed report is offered to the eval set alone', async () => {
    renderPage();
    const panel = await openPanel('Số đơn hàng quý 3?');
    fireEvent.click(within(panel).getByRole('button', { name: 'Thêm vào bộ eval' }));
    const dialog = await screen.findByRole('dialog', { name: 'Thêm vào bộ eval' });
    await within(dialog).findAllByText('Câu hỏi AdventureWorks');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm' }));
    await waitFor(() => expect(writes().map((w) => w.method)).toEqual(['POST']));
  });

  it('a decision pending disables confirm-and-add', async () => {
    let land: () => void = () => {};
    const landed = new Promise<void>((resolve) => (land = resolve));
    server.use(
      http.patch('*/v1/feedback/:id', async () => {
        await landed;
        return HttpResponse.json(feedback('f-3', { status: 'confirmed' }));
      }),
    );
    renderPage();
    const panel = await openPanel(OPEN_DOWN);
    fireEvent.click(within(panel).getByRole('button', { name: 'Xác nhận' }));
    await waitFor(() =>
      expect(
        within(panel).getByRole('button', { name: 'Xác nhận và thêm vào bộ eval' }),
      ).toHaveAttribute('aria-disabled', 'true'),
    );
    land();
  });

  it('a hidden figure is no answer key, and an answer without receipt has no link', async () => {
    renderPage();
    const panel = await openPanel('Doanh thu … tháng …?');
    expect(within(panel).queryByRole('button', { name: 'Mở biên nhận' })).not.toBeInTheDocument();
    fireEvent.click(within(panel).getByRole('button', { name: 'Xác nhận và thêm vào bộ eval' }));
    const dialog = await screen.findByRole('dialog', { name: 'Thêm vào bộ eval' });
    await within(dialog).findAllByText('Câu hỏi AdventureWorks');
    expect(within(dialog).getByLabelText('Đáp án')).toHaveValue('');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xác nhận và thêm' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    // The server takes the reporter's own value.
    expect(writes()[1].body).toEqual({ eval_set_id: 'set-aw', expected_action: 'answer' });
  });

  it('a deep link opens a feedback older than the period', async () => {
    routeId = 'f-old';
    renderPage();
    const panel = await screen.findByRole('complementary', { name: 'Chi tiết phản hồi' });
    expect((await within(panel).findAllByText('Câu hỏi của năm ngoái')).length).toBeGreaterThan(0);
    // The table keeps its 30 days.
    expect(screen.queryByRole('row', { name: 'Mở Câu hỏi của năm ngoái' })).not.toBeInTheDocument();
    const byId = requests.find((r) => r.url.searchParams.get('id') === 'f-old');
    expect(byId?.url.searchParams.get('from')).toBeNull();
  });

  it('own feedback has no decision buttons', async () => {
    renderPage();
    const panel = await openPanel('Câu tôi tự báo');
    expect(within(panel).queryByRole('button', { name: 'Từ chối' })).not.toBeInTheDocument();
    expect(within(panel).queryByRole('button', { name: /^Xác nhận/ })).not.toBeInTheDocument();
    expect(within(panel).getByText(/người khác duyệt/)).toBeInTheDocument();
  });

  it('unknown id shows not found', async () => {
    routeId = 'f-other-space';
    renderPage();
    const panel = await screen.findByRole('complementary', { name: 'Chi tiết phản hồi' });
    expect(await within(panel).findByText('Không tìm thấy phản hồi này')).toBeInTheDocument();
  });

  it('without approve the page is AccessDenied', async () => {
    server.use(
      http.get('*/v1/feedback', () =>
        HttpResponse.json(
          { title: 'forbidden', status: 403, detail: 'Missing capability: approve.' },
          { status: 403, headers: { 'Content-Type': 'application/problem+json' } },
        ),
      ),
    );
    renderPage();
    expect(
      await screen.findByText('Bạn chưa có quyền xem phản hồi câu trả lời'),
    ).toBeInTheDocument();
    expect(screen.getByText(/Duyệt thay đổi \(approve\)/)).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });
});
