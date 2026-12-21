/**
 * The first-visit screens against the v1 mock: choosing a Data Space (and asking for one),
 * onboarding's first agent, and the "how it works" guide.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { getMyDataSpaces, getOnboarding } from '../../lib/v1/explore';
import { createHandlers } from '../../mocks/handlers';
import { DataSpacePicker } from './DataSpacePicker';
import HowItWorksPage from './HowItWorksPage';
import { OnboardingPage } from './OnboardingPage';

const navigate = vi.fn();
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate }) }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.resetHandlers(...createHandlers()));
afterEach(() => navigate.mockReset());
afterAll(() => server.close());

const wrap = (ui: React.ReactNode) => render(<ToastProvider>{ui}</ToastProvider>);

describe('DataSpacePicker', () => {
  it('lists the Data Spaces returned by the V3 membership endpoint and opens one', async () => {
    const onOpen = vi.fn();
    wrap(<DataSpacePicker userName="Đỗ Hải Yến" onOpen={onOpen} onLogout={vi.fn()} />);
    expect(
      await screen.findByRole('heading', { name: 'Chào Hải Yến, chọn Data Space để bắt đầu' }),
    ).toBeInTheDocument();
    expect(await screen.findAllByText('Người phụ trách dữ liệu')).not.toHaveLength(0);
    // The list says no counts: none are shown, rather than "0 nguồn · 0 chỉ số · 0 agent".
    expect(screen.getAllByText(/^Chưa dùng$/)).not.toHaveLength(0);
    expect(screen.queryByText(/0 nguồn/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Mở Rủi ro tín dụng' }));
    expect(onOpen).toHaveBeenCalledWith({ id: 'ds-rui-ro-tin-dung', name: 'Rủi ro tín dụng' });
  });

  it('keeps the "open the last one" preference on the server', async () => {
    wrap(<DataSpacePicker userName="Đỗ Hải Yến" onOpen={vi.fn()} onLogout={vi.fn()} />);
    const box = await screen.findByRole('checkbox', {
      name: 'Lần sau mở thẳng Data Space dùng gần nhất',
    });
    expect(box).not.toBeChecked();
    fireEvent.click(box);
    await waitFor(async () => expect((await getMyDataSpaces()).open_last_used).toBe(false));
  });
});

describe('OnboardingPage', () => {
  it('tries the first built-in template by id', async () => {
    let sent: { template_ref: string } | undefined;
    server.use(
      http.post('*/v1/me/onboarding\\:try-agent', async ({ request }) => {
        sent = (await request.clone().json()) as typeof sent;
        return undefined;
      }),
    );
    const onFinish = vi.fn();
    wrap(<OnboardingPage onFinish={onFinish} />);
    expect(await screen.findByRole('heading', { name: 'Chọn agent đầu tiên' })).toBeInTheDocument();
    expect(
      screen.getByText(/Gói Ngân hàng đã kết nối Core banking, DWH và Sổ cái\./),
    ).toBeInTheDocument();
    expect(await screen.findByRole('radio', { name: /Phân tích biến động/ })).toBeChecked();

    fireEvent.click(screen.getByRole('button', { name: 'Chạy thử Phân tích biến động' }));
    await waitFor(() =>
      expect(onFinish).toHaveBeenCalledWith({
        area: 'agents',
        page: 'RUN',
        id: 'run-onboarding-1',
      }),
    );
    expect(sent?.template_ref).toBe('642241c5-26a1-547f-a73b-20c91b53ff47');
  });

  it('goes back to a step drawn elsewhere and records a skip', async () => {
    const onFinish = vi.fn();
    wrap(<OnboardingPage onFinish={onFinish} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Quay lại' }));
    expect(screen.getByRole('heading', { name: 'Kết nối nguồn' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Mở Kết nối nguồn' }));
    expect(onFinish).toHaveBeenCalledWith({ area: 'data', page: 'CONNECT' });

    fireEvent.click(screen.getByRole('button', { name: 'Bỏ qua, làm sau' }));
    await waitFor(() => expect(onFinish).toHaveBeenLastCalledWith());
    expect((await getOnboarding()).state).toBe('skipped');
  });
});

describe('HowItWorksPage', () => {
  it('shows the journey with the viewer counts and opens each area', async () => {
    wrap(<HowItWorksPage />);
    expect(
      screen.getByRole('heading', {
        name: 'Dữ liệu của bạn, các agent làm việc, bạn ra quyết định',
      }),
    ).toBeInTheDocument();
    expect(await screen.findByText(/nguồn đã kết nối$/)).toBeInTheDocument();
    expect(await screen.findByText(/^148 chỉ số · \d+ thuật ngữ$/)).toBeInTheDocument();
    const steps = screen.getAllByRole('listitem').filter((li) => li.querySelector('button'));
    fireEvent.click(within(steps[2]).getByRole('button'));
    expect(navigate).toHaveBeenCalledWith('analyst', 'EXPLORE');
    fireEvent.click(screen.getByRole('link', { name: 'Bắt đầu: kết nối nguồn đầu tiên' }));
    expect(navigate).toHaveBeenLastCalledWith('data', 'CONNECT');
  });
});
