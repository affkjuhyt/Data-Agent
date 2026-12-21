/**
 * The agent list on ManagePage: columns the api has, the status facet with counts, bulk
 * Khoá / Mở khoá / Cho nghỉ hưu (one call per agent), and the capability that hides them.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import AgentTeamPage from './AgentTeamPage';

const navigate = vi.fn();
const held = vi.hoisted(() => ({ capabilities: new Set<string>() }));
vi.mock('../../AppStateContext', () => ({
  useAppState: () => ({
    navigate,
    routeId: '',
    dataSpace: { id: 'ds-rr', name: 'Rủi ro tín dụng' },
    openRequest: vi.fn(),
  }),
}));
vi.mock('../../components/shell/useCapabilities', () => ({
  useCapabilities: () => held.capabilities,
}));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  held.capabilities = new Set(['create_agent']);
  server.resetHandlers(
    http.get('*/v1/principals', () =>
      HttpResponse.json({
        items: [{ id: 'u-yen', kind: 'user', display_name: 'Đỗ Hải Yến' }],
        next_page_token: '',
      }),
    ),
    ...createHandlers(),
  );
});
afterEach(() => navigate.mockReset());
afterAll(() => server.close());

const wrap = () =>
  render(
    <ToastProvider>
      <AgentTeamPage />
    </ToastProvider>,
  );
const SLOW = { timeout: 5000 };
const rowOf = async (name: string) =>
  (await screen.findByRole('row', { name: `Mở ${name}` }, SLOW)) as HTMLElement;
const pick = async (name: string) =>
  fireEvent.click(within(await rowOf(name)).getByRole('checkbox', { name: `Chọn ${name}` }));

describe('AgentTeamPage on ManagePage', () => {
  it('the list shows owner, budget, spent and config version', async () => {
    wrap();
    const row = within(await rowOf('Agent Đối soát'));
    expect(await row.findByText('Đỗ Hải Yến', {}, SLOW)).toBeInTheDocument();
    expect(row.getByText('2 triệu đ')).toBeInTheDocument();
    expect(row.getByText('412.000 đ')).toBeInTheDocument();
    expect(row.getByText('v5')).toBeInTheDocument();
  });

  it('status filter counts', async () => {
    wrap();
    await rowOf('Agent Đối soát');
    // A narrow screen (the test window) starts with the filters closed.
    fireEvent.click(screen.getByRole('button', { name: 'Hiện bộ lọc' }));
    const facet = screen.getByRole('group', { name: 'Trạng thái' });
    const running = within(facet).getByRole('checkbox', { name: 'Đang chạy' });
    expect(running.closest('div')).toHaveTextContent('2');
    fireEvent.click(running);
    await waitFor(() => expect(screen.queryByRole('row', { name: 'Mở Agent Báo cáo' })).toBeNull());
    expect(screen.getByRole('row', { name: 'Mở Agent Giám sát rủi ro' })).toBeInTheDocument();
  });

  it('bulk retire reports the refused agent and retires the others', async () => {
    wrap();
    await pick('Agent Báo cáo');
    await pick('Agent Phân tích');
    fireEvent.click(screen.getByRole('button', { name: 'Cho nghỉ hưu' }));
    const ask = await screen.findByRole('alertdialog', { name: 'Cho nghỉ hưu 2 agent?' });
    fireEvent.click(within(ask).getByRole('button', { name: 'Cho nghỉ hưu' }));
    expect(
      await screen.findByText(
        'Đã cho nghỉ hưu 1/2 agent. Chưa được — Agent Phân tích: Agent còn lượt chạy đang mở.',
        {},
        SLOW,
      ),
    ).toBeInTheDocument();
    expect(await screen.findByText('Đã nghỉ hưu', {}, SLOW)).toBeInTheDocument();
  });

  it('bulk lock sends one call per agent', async () => {
    const locked: string[] = [];
    server.use(
      http.post('*/v1/agents/:action', ({ params }) => {
        locked.push(String(params.action));
        return HttpResponse.json({ id: 'x' });
      }),
    );
    wrap();
    await pick('Agent Báo cáo');
    await pick('Agent Giám sát rủi ro');
    fireEvent.click(screen.getByRole('button', { name: 'Khoá' }));
    const ask = await screen.findByRole('alertdialog', { name: 'Khoá 2 agent?' });
    fireEvent.click(within(ask).getByRole('button', { name: 'Khoá' }));
    await waitFor(
      () => expect(locked.sort()).toEqual(['agent-report:lock', 'agent-risk:lock']),
      SLOW,
    );
  });

  it('bulk actions hidden without capability', async () => {
    held.capabilities = new Set();
    wrap();
    await rowOf('Agent Đối soát');
    expect(screen.queryByRole('checkbox', { name: 'Chọn Agent Đối soát' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Thao tác với Agent Đối soát' }));
    expect(screen.queryByRole('menuitem', { name: 'Khoá agent' })).toBeNull();
    expect(screen.queryByRole('menuitem', { name: 'Cho nghỉ hưu' })).toBeNull();
    expect(screen.getByRole('menuitem', { name: 'Cấu hình' })).toBeInTheDocument();
  });

  it('row menu offers Sao chép and Lưu thành mẫu', async () => {
    wrap();
    await rowOf('Agent Đối soát');
    fireEvent.click(screen.getByRole('button', { name: 'Thao tác với Agent Đối soát' }));
    expect(screen.getByRole('menuitem', { name: 'Sao chép' })).toBeInTheDocument();
    expect(screen.getByRole('menuitem', { name: 'Lưu thành mẫu' })).toBeInTheDocument();
  });

  it('opens a detail panel beside the table', async () => {
    wrap();
    fireEvent.click(await rowOf('Agent Đối soát'));
    const panel = await screen.findByRole('complementary', { name: 'Chi tiết Agent Đối soát' });
    expect(within(panel).getByText('So số nội bộ với báo cáo đã nộp')).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole('button', { name: 'Mở cấu hình' }));
    expect(navigate).toHaveBeenCalledWith('agents', 'AGENT', 'agent-reconcile');
  });

  it('shows Thiếu quyền when the api refuses the list', async () => {
    server.use(
      http.get('*/v1/agents', () =>
        HttpResponse.json(
          {
            type: 'https://docs.dataagent/errors/forbidden',
            title: 'forbidden',
            status: 403,
            code: 'forbidden',
            detail: 'Bạn chưa có quyền với Data Space này.',
            trace_id: 'mock',
          },
          { status: 403, headers: { 'Content-Type': 'application/problem+json' } },
        ),
      ),
    );
    wrap();
    expect(
      await screen.findByRole('heading', { name: 'Bạn chưa có quyền xem danh sách agent' }, SLOW),
    ).toBeInTheDocument();
  });
});
