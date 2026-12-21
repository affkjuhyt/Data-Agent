import { fireEvent, render as draw, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TurnPanelOpener } from '../hooks/useTurnPanel';
import type { AskMessage } from '../types';
import { AssistantTurn } from './AssistantTurn';

const { exportAnswer } = vi.hoisted(() => ({
  exportAnswer: vi.fn(async () => ({ id: 'export-1', status: 'queued' })),
}));
vi.mock('../../../lib/v1/exports', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../lib/v1/exports')>()),
  exportAnswer,
}));

// The turn as Thread draws it: its ways into the turn panel bound to it.
const openPanel = vi.fn();
const render = (ui: React.ReactNode) =>
  draw(<TurnPanelOpener.Provider value={openPanel}>{ui}</TurnPanelOpener.Provider>);
beforeEach(() => openPanel.mockReset());

const base: AskMessage = {
  id: 'a1',
  role: 'assistant',
  content: 'Doanh thu Internet năm 2013 là 16.351.550,34 USD.',
  timestamp: '2026-11-02T10:05:00Z',
  status: 'done',
  answerId: 'ans-1',
  productScope: 'in_scope',
  questionText: 'Doanh thu Internet năm 2013?',
  durationMs: 2400,
  stepsRecorded: true,
  steps: [
    {
      stepId: 's1',
      seq: 1,
      action: 'understand',
      title: 'Hiểu câu hỏi',
      target: '',
      chips: [],
      status: 'done',
      startedAt: '',
      durationMs: 80,
      detail: null,
      summary: null,
      parent: null,
      children: [],
    },
  ],
  blocks: [
    { type: 'markdown', id: 'm', content: 'Doanh thu Internet năm 2013 là 16.351.550,34 USD.' },
  ],
  trust: { level: 'GOVERNED', label: 'Theo chỉ số chuẩn', tone: 'success', meaning: '' } as never,
  suggestions: ['Doanh thu Internet năm 2013 theo quý'],
};

const handlers = () => ({
  onRetry: vi.fn(),
  onReceipt: vi.fn(),
  onSaveKnowledge: vi.fn(),
  onSaveSession: vi.fn(),
  onAsk: vi.fn(),
  onAnswerClarification: vi.fn(),
  onRetryRefusal: vi.fn(),
  onRephrase: vi.fn(),
});

