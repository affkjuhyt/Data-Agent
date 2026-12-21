/**
 * P03 Kỹ năng, library side, against the v1 mock: the library and its filters, sharing a
 * certified skill, reviewing a pending version through its skill_publish proposal, the agent's
 * suggestions, and the tool catalogue.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import SkillLibraryPage from './SkillLibraryPage';
import SkillSuggestionsPage from './SkillSuggestionsPage';
import SkillsToolsPage from './SkillsToolsPage';
import SkillVersionsPage from './SkillVersionsPage';

const navigate = vi.fn();
let routeId = '';
const held = vi.hoisted(() => ({ capabilities: new Set<string>() }));
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate, routeId }) }));
vi.mock('../../components/shell/useCapabilities', () => ({
  useCapabilities: () => held.capabilities,
}));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  routeId = '';
  held.capabilities = new Set(['approve', 'create_skill']);
  server.resetHandlers(...createHandlers());
});
afterEach(() => navigate.mockReset());
afterAll(() => server.close());

const wrap = (ui: React.ReactNode) => render(<ToastProvider>{ui}</ToastProvider>);

describe('SkillLibraryPage', () => {
  it('lists the skills, filters by origin and opens one to run', async () => {
    wrap(<SkillLibraryPage />);
    expect(await screen.findByRole('button', { name: 'Phân rã biến động' })).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: 'Tất cả 11' })).toBeChecked();
    expect(screen.getByText('412 lượt')).toBeInTheDocument();
    expect(screen.getByText('Ngừng · thay bằng v3')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('radio', { name: 'Toàn tổ chức 5' }));
    expect(screen.queryByRole('button', { name: 'Dự báo thử 13 tuần' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'So sánh kỳ' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'So sánh kỳ' }));
    expect(navigate).toHaveBeenCalledWith('agents', 'SKILL_RUN', 'sk-period-compare');
  });

  it('creates an empty draft and opens it in the editor', async () => {
    wrap(<SkillLibraryPage />);
    await screen.findByRole('button', { name: 'Phân rã biến động' });
    fireEvent.click(screen.getByRole('button', { name: 'Kỹ năng mới' }));
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith('agents', 'SKILL_EDITOR', 'sk-new-1'),
    );
  });

  it('shares a certified skill; only certified skills offer it', async () => {
    wrap(<SkillLibraryPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Thao tác với Dự báo thử 13 tuần' }));
    expect(screen.queryByRole('menuitem', { name: 'Chia sẻ' })).not.toBeInTheDocument();
    // An open menu is modal: it closes before another one opens.
    fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' });

    fireEvent.click(screen.getByRole('button', { name: 'Thao tác với Phân rã biến động' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Chia sẻ' }));
    const dialog = await screen.findByRole('alertdialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Chia sẻ cho' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Toàn tổ chức' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Chia sẻ' }));
    expect(
      await screen.findByText('Đã gửi quản trị viên duyệt chia sẻ Phân rã biến động'),
    ).toBeInTheDocument();
  });
});

describe('SkillVersionsPage', () => {
  it('opens the first skill waiting for review and publishes it after confirming', async () => {
    wrap(<SkillVersionsPage />);
    expect(
      await screen.findByText('3 phiên bản · v3 chờ duyệt · v2 đang dùng'),
    ).toBeInTheDocument();
    expect(await screen.findByText('Kiểm định 12/12 đạt')).toBeInTheDocument();
    expect(screen.getByText('Data Space')).toBeInTheDocument();
    expect(screen.getByText(/v2 ngừng dùng sau 30 ngày/)).toBeInTheDocument();
    expect(screen.getByRole('complementary', { name: 'Trước khi duyệt' }).className).not.toContain(
      'hidden',
    );

    fireEvent.click(screen.getByRole('button', { name: 'Duyệt và phát hành v3' }));
    const dialog = await screen.findByRole('alertdialog');
    expect(
      within(dialog).getByText(
        'Agent đang dùng v2 không tự nâng cấp; chủ sở hữu từng agent sẽ được thông báo.',
      ),
    ).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xuất bản' }));
    expect(await screen.findByText('Đã phát hành Phân nhóm khách hàng v3')).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.queryByRole('button', { name: 'Duyệt và phát hành v3' }),
      ).not.toBeInTheDocument(),
    );
    expect(screen.getByText('Ngừng 07/11 · thay bằng v3')).toBeInTheDocument();
  });

  it('cannot approve once the publish proposal is no longer open', async () => {
    routeId = 'sk-segment';
    server.use(http.get('*/v1/inbox', () => HttpResponse.json({ items: [], next_page_token: '' })));
    wrap(<SkillVersionsPage />);
    expect(await screen.findByRole('button', { name: 'Duyệt và phát hành v3' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });

  it('asks for a note before sending changes back to the author', async () => {
    routeId = 'sk-segment';
    wrap(<SkillVersionsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Yêu cầu sửa' }));
    const dialog = await screen.findByRole('alertdialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gửi yêu cầu' }));
    expect(await within(dialog).findByText('Ghi điều cần sửa.')).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText('Điều cần sửa'), {
      target: { value: 'Giữ lại biến thu nhập cho nhóm tự doanh' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gửi yêu cầu' }));
    expect(await screen.findByText('Đã trả v3 về Đỗ Hải Yến')).toBeInTheDocument();
  });

  it('says so when nothing waits for review', async () => {
    // Approve the only pending version first, then the rail entry has nothing to show.
    const { unmount } = wrap(<SkillVersionsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Duyệt và phát hành v3' }));
    fireEvent.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Xuất bản' }),
    );
    await screen.findByText('Đã phát hành Phân nhóm khách hàng v3');
    unmount();
    wrap(<SkillVersionsPage />);
    expect(await screen.findByText('Không có phiên bản nào chờ duyệt')).toBeInTheDocument();
  });
});

