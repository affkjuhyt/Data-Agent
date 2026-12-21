import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ToastProvider } from '../../design-system/Toast';
import AskDataPage from './AskDataPage';
import { commandPrompt } from './chatCommands';
import type { AskMessage } from './types';

const { send, retry, navigate, saveAnswerToSession, listAgents, queries } = vi.hoisted(() => ({
  listAgents: vi.fn(async (_query?: { askable?: boolean }) => ({ items: [], next_page_token: '' })),
  /** What the page asked useV1 for, by key: a test runs the fetcher to see what it calls. */
  queries: new Map<string, () => unknown>(),
  send: vi.fn(),
  retry: vi.fn(),
  navigate: vi.fn(),
  saveAnswerToSession: vi.fn(
    async (_workspaceId: string, _answer: { answerId: string; title: string }) => ({
      id: 'tile-1',
    }),
  ),
}));
let messages: AskMessage[] = [];
let searchStr = '';
let routeId: string | undefined;
let conversationId: string | null = null;
let askableAgents: { id: string; name: string }[] = [];
let agentDetail: unknown = null;
/** The page's handler for an agent the api refused. */
let agentRefused: ((agentId: string) => void) | undefined;

vi.mock('../../AppStateContext', () => ({
  useAppState: () => ({
    user: { id: 'u1', name: 'Đỗ Hải Yến' },
    navigate,
    routeId,
    searchStr,
  }),
}));
vi.mock('../../lib/v1/questions', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/v1/questions')>();
  return {
    ...actual,
    // As the api: `q` searches every conversation, here an older one the first page does not hold.
    listConversations: vi.fn(async ({ q, pinned }: { q?: string; pinned?: boolean }) => {
      const all = [
        {
          id: 'c-1',
          title: 'Doanh thu Internet 2013',
          last_question_at: '2026-11-02T10:00:00Z',
          pinned_at: null,
          running: false,
          workspace_id: null,
        },
        {
          id: 'c-2',
          title: 'Tồn kho cuối kỳ',
          last_question_at: '2026-11-01T10:00:00Z',
          pinned_at: null,
          running: false,
          workspace_id: null,
        },
        {
          id: 'c-9',
          title: 'Tồn kho năm 2011',
          last_question_at: '2026-01-01T10:00:00Z',
          pinned_at: null,
          running: false,
          workspace_id: null,
        },
      ];
      if (pinned) return { items: [], next_page_token: '' };
      const items = q
        ? all.filter((c) => c.title.toLowerCase().includes(q.toLowerCase()))
        : all.slice(0, 2);
      return { items, next_page_token: '' };
    }),
    saveAnswerToSession,
  };
});
vi.mock('../../lib/v1/api', () => ({
  listAgents,
  listWorkspaces: vi.fn(async () => ({
    items: [{ id: 'ws-npl-sept', title: 'Điều tra nợ xấu bán lẻ T9' }],
    next_page_token: '',
  })),
}));
vi.mock('../../lib/v1/useV1', async (importOriginal) => ({
  // The conversation actions write through the real useV1Mutation.
  ...(await importOriginal<typeof import('../../lib/v1/useV1')>()),
  useV1: (key: string[], fetcher: (() => unknown) | null) => {
    if (fetcher) queries.set(key[0], fetcher);
    if (key[0] === 'listAgents') return { data: { items: askableAgents }, reload: () => undefined };
    if (key[0] === 'getAgent') return { data: agentDetail };
    return { data: model };
  },
}));
// The receipt's "Hỏi lại", without the receipt's own reads.
vi.mock('../answer-receipt/AnswerReceiptPage', () => ({
  ReceiptDrawer: ({
    answerId,
    onAskAgain,
  }: {
    answerId: string | null;
    onAskAgain: (question: string) => void;
  }) =>
    answerId ? (
      <button type="button" onClick={() => onAskAgain('Tồn kho cuối năm')}>
        Hỏi lại từ biên nhận
      </button>
    ) : null,
}));
const model = {
  metrics: [
    {
      id: 'm1',
      label: 'Doanh thu Internet',
      code: 'DTI',
      certified: true,
      version: 1,
      allowed_dimension_ids: [],
    },
  ],
  dimensions: [],
};
vi.mock('./hooks/useQuestionStream', () => ({
  useQuestionStream: (hooks?: { onAgentRefused?: (agentId: string) => void }) => ({
    ...((agentRefused = hooks?.onAgentRefused), {}),
    messages,
    sending: false,
    hydrating: false,
    conversationId,
    send,
    retry,
    addNotice: vi.fn(),
    stop: vi.fn(),
    hydrate: vi.fn(),
    resetConversation: vi.fn(),
  }),
}));

