/**
 * Trang chủ against the v1 mock: the guide link, and the mobile read with the newest digest
 * (both layouts are in the DOM; CSS picks one). A2 cannot read back the followed metrics, so
 * "Chỉ số của bạn" tells the person to ask in the bar.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { inboxFixture } from '../../mocks/fixtures';
import { createHandlers } from '../../mocks/handlers';
import type { MyMetric } from '../../lib/v1/home';
import { queryClient } from '../../lib/v1/queryClient';
import HomePage from './HomePage';
import { MyMetrics } from './MyMetrics';

const navigate = vi.fn();
vi.mock('../../AppStateContext', () => ({
  useAppState: () => ({
    navigate,
    routeId: '',
    user: { id: 'u-hy', name: 'Đỗ Hải Yến' },
    dataSpace: { id: 'ds-rr', name: 'Rủi ro tín dụng' },
  }),
}));

const server = setupServer();
const matchMedia = window.matchMedia;
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.resetHandlers(...createHandlers()));
afterEach(() => {
  navigate.mockReset();
  window.matchMedia = matchMedia;
  window.history.replaceState(null, '', '/');
});
afterAll(() => server.close());

const metric: MyMetric = {
  metric_id: 'm1',
  label: 'Doanh thu Internet',
  short_label: 'Doanh thu',
  value: '1,84 tỷ',
  certified: true,
  delta: { text: '−8% so với tháng trước', direction: 'down', good: false, warning: true },
  note: 'Miền Bắc chiếm phần lớn',
  series: [3, 4, 2],
};

/** Conversations whose first question is the value; their titles are something else. */
function askedIn(questions: Record<string, string>) {
  server.use(
    http.get('*/v1/conversations', () =>
      HttpResponse.json({
        items: Object.keys(questions).map((id) => ({ id, title: `Tiêu đề ${id}` })),
        next_page_token: '',
      }),
    ),
    http.get('*/v1/conversations/:id', ({ params }) =>
      HttpResponse.json({
        id: params.id,
        title: `Tiêu đề ${String(params.id)}`,
        turns: [
          { question_id: `q-${String(params.id)}`, seq: 1, text: questions[String(params.id)] },
        ],
      }),
    ),
  );
}

function desktopWidth() {
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: query === '(min-width: 768px)',
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
}

