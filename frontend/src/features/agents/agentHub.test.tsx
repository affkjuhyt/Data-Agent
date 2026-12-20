/**
 * Agent Hub: the templates on ManagePage (source facet, panel, use / rename / delete) and the
 * agents of the Data Space (copy, save as template), with the capability and can_manage gates.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { queryClient } from '../../lib/v1/queryClient';
import { saveConfig } from '../../lib/v1/agentBuilder';
import { saveAsTemplate } from '../../lib/v1/agentTemplates';
import { agentsFixture } from '../../mocks/fixtures';
import { createHandlers } from '../../mocks/handlers';
import AgentHubPage from './AgentHubPage';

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
  queryClient.clear();
  held.capabilities = new Set(['create_agent']);
  server.resetHandlers(
    http.get('*/v1/principals', () => HttpResponse.json({ items: [], next_page_token: '' })),
    ...createHandlers(),
  );
});
afterEach(() => navigate.mockReset());
afterAll(() => server.close());

const SLOW = { timeout: 5000 };
const wrap = () =>
  render(
    <ToastProvider>
      <AgentHubPage />
    </ToastProvider>,
  );
// A row opens its panel (named "Mở …") on the templates tab only.
const rowOf = async (name: string) =>
  (await screen.findByText(name, {}, SLOW)).closest('tr') as HTMLElement;
const openAgentsTab = async () => {
  wrap();
  fireEvent.click(screen.getByRole('tab', { name: 'Agent trong Data Space' }));
};
const openMenu = async (name: string) =>
  fireEvent.click(within(await rowOf(name)).getByRole('button', { name: `Thao tác với ${name}` }));

describe('Agent Hub, tab Mẫu', () => {
  it('lists templates and filters by source', async () => {
    await saveAsTemplate('agent-reconcile', { name: 'Mẫu đối soát của tôi' });
    wrap();
    await rowOf('Phân tích biến động');
    await rowOf('Mẫu đối soát của tôi');
    fireEvent.click(screen.getByRole('button', { name: 'Hiện bộ lọc' }));
    const facet = screen.getByRole('group', { name: 'Nguồn' });
    expect(
      within(facet).getByRole('checkbox', { name: 'Có sẵn' }).closest('div'),
    ).toHaveTextContent('3');
    fireEvent.click(within(facet).getByRole('checkbox', { name: 'Của tổ chức' }));
    await waitFor(() =>
      expect(screen.queryByRole('row', { name: 'Mở Phân tích biến động' })).toBeNull(),
    );
    expect(screen.getByRole('row', { name: 'Mở Mẫu đối soát của tôi' })).toBeInTheDocument();
  });

  it('panel marks a skill not visible in this Data Space', async () => {
    const saved = await saveAsTemplate('agent-reconcile', { name: 'Mẫu có kỹ năng riêng' });
    server.use(
      http.get('*/v1/agent-templates/:id', () =>
        HttpResponse.json({
          ...saved,
          skills: [
            { id: 'skill-a', name: 'So sánh kỳ', visible: true },
            { id: 'skill-private-fx', name: null, visible: false },
          ],
        }),
      ),
    );
    wrap();
    fireEvent.click(await rowOf('Mẫu có kỹ năng riêng'));
    const panel = await screen.findByRole('complementary', {
      name: 'Chi tiết mẫu Mẫu có kỹ năng riêng',
    });
    expect(await within(panel).findByText('So sánh kỳ', {}, SLOW)).toBeInTheDocument();
    expect(within(panel).queryByText(/skill-private-fx/)).toBeNull();
    expect(
      within(panel).getByText('1 kỹ năng không dùng được ở Data Space này'),
    ).toBeInTheDocument();
  });

  it('Dùng mẫu này opens Create agent with the template', async () => {
    wrap();
    fireEvent.click(await rowOf('Phân tích biến động'));
    const panel = await screen.findByRole('complementary', {
      name: 'Chi tiết mẫu Phân tích biến động',
    });
    fireEvent.click(within(panel).getByRole('button', { name: 'Dùng mẫu này' }));
    expect(navigate).toHaveBeenCalledWith(
      'agents',
      'BUILDER',
      '642241c5-26a1-547f-a73b-20c91b53ff47',
    );
  });

  it('a built-in template offers neither rename nor delete', async () => {
    wrap();
    await openMenu('Phân tích biến động');
    expect(await screen.findByRole('menuitem', { name: 'Dùng mẫu này' })).toBeInTheDocument();
    expect(screen.queryByRole('menuitem', { name: 'Đổi tên' })).toBeNull();
    expect(screen.queryByRole('menuitem', { name: 'Xoá' })).toBeNull();
  });

  it('renames and deletes a template of the organisation', async () => {
    await saveAsTemplate('agent-reconcile', { name: 'Mẫu cũ' });
    wrap();
    await openMenu('Mẫu cũ');
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Đổi tên' }));
    const dialog = await screen.findByRole('dialog', { name: 'Đổi tên mẫu' });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Tên mẫu' }), {
      target: { value: 'Mẫu mới' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    await rowOf('Mẫu mới');

    await openMenu('Mẫu mới');
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Xoá' }));
    const ask = await screen.findByRole('alertdialog', { name: 'Xoá mẫu này?' });
    fireEvent.click(within(ask).getByRole('button', { name: 'Xoá' }));
    await waitFor(() => expect(screen.queryByRole('row', { name: 'Mở Mẫu mới' })).toBeNull(), SLOW);
  });

  it('the panel of an organisation template renames and deletes it', async () => {
    await saveAsTemplate('agent-reconcile', { name: 'Mẫu trong panel' });
    wrap();
    fireEvent.click(await rowOf('Mẫu trong panel'));
    const panel = await screen.findByRole('complementary', {
      name: 'Chi tiết mẫu Mẫu trong panel',
    });
    expect(within(panel).getByRole('button', { name: 'Xoá' })).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole('button', { name: 'Đổi tên' }));
    expect(await screen.findByRole('dialog', { name: 'Đổi tên mẫu' })).toBeInTheDocument();
  });

  it('Dùng mẫu này is hidden without create_agent', async () => {
    held.capabilities = new Set();
    wrap();
    fireEvent.click(await rowOf('Phân tích biến động'));
    const panel = await screen.findByRole('complementary', {
      name: 'Chi tiết mẫu Phân tích biến động',
    });
    expect(within(panel).queryByRole('button', { name: 'Dùng mẫu này' })).toBeNull();
    expect(within(panel).queryByRole('button', { name: 'Đổi tên' })).toBeNull();
  });

  it('a 403 shows Thiếu quyền', async () => {
    server.use(
      http.get('*/v1/agent-templates', () =>
        HttpResponse.json(
          {
            type: 'forbidden',
            title: 'forbidden',
            status: 403,
            code: 'forbidden',
            detail: 'Không đủ quyền.',
          },
          { status: 403, headers: { 'Content-Type': 'application/problem+json' } },
        ),
      ),
    );
    wrap();
    expect(
      await screen.findByRole('heading', { name: /Bạn chưa có quyền xem danh sách mẫu/ }, SLOW),
    ).toBeInTheDocument();
  });
});