describe('SkillSuggestionsPage', () => {
  it('shows the repeated chains, their occurrences, and creates a skill from the first session', async () => {
    wrap(<SkillSuggestionsPage />);
    expect(await screen.findByText('Đối soát số với báo cáo đã nộp')).toBeInTheDocument();
    expect(
      screen.getByText(
        'Lấy số đã nộp → lấy số nội bộ cùng kỳ → so từng chỉ tiêu → khoanh vùng chênh lệch',
      ),
    ).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole('button', { name: 'Xem các lần lặp' })[0]);
    expect(
      screen.getByRole('list', { name: 'Các lần lặp của Đối soát số với báo cáo đã nộp' }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole('button', { name: 'Tạo kỹ năng' })[0]);
    expect(navigate).toHaveBeenCalledWith('agents', 'SKILL_FROM_SESSION', 'ws-filed-recon-q3');
  });

  it('dismisses a suggestion for 90 days', async () => {
    wrap(<SkillSuggestionsPage />);
    await screen.findByText('Kiểm tra khoản cơ cấu trong kỳ');
    fireEvent.click(screen.getAllByRole('button', { name: 'Bỏ qua' })[1]);
    expect(
      await screen.findByText(
        'Đã bỏ qua. Agent không đề xuất lại “Kiểm tra khoản cơ cấu trong kỳ” trong 90 ngày.',
      ),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.queryByRole('heading', { name: 'Kiểm tra khoản cơ cấu trong kỳ' }),
      ).not.toBeInTheDocument(),
    );
  });
});