describe('HomePage', () => {
  it('links the guide, and has no dashboard block (the design has no dashboards)', async () => {
    render(<HomePage />);
    await screen.findAllByText('Tóm tắt sáng nay');
    expect(screen.getByRole('region', { name: 'Chỉ số của bạn' })).toHaveTextContent(
      'Gõ một câu hỏi vào thanh phía trên để hỏi một số.',
    );
    expect(screen.queryByRole('region', { name: 'Dashboard của bạn' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Mới dùng\?/ }));
    expect(navigate).toHaveBeenCalledWith('home', 'HOW_IT_WORKS');
  });

  it('home shows the briefing on desktop', async () => {
    desktopWidth();
    render(<HomePage />);
    // One copy in the phone read, one in the desktop column.
    expect(await screen.findAllByText('Tóm tắt sáng nay')).toHaveLength(2);
    expect(screen.getAllByText('Bản tin lúc 06:00')).toHaveLength(2);
  });

  it('onboarding progress shown until done', async () => {
    const { unmount } = render(<HomePage />);
    expect(await screen.findByText('Làm quen: 2/4 bước')).toBeInTheDocument();
    expect(screen.getByText(/Mời đồng nghiệp/)).toBeInTheDocument();
    unmount();
    queryClient.clear();
    server.use(
      http.get('*/v1/me/onboarding', () =>
        HttpResponse.json({ state: 'done', steps: [], context_text: '', templates: [] }),
      ),
    );
    render(<HomePage />);
    await screen.findAllByText('Tóm tắt sáng nay');
    expect(screen.queryByText(/Làm quen:/)).not.toBeInTheDocument();
  });

  it('the home card links to the object page with ?request=', async () => {
    server.use(
      http.get('*/v1/inbox', () =>
        HttpResponse.json({
          items: [
            {
              ...inboxFixture()[0],
              id: 'r-m',
              title: 'Việc trên chỉ số',
              subject_kind: 'metric',
              subject_id: 'm-7',
            },
          ],
          next_page_token: '',
        }),
      ),
    );
    render(<HomePage />);
    fireEvent.click(await screen.findByRole('button', { name: /Việc trên chỉ số/ }));
    expect(navigate).toHaveBeenCalledWith('data', 'METRIC', 'm-7', { query: { request: 'r-m' } });
  });

  it('has the mobile read with the morning summary and the two link cards', async () => {
    render(<HomePage />);
    expect((await screen.findAllByText('Tóm tắt sáng nay')).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Kỳ 09\/2026 chưa chốt được/).length).toBeGreaterThan(0);
    expect(screen.getAllByText('Bản tin lúc 06:00').length).toBeGreaterThan(0);
    expect(screen.getByText('Chào Hải Yến')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Agent đang chạy/ }));
    expect(navigate).toHaveBeenCalledWith('agents', 'RUNS');
  });

  it('focuses the question on a desktop load and asks what was typed', async () => {
    desktopWidth();
    render(<HomePage />);
    await screen.findAllByText('Tóm tắt sáng nay');
    const fields = screen.getAllByLabelText('Câu hỏi');
    expect(document.activeElement).toBe(fields[1]);
    expect(fields[1]).toHaveAttribute('placeholder', 'Doanh thu kỳ gần nhất là bao nhiêu?');
    fireEvent.change(fields[1], { target: { value: '  Số đơn hôm qua là bao nhiêu?  ' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Hỏi' })[1]);
    expect(navigate).toHaveBeenCalledWith('analyst', 'ASK', undefined, {
      query: { q: 'Số đơn hôm qua là bao nhiêu?' },
    });
    // Back returns to Trang chủ: its own entry is not rewritten into the Ask page.
    expect(window.location.pathname).toBe('/');
  });

  it('asks a recent question as written, and drops a cut-off question or chip syntax', async () => {
    askedIn({
      c1: 'Doanh thu kỳ gần nhất là bao nhiêu?',
      c2: '@Doanh thu kỳ này là bao nhiêu?',
      c3: 'Doanh thu theo vùng nhưng câu bị cắt giữa chừng vì dài quá…',
      c4: '@NPL {metric:npl}',
      c5: 'NPL',
    });
    render(<HomePage />);
    const chips = await screen.findAllByRole('button', {
      name: 'Doanh thu kỳ gần nhất là bao nhiêu?',
    });
    expect(chips).toHaveLength(2);
    expect(screen.getAllByRole('button', { name: 'Doanh thu kỳ này là bao nhiêu?' })).toHaveLength(
      2,
    );
    expect(screen.queryByRole('button', { name: /bị cắt/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /metric:npl/ })).toBeNull();
    expect(screen.queryByRole('button', { name: 'NPL' })).toBeNull();
    fireEvent.click(chips[0]);
    expect(navigate).toHaveBeenCalledWith('analyst', 'ASK', undefined, {
      query: { q: 'Doanh thu kỳ gần nhất là bao nhiêu?' },
    });
    for (const field of screen.getAllByLabelText('Câu hỏi')) {
      expect(field).toHaveValue('');
    }
  });

  it('offers the question asked, not a title it was renamed to', async () => {
    server.use(
      http.get('*/v1/conversations', () =>
        HttpResponse.json({
          items: [{ id: 'c-q3', title: 'Doanh thu Q3 theo vùng' }],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/conversations/:id', () =>
        HttpResponse.json({
          id: 'c-q3',
          title: 'Doanh thu Q3 theo vùng',
          turns: [
            { question_id: 'q-1', seq: 1, text: 'Doanh thu quý 3 của từng vùng là bao nhiêu?' },
          ],
        }),
      ),
    );
    render(<HomePage />);
    expect(
      await screen.findAllByRole('button', { name: 'Doanh thu quý 3 của từng vùng là bao nhiêu?' }),
    ).toHaveLength(2);
    expect(screen.queryByRole('button', { name: 'Doanh thu Q3 theo vùng' })).toBeNull();
  });
});

describe('MyMetrics', () => {
  it('asks the metric for its number and keeps the definition as a text action', () => {
    const onAsk = vi.fn();
    const onOpen = vi.fn();
    render(<MyMetrics metrics={[metric]} onAsk={onAsk} onOpen={onOpen} />);
    fireEvent.click(screen.getByRole('button', { name: 'Hỏi chỉ số này, Doanh thu Internet' }));
    expect(
      screen.getByRole('button', { name: 'Hỏi chỉ số này, Doanh thu Internet' }),
    ).toHaveTextContent('Hỏi chỉ số này');
    expect(onAsk).toHaveBeenCalledTimes(1);
    expect(onAsk).toHaveBeenCalledWith('Doanh thu Internet là bao nhiêu?');
    expect(onAsk.mock.calls[0][0]).not.toMatch(/[{}@]|m1/);
    expect(onOpen).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Xem định nghĩa Doanh thu Internet' }));
    expect(onOpen).toHaveBeenCalledWith('m1');
    expect(onAsk).toHaveBeenCalledTimes(1);
  });

  it('points at the bar when there is no metric, and does not invent a value', () => {
    const onAsk = vi.fn();
    const { rerender } = render(<MyMetrics metrics={[]} onAsk={onAsk} onOpen={() => {}} />);
    expect(screen.getByRole('region', { name: 'Chỉ số của bạn' })).toHaveTextContent(
      'Gõ một câu hỏi vào thanh phía trên để hỏi một số.',
    );
    rerender(<MyMetrics metrics={[{ ...metric, value: '  ' }]} onAsk={onAsk} onOpen={() => {}} />);
    expect(screen.getByRole('region', { name: 'Chỉ số của bạn' })).toHaveTextContent(
      'Gõ một câu hỏi vào thanh phía trên để hỏi một số.',
    );
    expect(screen.queryByRole('button', { name: /Hỏi chỉ số này/ })).toBeNull();
    expect(onAsk).not.toHaveBeenCalled();
  });

  it('shows a followed metric that has a value and no series', () => {
    render(<MyMetrics metrics={[{ ...metric, series: [] }]} onAsk={() => {}} onOpen={() => {}} />);
    expect(screen.getByText('1,84 tỷ')).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Hỏi chỉ số này, Doanh thu Internet' }),
    ).toBeInTheDocument();
  });
});
