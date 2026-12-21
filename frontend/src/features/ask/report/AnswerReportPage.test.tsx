import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../../design-system/Toast';
import type { Answer } from '../../../lib/v1/questions';
import type { components } from '../../../lib/v1/schema';
import { createAnswerReceiptHandlers } from '../../../mocks/answerReceipts';
import AnswerReportPage from './AnswerReportPage';

const navigate = vi.fn();
let routeId = 'answer-e5ron92-0207';
let searchStr = '';
vi.mock('../../../AppStateContext', () => ({
  useAppState: () => ({
    navigate,
    routeId,
    searchStr,
    spaceScope: undefined,
    user: { id: 'u2', name: 'Nguyễn B' },
    dataSpace: { id: 'ds-aw', name: 'DS-AW' },
  }),
}));

const ROWS = Array.from({ length: 30 }, (_, i) => ({
  'Sản phẩm': `SP-${i + 1}`,
  'Doanh thu': 1000 + i,
}));

const answer = (over: Partial<Answer> = {}): Answer =>
  ({
    id: routeId,
    question_id: 'question-1',
    plan_id: 'plan-1',
    kind: 'data',
    text: 'Doanh thu Internet tăng mạnh nhất ở quý 4.',
    figures: [],
    chart_spec: null,
    citations: [],
    number_check: null,
    follow_ups: [],
    under_review: false,
    my_feedback: null,
    my_report_pending: false,
    product_scope: 'in_scope',
    created_at: '2026-12-21T09:12:00+07:00',
    trust_code: 'GOVERNED',
    blocks: [
      { type: 'markdown', id: 'b1', composed: true, content: '## Tóm tắt\nDoanh thu tăng 12%.' },
      {
        type: 'kpi',
        id: 'b2',
        composed: true,
        items: [{ label: 'Doanh thu năm', value: 16351550.34, unit: 'USD' }],
      },
      {
        type: 'markdown',
        id: 'b3',
        composed: true,
        content: '## Kết quả chính\n### Theo sản phẩm',
      },
      {
        type: 'table',
        id: 'b4',
        composed: true,
        title: 'Doanh thu theo sản phẩm',
        columns: ['Sản phẩm', 'Doanh thu'],
        rows: ROWS,
        row_count: 30,
      },
    ],
    ...over,
  }) as Answer;

const question = (over: Partial<components['schemas']['QuestionView']> = {}) => ({
  id: 'question-1',
  conversation_id: 'conv-1',
  seq: 1,
  text: 'Doanh thu Internet theo quý năm 2013',
  parent_question_id: null,
  as_of: null,
  answer_depth: 'careful',
  knowledge_mode: 'period_close',
  knowledge_at: null,
  purpose: null,
  status: 'answered',
  received_at: '2026-12-21T09:12:00+07:00',
  answered_at: '2026-12-21T09:13:00+07:00',
  answer_id: routeId,
  plan: null,
  agent: { id: 'ag-1', name: 'Agent Bán hàng', config_version: 3 },
  ...over,
});

let served: Answer;
let asked: ReturnType<typeof question>;
const server = setupServer(
  http.get('*/v1/answers/:id', () => HttpResponse.json(served)),
  http.get('*/v1/questions/:id', () => HttpResponse.json(asked)),
  http.get('*/v1/answers/:id/exports', () => HttpResponse.json({ items: [] })),
  ...createAnswerReceiptHandlers(),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  routeId = 'answer-e5ron92-0207';
  searchStr = '';
  served = answer();
  asked = question();
  navigate.mockReset();
});
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const draw = () =>
  render(
    <ToastProvider>
      <AnswerReportPage />
    </ToastProvider>,
  );