describe('SkillsToolsPage', () => {
  it('opens on the tool catalogue, and shows skills by card and tools by level', async () => {
    wrap(<SkillsToolsPage />);
    expect(await screen.findByText('query.run')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /Công cụ/ })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('Truy vấn qua semantic layer')).toBeInTheDocument();
    const send = screen.getByText('notify.send').closest('tr')!;
    expect(within(send).getByText('Gửi ra ngoài')).toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: /Kết nối MCP/ })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Đăng ký công cụ' })).toBeNull();

    fireEvent.click(screen.getByRole('tab', { name: /Kỹ năng/ }));
    expect(await screen.findByText('Công cụ theo mức quyền')).toBeInTheDocument();
    expect(screen.getByText('Chỉ quản trị viên; agent không được gán')).toBeInTheDocument();
    expect(await screen.findByText('Agent đề xuất kỹ năng mới')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Đối soát hai nguồn/ }));
    expect(navigate).toHaveBeenCalledWith('agents', 'SKILL_RUN', 'sk-reconcile');
  });

  it('offers a source facet and names the source in the detail panel', async () => {
    wrap(<SkillsToolsPage />);
    await screen.findByText('query.run');
    // Facets start collapsed under matchMedia:false; open them to see the "Nguồn" group.
    fireEvent.click(screen.getByRole('button', { name: 'Hiện bộ lọc' }));
    const filters = screen.getByRole('complementary', { name: 'Bộ lọc' });
    expect(within(filters).getByText('Nguồn')).toBeInTheDocument();
    expect(within(filters).getByRole('checkbox', { name: /Tích hợp sẵn/ })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('row', { name: 'Mở notify.send' }));
    const panel = await screen.findByRole('complementary', { name: 'Chi tiết notify.send' });
    expect(within(panel).getByText('Nguồn')).toBeInTheDocument();
    expect(within(panel).getByText('Tích hợp sẵn')).toBeInTheDocument();
  });
});

