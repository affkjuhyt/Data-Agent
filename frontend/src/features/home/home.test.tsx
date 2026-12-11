/**
 * Trang chủ against the v1 mock: the guide link, and the mobile read with the newest digest
 * (both layouts are in the DOM; CSS picks one). Followed metrics render only when a monitor
 * has a figure; that card is covered in MyMetrics.test.tsx.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { createHandlers } from '../../mocks/handlers';
import HomePage from './HomePage';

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
    await screen.findByText('Tóm tắt sáng nay');
    expect(screen.queryByRole('region', { name: 'Dashboard của bạn' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Mới dùng\?/ }));
    expect(navigate).toHaveBeenCalledWith('home', 'HOW_IT_WORKS');
  });

  it('has the mobile read with the morning summary and the two link cards', async () => {
    render(<HomePage />);
    expect(await screen.findByText('Tóm tắt sáng nay')).toBeInTheDocument();
    expect(screen.getByText(/Kỳ 09\/2026 chưa chốt được/)).toBeInTheDocument();
    expect(screen.getByText('Bản tin lúc 06:00')).toBeInTheDocument();
    expect(screen.getByText('Chào Hải Yến')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Agent đang chạy/ }));
    expect(navigate).toHaveBeenCalledWith('agents', 'RUNS');
  });

  it('focuses the question on a desktop load and asks what was typed', async () => {
    desktopWidth();
    render(<HomePage />);
    await screen.findByText('Tóm tắt sáng nay');
    const fields = screen.getAllByLabelText('Câu hỏi');
    expect(document.activeElement).toBe(fields[1]);
    expect(fields[1]).toHaveAttribute('placeholder', 'Doanh thu kỳ gần nhất là bao nhiêu?');
    fireEvent.change(fields[1], { target: { value: '  Số đơn hôm qua là bao nhiêu?  ' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Hỏi' })[1]);
    expect(navigate).toHaveBeenCalledWith('analysis', 'ASK');
    expect(decodeURIComponent(window.location.pathname + window.location.search)).toBe(
      '/analysis/ask?q=Số đơn hôm qua là bao nhiêu?',
    );
  });

  it('asks a recent question as written, and drops a cut-off title or chip syntax', async () => {
    server.use(
      http.get('*/v1/conversations', () =>
        HttpResponse.json({
          items: [
            { id: 'c1', title: 'Doanh thu kỳ gần nhất là bao nhiêu?' },
            { id: 'c2', title: '@Doanh thu kỳ này là bao nhiêu?' },
            { id: 'c3', title: 'Doanh thu theo vùng nhưng câu bị cắt giữa chừng vì dài quá…' },
            { id: 'c4', title: '@NPL {metric:npl}' },
            { id: 'c5', title: 'NPL' },
          ],
          next_page_token: '',
        }),
      ),
    );
    render(<HomePage />);
    const chips = await screen.findAllByRole('button', {
      name: 'Doanh thu kỳ gần nhất là bao nhiêu?',
    });
    expect(chips).toHaveLength(2);
    expect(screen.getAllByRole('button', { name: 'Doanh thu kỳ này là bao nhiêu?' })).toHaveLength(2);
    expect(screen.queryByRole('button', { name: /bị cắt/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /metric:npl/ })).toBeNull();
    expect(screen.queryByRole('button', { name: 'NPL' })).toBeNull();
    fireEvent.click(chips[0]);
    expect(navigate).toHaveBeenCalledWith('analysis', 'ASK');
    expect(decodeURIComponent(window.location.search)).toBe('?q=Doanh thu kỳ gần nhất là bao nhiêu?');
    for (const field of screen.getAllByLabelText('Câu hỏi')) {
      expect(field).toHaveValue('');
    }
  });
});
