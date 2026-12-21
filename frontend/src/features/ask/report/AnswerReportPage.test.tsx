import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../../design-system/Toast';
import type { Answer } from '../../../lib/v1/questions';
import type { components } from '../../../lib/v1/schema';
import { createAnswerReceiptHandlers } from '../../../mocks/answerReceipts';
import { commandPrompt } from '../chatCommands';
import AnswerReportPage from './AnswerReportPage';
import reportCss from './report.css?raw';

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

const BLOCKS = [
  { type: 'markdown', id: 'b1', composed: true, content: '## Tóm tắt\nDoanh thu tăng 12%.' },
  {
    type: 'kpi',
    id: 'b2',
    composed: true,
    items: [{ label: 'Doanh thu năm', value: 16351550.34, unit: 'USD' }],
  },
  { type: 'markdown', id: 'b3', composed: true, content: '## Kết quả chính\n### Theo sản phẩm' },
  {
    type: 'table',
    id: 'b4',
    composed: true,
    title: 'Doanh thu theo sản phẩm',
    columns: ['Sản phẩm', 'Doanh thu'],
    rows: ROWS,
    row_count: 30,
  },
];

const CHART = {
  type: 'chart',
  id: 'b5',
  composed: true,
  spec: {
    chart_type: 'bar',
    title: 'Doanh thu theo năm',
    x_key: 'Năm',
    y_keys: ['Doanh thu'],
    data: [
      { Năm: '2013', 'Doanh thu': 100 },
      { Năm: '2014', 'Doanh thu': 120 },
    ],
  },
};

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
    blocks: BLOCKS,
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
    expect(within(table).queryByText(/dòng$/)).toBeNull();
    expect(screen.queryByText('Câu hỏi này đã được hỏi lại.')).toBeNull();
  });

  it("has an outline of its ## sections and none of the chat's tools", async () => {
    draw();
    const outline = await screen.findByRole('navigation', { name: 'Mục lục' });
    const links = within(outline).getAllByRole('link');
    expect(links.map((a) => a.textContent)).toEqual(['Tóm tắt', 'Kết quả chính']);
    // Each entry is an anchor to its heading, whatever else on the page draws an h2.
    for (const link of links)
      expect(document.getElementById(link.getAttribute('href')!.slice(1))).toHaveTextContent(
        link.textContent!,
      );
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
    // The print waits for the receipt to be read, so it has been once the dialog opens.
    searchStr = 'print=1';
    const print = vi.spyOn(window, 'print').mockImplementation(() => undefined);
    draw();
    await waitFor(() => expect(print).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole('button', { name: 'Kiểm lại số' })).toBeNull();
    print.mockRestore();
  });

  it('a filed report names each period close its receipt read: the period, the close, the date', async () => {
    asked = question({ knowledge_mode: 'period_close', as_of: '2013-12-31' });
    server.use(
      http.get('*/v1/answers/:id/receipt', () =>
        HttpResponse.json({
          id: 'receipt-1',
          answer_id: routeId,
          receipt_no: 'BN-20261221-000001',
          sealed_at: '2026-12-21T09:13:00+07:00',
          answered_at: '2026-12-21T09:13:00+07:00',
          data_product_id: null,
          receipt_sha256: null,
          compiler_version: 'none',
          models: [],
          frontier_used: false,
          figures: [],
          filed_periods: [
            { period_label: '2013-11', business_date: '2013-11-30', version: 1 },
            { period_label: '2013-12', business_date: '2013-12-31', version: 2 },
          ],
        }),
      ),
    );
    draw();
    expect(
      await screen.findByText(
        /số đã chốt kỳ 2013-11 \(lần chốt 1, ngày nghiệp vụ 30\/11\/2013\); kỳ 2013-12 \(lần chốt 2, ngày nghiệp vụ 31\/12\/2013\)/,
      ),
    ).toBeInTheDocument();
  });

  it.each([
    [
      { knowledge_mode: 'period_close', as_of: '2013-12-31' },
      'số đã chốt của kỳ kết thúc 31/12/2013',
    ],
    [{ knowledge_mode: 'period_close', as_of: null }, 'số đã chốt (không đọc được kỳ đã chốt nào)'],
    [
      { knowledge_mode: 'at', knowledge_at: '2026-12-01T17:00:00+07:00' },
      'dữ liệu như đã biết tại 01/12/2026 17:00',
    ],
    [{ knowledge_mode: 'latest' }, 'dữ liệu tới 21/12/2026 09:13'],
  ])('the print footer dates the figures as they were read (%o)', async (over, said) => {
    asked = question(over);
    draw();
    expect(
      await screen.findByText(new RegExp(`In bởi .* · ${said.replace(/[()]/g, '\\$&')}`)),
    ).toBeInTheDocument();
  });

  it('?print=1 opens the print dialog once the page is drawn, then leaves the URL', async () => {
    searchStr = 'print=1';
    asked = question({ knowledge_mode: 'latest' });
    window.history.replaceState(null, '', `/analyst/artifact/${routeId}?print=1`);
    const print = vi.spyOn(window, 'print').mockImplementation(() => undefined);
    const { rerender } = draw();
    await waitFor(() => expect(print).toHaveBeenCalledTimes(1));
    expect(
      screen.getByText(/In bởi Nguyễn B lúc .* · dữ liệu tới 21\/12\/2026 09:13/),
    ).toBeInTheDocument();
    // A reload or Back to this page does not open it again.
    expect(window.location.search).toBe('');
    rerender(
      <ToastProvider>
        <AnswerReportPage />
      </ToastProvider>,
    );
    expect(print).toHaveBeenCalledTimes(1);
    print.mockRestore();
  });

  it('the footer says when the page was printed, also from the Tải PDF button', async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-12-21T10:00:00+07:00'));
    draw();
    await screen.findByRole('heading', { name: 'Doanh thu Internet theo quý năm 2013' });
    vi.setSystemTime(new Date('2026-12-21T11:30:00+07:00'));
    let onPaper = '';
    // As a browser does: beforeprint, then the page as it is, all inside the click.
    const print = vi.spyOn(window, 'print').mockImplementation(() => {
      window.dispatchEvent(new Event('beforeprint'));
      onPaper = screen.getByText(/^In bởi/).textContent ?? '';
    });
    fireEvent.click(screen.getByRole('button', { name: 'Tải PDF' }));
    expect(onPaper).toContain('lúc 21/12/2026 11:30');
    print.mockRestore();
    vi.useRealTimers();
  });

  it('a turn asked again draws this answer, and links to the report of the newer one', async () => {
    asked = question({ status: 'running', answer_id: 'answer-newer' });
    draw();
    expect(await screen.findByText('Câu hỏi này đã được hỏi lại.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Mở báo cáo mới' })).toHaveAttribute(
      'href',
      '/analyst/artifact/answer-newer',
    );
    expect(screen.getAllByTestId('answer-block')).toHaveLength(BLOCKS.length);
  });

  it('a chart is printed finished and within the page', async () => {
    served = answer({ blocks: [...BLOCKS, CHART] as Answer['blocks'] });
    draw();
    const chart = await screen.findByRole('region', { name: 'Kết quả: Doanh thu theo năm' });
    expect(chart.querySelectorAll('.recharts-bar-rectangle path')).toHaveLength(2);
    // A4 less its 15 mm margins is 680 px; the figure's padding and border take 34 of them.
    const width = Number(chart.querySelector('svg.recharts-surface')?.getAttribute('width'));
    expect(width).toBeGreaterThan(0);
    expect(width).toBeLessThanOrEqual(680 - 34);
  });

  it('on paper nothing scrolls, so nothing is cut: a wide table wraps', () => {
    expect(reportCss).toMatch(
      /\.answer-report \.overflow-x-auto \{\s*overflow: visible !important;/,
    );
    expect(reportCss).toMatch(/\.answer-report td \{[^}]*overflow-wrap: anywhere/);
  });

  it('a table that carries part of the result says how many rows the result has', async () => {
    served = answer({
      blocks: BLOCKS.map((b) => (b.type === 'table' ? { ...b, row_count: 15_000 } : b)),
    });
    draw();
    const table = await screen.findByRole('region', { name: 'Kết quả: Doanh thu theo sản phẩm' });
    expect(within(table).getByText('30 trong 15.000 dòng')).toBeInTheDocument();
  });

  it('a /report turn is titled by its subject, not by the instruction it was sent with', async () => {
    asked = question({ text: commandPrompt('report', 'Doanh thu Internet 2013') });
    draw();
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Doanh thu Internet 2013' }),
    ).toBeInTheDocument();
  });
});