describe('AssistantTurn', () => {
  it('shows the answer, the line to its steps, the trust label and the next questions', () => {
    const h = handlers();
    render(<AssistantTurn message={base} busy={false} {...h} />);
    const line = screen.getByRole('button', { name: 'Cách làm · 1 bước · 2,4 giây' });
    const answer = screen.getByText(/16.351.550,34 USD/);
    // E1: the answer leads, what the agent did is one line under it, opening the turn panel.
    expect(answer.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByRole('list', { name: 'Các bước suy luận' })).not.toBeInTheDocument();
    fireEvent.click(line);
    expect(openPanel).toHaveBeenCalledWith('steps');
    expect(screen.getByText('Theo chỉ số chuẩn')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Doanh thu Internet năm 2013 theo quý' }));
    expect(h.onAsk).toHaveBeenCalledWith('Doanh thu Internet năm 2013 theo quý');
  });

  it('offers retry, 👍/👎, copy and the receipt, and no Báo sai', async () => {
    const h = handlers();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    render(<AssistantTurn message={base} busy={false} {...h} />);
    fireEvent.click(screen.getByRole('button', { name: 'Hỏi lại' }));
    expect(h.onRetry).toHaveBeenCalledWith('a1');
    expect(screen.getByRole('button', { name: 'Tốt' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Chưa tốt' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Báo sai' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Sao chép' }));
    expect(writeText).toHaveBeenCalledWith(base.content);
    fireEvent.click(screen.getByRole('button', { name: 'Biên nhận' }));
    expect(h.onReceipt).toHaveBeenCalledWith('ans-1');
  });

  it('"Xuất…" Excel asks the server for the file and opens the Tệp tab on it', async () => {
    const run = {
      kind: 'sql',
      sql: '',
      generated_by: 'semantic_layer',
      columns: ['Năm', 'Doanh thu'],
      rows: [{ Năm: 2013, 'Doanh thu': 16_351_550.34 }],
    };
    render(
      <AssistantTurn
        message={{ ...base, evidence: { runs: [run], clarifications: [], warnings: [] } }}
        busy={false}
        {...handlers()}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Thêm thao tác với câu trả lời' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Xuất…' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xuất' }));
    await waitFor(() => expect(openPanel).toHaveBeenCalledWith('files'));
    expect(exportAnswer).toHaveBeenCalledWith('ans-1', 'xlsx');
  });

  it('opens as a report from its menu, and a report in sections has Mở báo cáo under it', () => {
    const onOpenReport = vi.fn();
    const sections = {
      ...base,
      blocks: [
        { type: 'markdown', id: 'm1', content: '## Tóm tắt\nDoanh thu tăng.', composed: true },
        {
          type: 'markdown',
          id: 'm2',
          content: '## Kết quả chính\nQuý 4 cao nhất.',
          composed: true,
        },
      ],
    };
    const { rerender } = render(
      <AssistantTurn message={base} busy={false} {...handlers()} onOpenReport={onOpenReport} />,
    );
    expect(screen.queryByRole('button', { name: 'Mở báo cáo' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Thêm thao tác với câu trả lời' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Mở thành báo cáo' }));
    expect(onOpenReport).toHaveBeenCalledWith('ans-1');
    rerender(
      <TurnPanelOpener.Provider value={openPanel}>
        <AssistantTurn
          message={sections as AskMessage}
          busy={false}
          {...handlers()}
          onOpenReport={onOpenReport}
        />
      </TurnPanelOpener.Provider>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Mở báo cáo' }));
    expect(onOpenReport).toHaveBeenCalledTimes(2);
  });

  it('keeps its receipt outside every data product (AE-05, decided 13/12/2026)', () => {
    render(
      <AssistantTurn
        message={{ ...base, productScope: 'out_of_scope' }}
        busy={false}
        {...handlers()}
      />,
    );
    expect(screen.getByRole('button', { name: 'Biên nhận' })).toBeInTheDocument();
  });

  it('a refusal is a card with its next action', () => {
    const h = handlers();
    render(
      <AssistantTurn
        message={{
          ...base,
          blocks: [],
          content: '',
          trust: undefined,
          refusal: {
            code: 'TOOL_UNAVAILABLE',
            message: 'Chưa truy vấn được nguồn Kho.',
            next_action: 'retry',
          },
        }}
        busy={false}
        {...h}
      />,
    );
    expect(screen.getByRole('alert')).toHaveTextContent('Chưa truy vấn được nguồn Kho.');
  });

  it('a question back is answered from its card', () => {
    const h = handlers();
    render(
      <AssistantTurn
        message={{
          ...base,
          blocks: [],
          content: 'Bạn muốn hỏi chỉ số nào?',
          trust: undefined,
          clarification: { kind: 'followup', questions: [{ text: '' }] },
        }}
        busy={false}
        {...h}
      />,
    );
    expect(screen.getByText('Bạn muốn hỏi chỉ số nào?')).toBeInTheDocument();
    expect(screen.getByTestId('clarification-card')).toBeInTheDocument();
  });

  it('a turn that failed after some blocks says so above them, and is not shown as finished', () => {
    render(
      <AssistantTurn
        message={{
          ...base,
          status: 'error',
          answerId: undefined,
          content: 'Agent không trả lời được câu hỏi này.',
        }}
        busy={false}
        {...handlers()}
      />,
    );
    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('Agent không trả lời được câu hỏi này.');
    const partial = screen.getByText('Doanh thu Internet năm 2013 là 16.351.550,34 USD.');
    expect(alert.compareDocumentPosition(partial) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByText('Theo chỉ số chuẩn')).not.toBeInTheDocument();
  });

  it('a failed turn with no answer offers to ask its question again', () => {
    const h = handlers();
    for (const blocks of [[], base.blocks]) {
      const { unmount } = render(
        <AssistantTurn
          message={{
            ...base,
            status: 'error',
            answerId: undefined,
            blocks,
            content: 'Không kết nối được máy chủ.',
          }}
          busy={false}
          {...h}
        />,
      );
      fireEvent.click(screen.getByRole('button', { name: 'Hỏi lại' }));
      unmount();
    }
    expect(h.onRetry).toHaveBeenCalledTimes(2);
    expect(h.onRetry).toHaveBeenCalledWith('a1');
  });

  it('while running says so, with a way to its live steps, and no footer', () => {
    const h = handlers();
    render(
      <AssistantTurn
        message={{ ...base, status: 'streaming', blocks: [], content: '' }}
        busy
        {...h}
      />,
    );
    expect(screen.getByTestId('running-status')).toHaveTextContent(/^Đang tính/);
    expect(screen.queryByRole('button', { name: /Cách làm/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Hỏi lại' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Xem các bước' }));
    expect(openPanel).toHaveBeenCalledWith('steps');
  });

  it('keeps its live steps one click away once blocks arrive and the turn still runs', () => {
    const h = handlers();
    render(
      <AssistantTurn
        message={{
          ...base,
          status: 'streaming',
          content: '',
          blocks: [{ type: 'markdown', id: 'm', content: 'Phần đầu câu trả lời.' }],
        }}
        busy
        {...h}
      />,
    );
    expect(screen.getByTestId('running-status')).toHaveTextContent(/^Vẫn đang làm/);
    fireEvent.click(screen.getByRole('button', { name: 'Xem các bước' }));
    expect(openPanel).toHaveBeenCalledWith('steps');
  });

  it('drops the running line once the turn is done', () => {
    render(<AssistantTurn message={{ ...base, status: 'done' }} busy={false} {...handlers()} />);
    expect(screen.queryByTestId('running-status')).not.toBeInTheDocument();
  });

  it('"Xem SQL" of Cách tính opens the answer\'s query in the Dữ liệu tab', () => {
    const h = handlers();
    render(
      <AssistantTurn
        message={{
          ...base,
          reading: [{ key: 'p', label: 'Kỳ', value: 'năm 2013' }],
          blocks: [...base.blocks!, { type: 'sql', id: 'sql', query_run_id: 'run-1' }],
        }}
        busy={false}
        {...h}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Cách tính' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xem SQL' }));
    expect(openPanel).toHaveBeenCalledWith('data', 'run-1');
  });

  it('a document citation opens the Nguồn tab on it', () => {
    const h = handlers();
    const doc = {
      index: 1,
      source: 'Biểu lãi suất',
      type: 'document' as const,
      snippet: '',
      doc_id: 'doc-1',
    };
    render(
      <AssistantTurn
        message={{
          ...base,
          citations: [doc],
          blocks: [{ type: 'markdown', id: 'm', content: 'Lãi suất là 5,2% [1].' }],
        }}
        busy={false}
        {...h}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: /Mở nguồn 1/ }));
    expect(openPanel).toHaveBeenCalledWith('sources', '1');
  });
  it('edit an interpretation chip and re-run', async () => {
    const period = { kind: 'period', value: '2026-09', label: 'tháng 9/2026' };
    const onEditReading = vi
      .fn()
      .mockRejectedValueOnce(new Error('Kỳ đã khoá'))
      .mockResolvedValue(undefined);
    const message: AskMessage = {
      ...base,
      plan: { version: 1, chips: [period] },
      reading: [{ key: 'period-0', label: 'Kỳ', value: 'tháng 9/2026', raw: period }],
    };
    render(
      <AssistantTurn
        message={message}
        busy={false}
        {...handlers()}
        onEditReading={onEditReading}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Cách tính' }));
    fireEvent.click(screen.getByRole('button', { name: 'Sửa Kỳ: tháng 9/2026' }));
    const input = screen.getByRole('textbox', { name: 'Kỳ' });
    // The month as it reads, sent as the api writes it.
    expect(input).toHaveValue('09/2026');
    fireEvent.change(input, { target: { value: 'quý ba' } });
    fireEvent.click(screen.getByRole('button', { name: 'Chạy lại' }));
    expect(await screen.findByText(/Kỳ viết 09\/2026, Q3\/2026/)).toBeInTheDocument();
    expect(onEditReading).not.toHaveBeenCalled();
    fireEvent.change(screen.getByRole('textbox', { name: 'Kỳ' }), { target: { value: 'Q3/2026' } });
    fireEvent.click(screen.getByRole('button', { name: 'Chạy lại' }));
    expect(await screen.findByText(/Không chạy lại được: Kỳ đã khoá/)).toBeInTheDocument();
    expect(onEditReading).toHaveBeenCalledWith('a1', message.reading![0], '2026-Q3');
    fireEvent.click(screen.getByRole('button', { name: 'Chạy lại' }));
    await waitFor(() => expect(screen.queryByRole('textbox', { name: 'Kỳ' })).toBeNull());
  });

  it('a compare chip is picked from the api values, not typed', async () => {
    const compare = { kind: 'compare', value: 'previous_period', label: 'so với kỳ trước' };
    const onEditReading = vi.fn().mockResolvedValue(undefined);
    const message: AskMessage = {
      ...base,
      plan: { version: 1, chips: [compare] },
      reading: [{ key: 'compare-0', label: 'So sánh', value: 'so với kỳ trước', raw: compare }],
    };
    render(
      <AssistantTurn
        message={message}
        busy={false}
        {...handlers()}
        onEditReading={onEditReading}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Cách tính' }));
    fireEvent.click(screen.getByRole('button', { name: /^Sửa So sánh/ }));
    expect(screen.queryByRole('textbox')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'So sánh' }));
    fireEvent.click(await screen.findByRole('option', { name: 'So với cùng kỳ năm trước' }));
    fireEvent.click(screen.getByRole('button', { name: 'Chạy lại' }));
    await waitFor(() =>
      expect(onEditReading).toHaveBeenCalledWith(
        'a1',
        message.reading![0],
        'same_period_last_year',
      ),
    );
  });

  it('offers no edit without the plan to edit', () => {
    const period = { kind: 'period', value: '2026-09' };
    render(
      <AssistantTurn
        message={{ ...base, reading: [{ key: 'p', label: 'Kỳ', value: '2026-09', raw: period }] }}
        busy={false}
        {...handlers()}
        onEditReading={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Cách tính' }));
    expect(screen.queryByRole('button', { name: /^Sửa Kỳ/ })).toBeNull();
  });
});
