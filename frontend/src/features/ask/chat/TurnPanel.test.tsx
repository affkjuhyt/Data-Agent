import { fireEvent, render, screen, within } from '@testing-library/react';
import { useState } from 'react';
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import type { PanelTab } from '../hooks/useTurnPanel';
import type { TurnStep } from '../steps';
import type { AskMessage, Citation } from '../types';
import { TurnPanel } from './TurnPanel';

// The card a test opens reads its run; what it answers does not matter here.
const server = setupServer(
  http.get('*/v1/query-runs/:id', () => new HttpResponse(null, { status: 404 })),
  http.get('*/v1/query-runs/:id/rows', () => new HttpResponse(null, { status: 404 })),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const step = (stepId: string, seq: number, over: Partial<TurnStep> = {}): TurnStep => ({
  stepId,
  seq,
  action: 'understand',
  title: 'Hiểu câu hỏi',
  target: '',
  chips: [],
  status: 'done',
  startedAt: new Date(Date.now() - 5000).toISOString(),
  durationMs: 10,
  detail: null,
  summary: null,
  parent: null,
  children: [],
  ...over,
});

const citation: Citation = {
  index: 1,
  source: 'Biểu lãi suất tháng 9',
  type: 'document',
  snippet: 'Lãi suất kỳ hạn 12 tháng là 5,2%/năm.',
  doc_id: 'doc-1',
  page: 3,
};

const turn = (over: Partial<AskMessage> = {}): AskMessage => ({
  id: 'a1',
  role: 'assistant',
  content: '',
  timestamp: '',
  status: 'done',
  durationMs: 2400,
  steps: [step('s1', 1)],
  ...over,
});

const panel = (message: AskMessage, tab: PanelTab = 'steps', over = {}) => (
  <TurnPanel
    message={message}
    question="Doanh thu Internet năm 2013?"
    tab={tab}
    onShow={vi.fn()}
    onClose={vi.fn()}
    onOpenDocument={vi.fn()}
    {...over}
  />
);

describe('TurnPanel', () => {
  it('a running turn draws each step as its event arrives, and counts the seconds', () => {
    const running = turn({ status: 'streaming', durationMs: undefined });
    const { rerender } = render(panel(running));
    expect(screen.getByTestId('turn-panel-status')).toHaveTextContent(/^Đang chạy · 5 giây$/);
    expect(screen.getByText('Hiểu câu hỏi')).toBeInTheDocument();
    rerender(
      panel({
        ...running,
        steps: [...running.steps!, step('s2', 2, { title: 'Truy vấn', status: 'running' })],
      }),
    );
    expect(screen.getByText('Truy vấn')).toBeInTheDocument();
    expect(screen.getByLabelText('Đang chạy')).toBeInTheDocument();
  });

  it('a finished turn says how it went; a tab with nothing in it is off', () => {
    render(panel(turn()));
    expect(screen.getByText('Doanh thu Internet năm 2013?')).toBeVisible();
    expect(screen.getByTestId('turn-panel-status')).toHaveTextContent('1 bước · 2,4 giây');
    expect(screen.getByRole('tab', { name: /Các bước/ })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tab', { name: /Dữ liệu/ })).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByRole('tab', { name: /Nguồn/ })).toHaveAttribute('aria-disabled', 'true');
    // No answer to open, export or download yet.
    expect(screen.getByRole('tab', { name: /Tệp/ })).toHaveAttribute('aria-disabled', 'true');
  });

  it('the Tệp tab counts what a finished answer can be taken away as', () => {
    render(panel(turn({ answerId: 'answer-1', content: 'Doanh thu 10 tỷ.' })));
    expect(screen.getByRole('tab', { name: /Tệp/ })).not.toHaveAttribute('aria-disabled');
    expect(screen.getByRole('tab', { name: /Tệp/ })).toHaveTextContent('1');
  });

  it('a step that ran a query opens the Dữ liệu tab on it', () => {
    const onShow = vi.fn();
    render(
      panel(
        turn({ steps: [step('s2', 2, { action: 'query', detail: { query_run_id: 'run-1' } })] }),
        'steps',
        { onShow },
      ),
    );
    expect(screen.getByRole('tab', { name: /Dữ liệu/ })).not.toHaveAttribute('aria-disabled');
    fireEvent.click(screen.getByRole('button', { name: 'Xem dữ liệu: Hiểu câu hỏi' }));
    expect(onShow).toHaveBeenCalledWith('data', 'run-1');
  });

  it('after "Xem dữ liệu" the query\'s card holds the focus, so Esc still closes the panel', () => {
    const onClose = vi.fn();
    function Page() {
      const [view, setView] = useState<{ tab: PanelTab; focus?: string }>({ tab: 'steps' });
      return panel(
        turn({ steps: [step('s2', 2, { action: 'query', detail: { query_run_id: 'run-x' } })] }),
        view.tab,
        {
          focus: view.focus,
          onClose,
          onShow: (tab: PanelTab, focus?: string) => setView({ tab, focus }),
        },
      );
    }
    render(<Page />);
    const button = screen.getByRole('button', { name: 'Xem dữ liệu: Hiểu câu hỏi' });
    button.focus();
    fireEvent.click(button);
    const card = screen.getByRole('button', { name: /^Hiểu câu hỏi/, expanded: true });
    expect(card).toHaveFocus();
    fireEvent.keyDown(card, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
  });

  it('the Nguồn tab lists the citations, the asked one marked, and opens the passage', () => {
    const onOpenDocument = vi.fn();
    render(
      panel(
        turn({
          citations: [
            citation,
            {
              ...citation,
              index: 2,
              type: 'web',
              source: 'Trang ngân hàng',
              doc_id: null,
              url: 'https://bank.example/lai-suat',
            },
          ],
        }),
        'sources',
        { focus: '1', onOpenDocument },
      ),
    );
    expect(screen.getByRole('tab', { name: /Nguồn/ })).toHaveAttribute('aria-selected', 'true');
    const [first, second] = screen.getAllByRole('listitem');
    expect(first).toHaveAttribute('aria-current', 'true');
    expect(within(first).getByText(citation.snippet)).toBeInTheDocument();
    // A web source is its link; a document opens on its cited page.
    expect(within(second).getByRole('link', { name: 'Trang ngân hàng' })).toHaveAttribute(
      'href',
      'https://bank.example/lai-suat',
    );
    fireEvent.click(within(first).getByRole('button', { name: citation.source }));
    expect(onOpenDocument).toHaveBeenCalledWith(citation);
  });

  it('Esc closes it and gives focus back to what opened it', () => {
    function Page() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>
            Cách làm
          </button>
          {open && panel(turn(), 'steps', { onClose: () => setOpen(false) })}
        </>
      );
    }
    render(<Page />);
    const opener = screen.getByRole('button', { name: 'Cách làm' });
    opener.focus();
    fireEvent.click(opener);
    const aside = screen.getByRole('complementary', { name: 'Cách làm' });
    expect(aside).toHaveFocus();
    fireEvent.keyDown(aside, { key: 'Escape' });
    expect(screen.queryByRole('complementary', { name: 'Cách làm' })).toBeNull();
    expect(opener).toHaveFocus();
  });

  it('opening while someone types leaves the focus in the question box', () => {
    function Page() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <textarea aria-label="Câu hỏi" onChange={() => setOpen(true)} />
          {open && panel(turn({ status: 'streaming' }))}
        </>
      );
    }
    render(<Page />);
    const box = screen.getByRole('textbox', { name: 'Câu hỏi' });
    box.focus();
    fireEvent.change(box, { target: { value: 'Doanh thu?' } });
    expect(screen.getByRole('complementary', { name: 'Cách làm' })).toBeInTheDocument();
    expect(box).toHaveFocus();
  });
});