describe('AnswerReportPage', () => {
  it("draws the agent's blocks in order, with the chat's numbers and every table row", async () => {
    draw();
    expect(
      await screen.findByRole('heading', { name: 'Doanh thu Internet theo quý năm 2013' }),
    ).toBeInTheDocument();
    expect(screen.getByText(/DS-AW · Hỏi lúc 21\/12\/2026 09:12 · Kỹ/)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Trả lời bởi Agent Bán hàng · v3' }),
    ).toBeInTheDocument();
    expect(screen.getByTestId('trust-label')).toHaveTextContent('Có quản trị');

    const blocks = screen.getAllByTestId('answer-block').map((b) => b.dataset.type);
    expect(blocks).toEqual(['markdown', 'kpi', 'markdown', 'table']);
    expect(
      within(screen.getByRole('group', { name: 'Doanh thu năm' })).getByText(/16\.351\.550,34/),
    ).toBeInTheDocument();
    const table = screen.getByRole('region', { name: 'Kết quả: Doanh thu theo sản phẩm' });
    expect(within(table).getAllByRole('row')).toHaveLength(31);
    expect(within(table).getByText('SP-30')).toBeInTheDocument();
  });

  it("has an outline of its ## sections and none of the chat's tools", async () => {
    draw();
    const outline = await screen.findByRole('navigation', { name: 'Mục lục' });
    expect(
      within(outline)
        .getAllByRole('button')
        .map((b) => b.textContent),
    ).toEqual(['Tóm tắt', 'Kết quả chính']);
    expect(screen.queryByRole('button', { name: /Hỏi tiếp/ })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Thêm thao tác với kết quả' })).toBeNull();
    expect(screen.queryByRole('tablist', { name: 'Cách hiển thị' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Xem' })).toBeNull();
  });

  it('says Đang kiểm tra while the answer is under review', async () => {
    served = answer({ under_review: true });
    draw();
    expect(await screen.findByText('Đang kiểm tra')).toBeInTheDocument();
  });

  it('a refused turn has no report, and leads back to the conversation', async () => {
    served = answer({ kind: 'refusal', text: 'Không trả lời được.', blocks: [] });
    draw();
    expect(
      await screen.findByText('Lượt này không có câu trả lời để làm báo cáo'),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Về cuộc trò chuyện' }));
    expect(navigate).toHaveBeenCalledWith('analyst', 'ASK', 'conv-1');
  });

  it('Hỏi lại goes back to the conversation to ask that turn again; Kiểm lại số opens the replay', async () => {
    draw();
    fireEvent.click(await screen.findByRole('button', { name: 'Hỏi lại' }));
    expect(navigate).toHaveBeenCalledWith('analyst', 'ASK', 'conv-1', {
      query: { rerun: 'question-1' },
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Kiểm lại số' }));
    expect(navigate).toHaveBeenCalledWith('analyst', 'RECEIPT', routeId, {
      query: { part: 'rerun' },
    });
    expect(screen.getByText('BN-20260702-000184', { selector: 'a' })).toBeInTheDocument();
  });

  it('without a receipt there is nothing to check again', async () => {
    routeId = 'answer-without-receipt';
    served = answer();
    draw();
    await screen.findByRole('heading', { name: 'Doanh thu Internet theo quý năm 2013' });
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Tải PDF' })).toBeInTheDocument(),
    );
    expect(screen.queryByRole('button', { name: 'Kiểm lại số' })).toBeNull();
  });

  it('?print=1 opens the print dialog once the page is drawn', async () => {
    searchStr = 'print=1';
    const print = vi.spyOn(window, 'print').mockImplementation(() => undefined);
    const { rerender } = draw();
    await waitFor(() => expect(print).toHaveBeenCalledTimes(1));
    expect(
      screen.getByText(/In bởi Nguyễn B lúc .* · dữ liệu tới 21\/12\/2026 09:13/),
    ).toBeInTheDocument();
    rerender(
      <ToastProvider>
        <AnswerReportPage />
      </ToastProvider>,
    );
    expect(print).toHaveBeenCalledTimes(1);
    print.mockRestore();
  });
});