const LATEST = { answer_depth: 'fast', knowledge_mode: 'latest' };

const wrap = (ui: React.ReactNode) => render(<ToastProvider>{ui}</ToastProvider>);

const conversation: AskMessage[] = [
  {
    id: 'q1',
    role: 'user',
    content: 'Doanh thu Internet năm 2013 là bao nhiêu?',
    timestamp: '2026-11-02T10:00:00Z',
    status: 'done',
  },
  {
    id: 'a1',
    role: 'assistant',
    content: 'Doanh thu Internet năm 2013 là 16.351.550,34 USD.',
    timestamp: '2026-11-02T10:00:03Z',
    status: 'done',
    questionId: 'question-1',
    answerId: 'answer-1',
    productScope: 'in_scope',
    questionText: 'Doanh thu Internet năm 2013 là bao nhiêu?',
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
    suggestions: ['Doanh thu Internet năm 2013 theo quý'],
  },
];

describe('AskDataPage', () => {
  beforeEach(() => {
    send.mockReset();
    retry.mockReset();
    navigate.mockReset();
    messages = [];
    searchStr = '';
    routeId = undefined;
    conversationId = null;
    window.history.replaceState(null, '', '/');
    askableAgents = [];
    agentDetail = null;
    queries.clear();
    listAgents.mockClear();
    localStorage.clear();
  });

  it('starts from a greeting, the starters and the recent chats, and asks what is typed', async () => {
    wrap(<AskDataPage />);
    expect(screen.getByRole('heading', { name: /Xin chào Đỗ Hải Yến/ })).toBeInTheDocument();
    expect(await screen.findAllByText('Doanh thu Internet 2013')).not.toHaveLength(0);
    const box = screen.getByRole('textbox', { name: 'Câu hỏi' });
    fireEvent.change(box, { target: { value: 'Tồn kho cuối năm 2013' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(send).toHaveBeenCalledWith('Tồn kho cuối năm 2013', undefined, undefined, LATEST);
  });

  it('the conversation panel opens a recent chat and filters by title', async () => {
    wrap(<AskDataPage />);
    const panel = screen.getByRole('navigation', { name: 'Cuộc trò chuyện' });
    await within(panel).findByText('Tồn kho cuối kỳ');
    expect(within(panel).queryByText('Tồn kho năm 2011')).not.toBeInTheDocument();
    fireEvent.change(within(panel).getByRole('searchbox', { name: 'Tìm cuộc trò chuyện' }), {
      target: { value: 'tồn' },
    });
    // The search reaches a conversation older than the loaded ones.
    expect(await within(panel).findByText('Tồn kho năm 2011')).toBeInTheDocument();
    expect(within(panel).queryByText('Doanh thu Internet 2013')).not.toBeInTheDocument();
    fireEvent.click(within(panel).getByText('Tồn kho cuối kỳ'));
    expect(navigate).toHaveBeenCalledWith('analyst', 'ASK', 'c-2');
  });

  it('draws the thread: the question, the steps, the answer and its next question', () => {
    messages = conversation;
    wrap(<AskDataPage />);
    expect(
      screen.getByText('Doanh thu Internet năm 2013 là bao nhiêu?', { selector: 'p' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /· 2,4 giây/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Doanh thu Internet năm 2013 theo quý' }));
    expect(send).toHaveBeenCalledWith(
      'Doanh thu Internet năm 2013 theo quý',
      undefined,
      undefined,
      LATEST,
    );
  });

  describe('every way of asking follows the chips', () => {
    const REPORT = commandPrompt('report', '').replace(/: $/, '');
    const chooseReportAndPin = async (user: ReturnType<typeof userEvent.setup>) => {
      const plus = () => screen.getByRole('button', { name: 'Thêm vào câu hỏi' });
      await user.click(plus());
      await user.click(screen.getByRole('menuitem', { name: 'Dạng câu trả lời' }));
      await user.click(await screen.findByRole('menuitemradio', { name: 'Báo cáo' }));
      await user.click(plus());
      await user.click(screen.getByRole('menuitem', { name: 'Thêm chỉ số hoặc chiều' }));
      await user.click(await screen.findByRole('menuitem', { name: 'Doanh thu Internet' }));
    };
    const expectAskedUnderChips = (question: string) => {
      expect(send).toHaveBeenLastCalledWith(
        // The pin goes in front unless the question already names it.
        `${REPORT}: ${question.includes('Doanh thu Internet') ? '' : 'Doanh thu Internet '}${question}`,
        'report',
        undefined,
        { ...LATEST, answer_depth: 'careful' },
      );
      // The answer form is spent on that question; the pin stays.
      expect(screen.queryByRole('button', { name: 'Bỏ Báo cáo' })).toBeNull();
      expect(screen.getByRole('button', { name: 'Bỏ Doanh thu Internet' })).toBeInTheDocument();
    };
    const clarifying: AskMessage = {
      id: 'a2',
      role: 'assistant',
      content: 'Bạn muốn xem năm nào?',
      timestamp: '2026-11-02T10:00:05Z',
      status: 'done',
      clarification: { kind: 'followup', questions: [{ text: 'Năm nào?', options: ['2013'] }] },
    };

    it('a typed question', async () => {
      const user = userEvent.setup();
      wrap(<AskDataPage />);
      await chooseReportAndPin(user);
      await user.type(screen.getByRole('textbox', { name: 'Câu hỏi' }), 'năm 2013{Enter}');
      expectAskedUnderChips('năm 2013');
    });

    it('a starter', async () => {
      const user = userEvent.setup();
      wrap(<AskDataPage />);
      await chooseReportAndPin(user);
      await user.click(screen.getByRole('button', { name: 'Doanh thu Internet theo tháng' }));
      expectAskedUnderChips('Doanh thu Internet theo tháng');
    });

    it('a "Hỏi tiếp" question', async () => {
      const user = userEvent.setup();
      messages = conversation;
      wrap(<AskDataPage />);
      await chooseReportAndPin(user);
      await user.click(
        screen.getByRole('button', { name: 'Doanh thu Internet năm 2013 theo quý' }),
      );
      expectAskedUnderChips('Doanh thu Internet năm 2013 theo quý');
    });

    it("the receipt's Hỏi lại", async () => {
      const user = userEvent.setup();
      messages = conversation;
      wrap(<AskDataPage />);
      await chooseReportAndPin(user);
      await user.click(screen.getByRole('button', { name: 'Biên nhận' }));
      await user.click(screen.getByRole('button', { name: 'Hỏi lại từ biên nhận' }));
      expectAskedUnderChips('Tồn kho cuối năm');
    });

    it('the answer to a question back', async () => {
      const user = userEvent.setup();
      messages = [...conversation, clarifying];
      wrap(<AskDataPage />);
      await chooseReportAndPin(user);
      await user.click(screen.getByRole('button', { name: '2013' }));
      await user.click(screen.getByRole('button', { name: 'Xác nhận' }));
      expectAskedUnderChips('2013');
    });

    it('a client command typed under a chip runs as itself and keeps the chip', async () => {
      const user = userEvent.setup();
      wrap(<AskDataPage />);
      await chooseReportAndPin(user);
      await user.type(screen.getByRole('textbox', { name: 'Câu hỏi' }), '/help{Enter}');
      expect(send).not.toHaveBeenCalled();
      expect(screen.getByRole('button', { name: 'Bỏ Báo cáo' })).toBeInTheDocument();
    });
  });

  it('asks again, and rates the answer in place', () => {
    messages = conversation;
    wrap(<AskDataPage />);
    fireEvent.click(screen.getByRole('button', { name: 'Hỏi lại' }));
    expect(retry).toHaveBeenCalledWith('a1');
    expect(screen.getByRole('button', { name: 'Tốt' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Chưa tốt' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Báo sai' })).toBeNull();
  });

  describe("a report's Hỏi lại (?rerun=)", () => {
    const reopened = (rerun: string) => {
      routeId = 'c-1';
      conversationId = 'c-1';
      messages = conversation;
      window.history.replaceState(null, '', `/analyst/ask/c-1?agent=ag-1&rerun=${rerun}`);
    };

    it('asks that turn again once, as its own Hỏi lại, and drops the parameter', () => {
      reopened('question-1');
      const { rerender } = wrap(<AskDataPage />);
      expect(retry).toHaveBeenCalledTimes(1);
      expect(retry).toHaveBeenCalledWith('a1');
      expect(window.location.search).toBe('?agent=ag-1');
      rerender(
        <ToastProvider>
          <AskDataPage />
        </ToastProvider>,
      );
      expect(retry).toHaveBeenCalledTimes(1);
    });

    it('sends nothing for a question the conversation does not hold', async () => {
      reopened('question-elsewhere');
      wrap(<AskDataPage />);
      expect(await screen.findByText('Không tìm thấy câu hỏi để hỏi lại.')).toBeInTheDocument();
      expect(retry).not.toHaveBeenCalled();
      expect(send).not.toHaveBeenCalled();
    });

    it('a reload after it asks nothing', () => {
      reopened('question-1');
      wrap(<AskDataPage />).unmount();
      wrap(<AskDataPage />);
      expect(retry).toHaveBeenCalledTimes(1);
    });
  });

  it('opens the turn panel from a turn and from the page header, never by itself', () => {
    messages = conversation;
    const { unmount } = wrap(<AskDataPage />);
    expect(screen.queryByRole('complementary', { name: 'Cách làm' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Cách làm · 1 bước · 2,4 giây' }));
    const panel = screen.getByRole('complementary', { name: 'Cách làm' });
    expect(
      within(panel).getByText('Doanh thu Internet năm 2013 là bao nhiêu?'),
    ).toBeInTheDocument();
    expect(within(panel).getByText('Hiểu câu hỏi')).toBeInTheDocument();
    const header = screen.getByRole('button', { name: 'Cách làm', pressed: true });
    fireEvent.click(header);
    expect(screen.queryByRole('complementary', { name: 'Cách làm' })).toBeNull();
    // Left open, it is open the next time the page is drawn, where it sits beside the chat.
    fireEvent.click(screen.getByRole('button', { name: 'Cách làm', pressed: false }));
    unmount();
    const wide = vi
      .spyOn(window, 'matchMedia')
      .mockImplementation((query) => ({ matches: true, media: query }) as MediaQueryList);
    wrap(<AskDataPage />);
    expect(screen.getByRole('complementary', { name: 'Cách làm' })).toBeInTheDocument();
    wide.mockRestore();
  });

  it('an older turn\'s "Cách làm" moves the open panel to that turn', () => {
    const later: AskMessage[] = [
      { ...conversation[0], id: 'q2', content: 'Còn năm 2014?' },
      {
        ...conversation[1],
        id: 'a2',
        questionText: 'Còn năm 2014?',
        durationMs: 1000,
        steps: [{ ...conversation[1].steps![0], stepId: 's9', title: 'Truy vấn năm 2014' }],
      },
    ];
    messages = [...conversation, ...later];
    wrap(<AskDataPage />);
    fireEvent.click(screen.getByRole('button', { name: 'Cách làm · 1 bước · 1 giây' }));
    const panel = screen.getByRole('complementary', { name: 'Cách làm' });
    expect(within(panel).getByText('Truy vấn năm 2014')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Cách làm · 1 bước · 2,4 giây' }));
    expect(
      within(panel).getByText('Doanh thu Internet năm 2013 là bao nhiêu?'),
    ).toBeInTheDocument();
    expect(within(panel).getByText('Hiểu câu hỏi')).toBeInTheDocument();
  });

  it('starts a new conversation from the panel', () => {
    messages = conversation;
    wrap(<AskDataPage />);
    const panel = screen.getByRole('navigation', { name: 'Cuộc trò chuyện' });
    fireEvent.click(within(panel).getByRole('button', { name: 'Cuộc trò chuyện mới' }));
    expect(navigate).toHaveBeenCalledWith('analyst', 'ASK');
  });

  describe('asking an agent', () => {
    const agentA = { id: 'ag-1', name: 'Agent Phân tích' };
    const detail = (suggested: string[]) => ({
      ...agentA,
      suggested_questions: suggested,
      config: { data_scope: {}, tools: [] },
    });

    it("?agent= preselects the agent and shows its owner's questions under Gợi ý cho agent này", () => {
      searchStr = '?agent=ag-1';
      askableAgents = [agentA];
      agentDetail = detail(['Nợ xấu theo vùng?']);
      wrap(<AskDataPage />);
      expect(screen.getByRole('button', { name: /Agent trả lời/ })).toHaveTextContent(
        'Agent Phân tích',
      );
      expect(screen.getByText('Gợi ý cho agent này')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Nợ xấu theo vùng?' })).toBeInTheDocument();
    });

    it('an agent without questions shows Gợi ý tự động từ phạm vi của agent', () => {
      searchStr = '?agent=ag-1';
      askableAgents = [agentA];
      agentDetail = detail([]);
      wrap(<AskDataPage />);
      expect(screen.getByText('Gợi ý tự động từ phạm vi của agent')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Doanh thu Internet/ })).toBeInTheDocument();
    });

    it('clicking a suggestion asks it, to that agent', () => {
      searchStr = '?agent=ag-1';
      askableAgents = [agentA];
      agentDetail = detail(['Nợ xấu theo vùng?']);
      wrap(<AskDataPage />);
      fireEvent.click(screen.getByRole('button', { name: 'Nợ xấu theo vùng?' }));
      expect(send).toHaveBeenCalledWith('Nợ xấu theo vùng?', undefined, undefined, {
        ...LATEST,
        agent_id: 'ag-1',
      });
    });

    it('the picker lists only askable agents, and Hệ thống chọn clears the choice', async () => {
      searchStr = '?agent=ag-1';
      askableAgents = [agentA];
      agentDetail = detail([]);
      wrap(<AskDataPage />);
      await queries.get('listAgents')!();
      expect(listAgents).toHaveBeenCalledWith({ askable: true });
      await userEvent.click(screen.getByRole('button', { name: /Agent trả lời/ }));
      expect(screen.getAllByRole('option').map((o) => o.textContent?.trim())).toEqual([
        'Hệ thống chọn',
        'Agent Phân tích',
      ]);
      await userEvent.click(screen.getByRole('option', { name: 'Hệ thống chọn' }));
      expect(navigate).toHaveBeenCalledWith('analyst', 'ASK', undefined, {
        replace: true,
        query: { agent: '' },
      });
    });

    it('a ?agent= not askable in this Data Space is not sent', () => {
      searchStr = '?agent=ag-other-space';
      askableAgents = [agentA];
      wrap(<AskDataPage />);
      expect(screen.getByRole('button', { name: /Agent trả lời/ })).toHaveTextContent(
        'Hệ thống chọn',
      );
      const box = screen.getByRole('textbox', { name: 'Câu hỏi' });
      fireEvent.change(box, { target: { value: 'Doanh thu' } });
      fireEvent.keyDown(box, { key: 'Enter' });
      expect(send).toHaveBeenCalledWith('Doanh thu', undefined, undefined, LATEST);
    });

    it('offers no starter while the agent is read', () => {
      searchStr = '?agent=ag-1';
      askableAgents = [agentA];
      agentDetail = undefined;
      wrap(<AskDataPage />);
      expect(screen.queryByRole('button', { name: /Doanh thu Internet/ })).toBeNull();
    });

    it('a refused agent resets the picker only when it is the one picked now', () => {
      searchStr = '?agent=ag-1';
      askableAgents = [agentA];
      agentDetail = detail([]);
      wrap(<AskDataPage />);
      act(() => agentRefused!('ag-retired'));
      expect(navigate).not.toHaveBeenCalled();
      act(() => agentRefused!('ag-1'));
      expect(navigate).toHaveBeenCalledWith('analyst', 'ASK', undefined, {
        replace: true,
        query: { agent: '' },
      });
    });

    it('a badge of a deleted agent says agent', () => {
      messages = [
        conversation[0],
        { ...conversation[1], answeredBy: { id: 'ag-1', name: '', configVersion: 3 } },
      ];
      wrap(<AskDataPage />);
      expect(screen.getByRole('button', { name: 'Trả lời bởi agent · v3' })).toBeInTheDocument();
    });

    it('the answer badge names the agent and version', () => {
      messages = [
        conversation[0],
        {
          ...conversation[1],
          answeredBy: { id: 'ag-1', name: 'Agent Phân tích', configVersion: 3 },
        },
      ];
      wrap(<AskDataPage />);
      fireEvent.click(screen.getByRole('button', { name: 'Trả lời bởi Agent Phân tích · v3' }));
      expect(navigate).toHaveBeenCalledWith('agents', 'AGENT', 'ag-1');
    });
  });
});