describe('tools and skills show what the api has', () => {
  const agentWith = (id: string, name: string, tools: object[]) => ({
    id,
    name,
    status: 'active',
    current_config: { tools },
  });

  it('tool panel lists the agents using it', async () => {
    const agents = [
      agentWith('a-1', 'Agent Đối soát', [
        {
          tool: 'notify.send',
          permission_level: 'send_external',
          requires_checkpoint: true,
          allowed_targets: ['0190a1b2-0000-7000-8000-000000000001'],
        },
      ]),
      agentWith('a-2', 'Agent Báo cáo', [
        { tool: 'query.run', permission_level: 'read', requires_checkpoint: false },
      ]),
    ];
    server.use(
      http.get('*/v1/agents', () => HttpResponse.json({ items: agents, next_page_token: '' })),
      http.get('*/v1/agents/:id', ({ params }) =>
        HttpResponse.json(agents.find((a) => a.id === params.id)),
      ),
    );
    wrap(<SkillsToolsPage />);
    fireEvent.click(await screen.findByRole('row', { name: 'Mở notify.send' }));
    const panel = await screen.findByRole('complementary', { name: 'Chi tiết notify.send' });
    expect(within(panel).getByText('Checkpoint mặc định')).toBeInTheDocument();
    expect(within(panel).getByText('approve')).toBeInTheDocument();
    expect(await within(panel).findByText('Agent Đối soát')).toBeInTheDocument();
    expect(
      within(panel).getByText(/Gửi ra ngoài · cần checkpoint · 1 đích được phép/),
    ).toBeInTheDocument();
    expect(within(panel).queryByText('Agent Báo cáo')).not.toBeInTheDocument();
  });

  it('reads the agents only when a panel opens, and says so when the list is incomplete', async () => {
    const detailReads: string[] = [];
    const agents = [agentWith('a-1', 'Agent Đối soát', []), agentWith('a-2', 'Agent Báo cáo', [])];
    server.use(
      http.get('*/v1/agents', () => HttpResponse.json({ items: agents, next_page_token: '' })),
      http.get('*/v1/agents/:id', ({ params }) => {
        detailReads.push(String(params.id));
        return params.id === 'a-2'
          ? HttpResponse.json({ title: 'x', status: 500, code: 'internal' }, { status: 500 })
          : HttpResponse.json(agents[0]);
      }),
    );
    wrap(<SkillsToolsPage />);
    const row = await screen.findByRole('row', { name: 'Mở notify.send' });
    expect(detailReads).toEqual([]);
    fireEvent.click(row);
    const panel = await screen.findByRole('complementary', { name: 'Chi tiết notify.send' });
    expect(
      await within(panel).findByText(/Không tải được danh sách agent dùng công cụ/),
    ).toBeInTheDocument();
    expect(within(panel).queryByText(/Chưa agent nào được gán/)).toBeNull();
    expect(detailReads).toContain('a-2');
  });

  it('skips an agent the viewer may not open and follows the next page', async () => {
    const agents = [
      agentWith('a-1', 'Agent Một', []),
      agentWith('a-2', 'Agent Hai', [
        {
          tool: 'notify.send',
          permission_level: 'send_external',
          requires_checkpoint: true,
          allowed_targets: null,
        },
      ]),
    ];
    server.use(
      http.get('*/v1/agents', ({ request }) =>
        new URL(request.url).searchParams.get('page_token')
          ? HttpResponse.json({ items: [agents[1]], next_page_token: '' })
          : HttpResponse.json({ items: [agents[0]], next_page_token: 'p2' }),
      ),
      http.get('*/v1/agents/:id', ({ params }) =>
        params.id === 'a-1'
          ? HttpResponse.json({ title: 'x', status: 403, code: 'forbidden' }, { status: 403 })
          : HttpResponse.json(agents[1]),
      ),
    );
    wrap(<SkillsToolsPage />);
    fireEvent.click(await screen.findByRole('row', { name: 'Mở notify.send' }));
    const panel = await screen.findByRole('complementary', { name: 'Chi tiết notify.send' });
    expect(await within(panel).findByText('Agent Hai')).toBeInTheDocument();
    expect(within(panel).getByText(/không giới hạn đích/)).toBeInTheDocument();
  });

  it('skills list shows runnable reason and replaced-by', async () => {
    wrap(<SkillLibraryPage />);
    await screen.findByRole('button', { name: 'Phân nhóm khách hàng' });
    expect(screen.getByText('Thay bằng Phân rã biến động')).toBeInTheDocument();
    expect(
      screen.getByText(/Không chạy được: Kỹ năng đọc bảng bạn không có quyền xem/),
    ).toBeInTheDocument();
    expect(screen.getAllByText('Có bản đang thử').length).toBeGreaterThan(0);
    for (const header of ['Nhóm', 'Nguồn gốc', 'Cập nhật'])
      expect(screen.getByRole('columnheader', { name: header })).toBeInTheDocument();
    expect(screen.getByText('Đối soát')).toBeInTheDocument();
    expect(screen.getAllByText('Từ phiên').length).toBeGreaterThan(0);
  });

  it('no agent_count or pass_rate column', async () => {
    const { unmount } = wrap(<SkillLibraryPage />);
    await screen.findByRole('button', { name: 'Phân rã biến động' });
    expect(screen.queryByRole('columnheader', { name: /agent|đạt/i })).toBeNull();
    unmount();
    // The cards of the skills tab no longer say "N agent" or "đạt N%".
    wrap(<SkillsToolsPage />);
    fireEvent.click(await screen.findByRole('tab', { name: /Kỹ năng/ }));
    await screen.findByRole('button', { name: /Đối soát hai nguồn/ });
    expect(screen.queryByText(/\d+ agent|đạt \d+%|chưa gán agent/)).toBeNull();
  });

  it('retire a skill version', async () => {
    routeId = 'sk-segment';
    wrap(<SkillVersionsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Ngừng dùng v2' }));
    const dialog = await screen.findByRole('alertdialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Ngừng dùng' }));
    expect(await within(dialog).findByText('Ghi lý do ngừng dùng.')).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText('Lý do ngừng dùng'), {
      target: { value: 'Đã có bản thay thế' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Ngừng dùng' }));
    expect(await screen.findByText(/Đã ngừng Phân nhóm khách hàng v2/)).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Ngừng dùng v2' })).not.toBeInTheDocument(),
    );
  });

  it('retire is hidden without the approve capability', async () => {
    held.capabilities = new Set();
    routeId = 'sk-segment';
    wrap(<SkillVersionsPage />);
    await screen.findByText(/3 phiên bản/);
    expect(screen.queryByRole('button', { name: /Ngừng dùng v/ })).toBeNull();
  });

  it('accept a skill suggestion', async () => {
    wrap(<SkillSuggestionsPage />);
    fireEvent.click((await screen.findAllByRole('button', { name: 'Nhận đề xuất' }))[0]);
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith('agents', 'SKILL_EDITOR', 'sk-suggested-1'),
    );
  });

  it('accept is hidden without create_skill', async () => {
    held.capabilities = new Set();
    wrap(<SkillSuggestionsPage />);
    await screen.findByText('Đối soát số với báo cáo đã nộp');
    expect(screen.queryByRole('button', { name: 'Nhận đề xuất' })).toBeNull();
  });
});