describe('Agent Hub, tab Agent trong Data Space', () => {
  it('copy and save-as-template hidden without capability or can_manage', async () => {
    held.capabilities = new Set();
    await openAgentsTab();
    await openMenu('Agent Đối soát');
    expect(screen.queryByRole('menuitem', { name: 'Sao chép' })).toBeNull();
    expect(screen.queryByRole('menuitem', { name: 'Lưu thành mẫu' })).toBeNull();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
  });

  it('save-as-template needs can_manage on the agent', async () => {
    server.use(
      http.get('*/v1/agents', () =>
        HttpResponse.json({
          items: agentsFixture().map((a) => ({ ...a, can_manage: false })),
          next_page_token: '',
        }),
      ),
    );
    await openAgentsTab();
    await openMenu('Agent Đối soát');
    expect(await screen.findByRole('menuitem', { name: 'Sao chép' })).toBeInTheDocument();
    expect(screen.queryByRole('menuitem', { name: 'Lưu thành mẫu' })).toBeNull();
  });

  it('copy names skipped skills', async () => {
    await saveConfig('agent-reconcile', {
      goal: 'So số nội bộ với báo cáo đã nộp',
      autonomy: 'propose_approve',
      checkpoints: [],
      denied_actions: [],
      tools: [],
      skill_ids: ['skill-variance-v4', 'skill-private-fx'],
    });
    await openAgentsTab();
    await openMenu('Agent Đối soát');
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Sao chép' }));
    const dialog = await screen.findByRole('dialog', { name: 'Sao chép Agent Đối soát' });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Mã agent' }), {
      target: { value: 'RECONCILE_2' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Sao chép' }));
    expect(
      await screen.findByText(/Đã bỏ 1 kỹ năng không dùng được ở Data Space này/, {}, SLOW),
    ).toBeInTheDocument();
    expect(screen.queryByText(/skill-private-fx/)).toBeNull();
  });

  it('saves an agent as a template', async () => {
    await openAgentsTab();
    await openMenu('Agent Đối soát');
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Lưu thành mẫu' }));
    const dialog = await screen.findByRole('dialog', { name: 'Lưu Agent Đối soát thành mẫu' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu thành mẫu' }));
    expect(await screen.findByText('Đã lưu mẫu “Agent Đối soát”', {}, SLOW)).toBeInTheDocument();
  });
});
