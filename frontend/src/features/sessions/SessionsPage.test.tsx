/**
 * Phiên làm việc end to end against the v1 mock: the list, the notebook (stale band, agent
 * proposal, comments), sharing, and the report review with its pre-publish checks.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import ReportReviewPage from './ReportReviewPage';
import SessionsPage from './SessionsPage';

const navigate = vi.fn();
let routeId: string | undefined;
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate, routeId }) }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.use(...createHandlers()));
afterEach(() => {
  server.resetHandlers();
  navigate.mockReset();
  routeId = undefined;
});
afterAll(() => server.close());

const renderWithToast = (node: React.ReactNode) => render(<ToastProvider>{node}</ToastProvider>);

describe('SessionsPage', () => {
  it('lists the sessions and opens one by its id', async () => {
    renderWithToast(<SessionsPage />);
    fireEvent.click(await screen.findByRole('button', { name: /Điều tra nợ xấu bán lẻ T9/ }));
    expect(navigate).toHaveBeenCalledWith('analysis', 'SESSIONS', 'ws-npl-sept');
  });

  it('says there is no session yet when the list is empty', async () => {
    server.use(
      http.get('*/v1/workspaces', () => HttpResponse.json({ items: [], next_page_token: '' })),
    );
    renderWithToast(<SessionsPage />);
    expect(await screen.findByRole('heading', { name: 'Chưa có phiên nào' })).toBeInTheDocument();
  });

  it('creates a blank notebook instead of opening Ask', async () => {
    renderWithToast(<SessionsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Notebook mới' }));
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith(
        'analysis',
        'SESSIONS',
        expect.stringMatching(/^ws-new-/),
      ),
    );
  });

  it('opens the Ask conversation when the notebook came from one', async () => {
    routeId = 'ws-reconcile-sept';
    renderWithToast(<SessionsPage />);
    expect(await screen.findByRole('link', { name: 'Dạng hội thoại' })).toHaveAttribute(
      'href',
      expect.stringContaining('/analysis/ask/conv-reconcile-sept'),
    );
  });

  it('shows the notebook, re-runs the stale tiles and accepts the agent proposal', async () => {
    routeId = 'ws-npl-sept';
    renderWithToast(<SessionsPage />);
    expect(await screen.findAllByRole('article')).toHaveLength(5);
    expect(screen.getByText(/tham số phiên: kỳ = T9\/2026, phạm vi = Bán lẻ/)).toBeInTheDocument();
    expect(screen.getByText(/Ô 2 và 4 dùng số cũ và cần chạy lại/)).toBeInTheDocument();
    expect(screen.getAllByText('Cần chạy lại')).toHaveLength(2);

    fireEvent.click(screen.getByRole('button', { name: 'Chạy lại 2 ô' }));
    await waitFor(() => expect(screen.queryByText('Cần chạy lại')).toBeNull());

    const proposal = screen.getByRole('article', { name: /Ô 5 · Kiểm tra khoản cơ cấu/ });
    expect(within(proposal).getByText('Đề xuất của agent')).toBeInTheDocument();
    fireEvent.click(within(proposal).getByRole('button', { name: 'Thêm ô' }));
    await waitFor(() =>
      expect(within(proposal).queryByRole('button', { name: 'Thêm ô' })).toBeNull(),
    );
  });

  it('shows the comments and the task of a tile, and adds a comment', async () => {
    routeId = 'ws-npl-sept';
    renderWithToast(<SessionsPage />);
    const panel = await screen.findByRole('complementary', { name: 'Bình luận' });
    expect(
      within(panel).getByRole('heading', { name: 'Ô 2 · Nợ xấu theo vùng' }),
    ).toBeInTheDocument();
    expect(await within(panel).findByText(/Bản v4 chưa tính cơ cấu lần 2/)).toBeInTheDocument();
    expect(
      within(panel).getByText('Xác nhận định nghĩa nợ xấu cho khoản cơ cấu lần 2'),
    ).toBeInTheDocument();

    const box = within(panel).getByRole('textbox', { name: 'Bình luận' });
    fireEvent.change(box, { target: { value: 'Đã xem, đồng ý.' } });
    fireEvent.submit(box.closest('form')!);
    expect(await within(panel).findByText('Đã xem, đồng ý.')).toBeInTheDocument();
  });

  it('opens Cách tính and interpretation chips for an Ask answer tile', async () => {
    routeId = 'ws-npl-sept';
    renderWithToast(<SessionsPage />);
    await screen.findAllByRole('article');
    const questionTile = screen.getByRole('article', { name: 'Ô 1 · Câu hỏi' });
    fireEvent.click(within(questionTile).getByRole('button', { name: 'Câu hỏi' }));
    const panel = await screen.findByRole('complementary', { name: 'Cách tính' });
    expect(await within(panel).findByRole('heading', { name: 'Cách tính' })).toBeInTheDocument();
    const chips = within(panel).getByRole('list', { name: 'Hệ thống hiểu là' });
    expect(within(chips).getByText('Chỉ số')).toBeInTheDocument();
    expect(within(chips).getByText(/Tỷ lệ nợ xấu/)).toBeInTheDocument();
  });

  it('shares the session and previews what a narrow-scope recipient sees', async () => {
    routeId = 'ws-npl-sept';
    renderWithToast(<SessionsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Chia sẻ' }));
    const dialog = await screen.findByRole('dialog', {
      name: /Chia sẻ “Điều tra nợ xấu bán lẻ T9”/,
    });
    expect(await within(dialog).findByText('Lê Minh Châu')).toBeInTheDocument();
    expect(within(dialog).getByText(/câu kết luận về DH Bắc Bộ được ẩn/)).toBeInTheDocument();

    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Thêm người, nhóm' }), {
      target: { value: 'Trần' },
    });
    fireEvent.click(await within(dialog).findByRole('button', { name: /Trần Bảo An/ }));
    expect(within(dialog).getByText('Trần Bảo An')).toBeInTheDocument();

    fireEvent.click(within(dialog).getAllByRole('button', { name: 'Chia sẻ' }).at(-1)!);
    expect(await screen.findByText('Đã chia sẻ “Điều tra nợ xấu bán lẻ T9”')).toBeInTheDocument();
  });

  it('opens the session report that is waiting for review', async () => {
    routeId = 'ws-npl-sept';
    renderWithToast(<SessionsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo báo cáo' }));
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith('analysis', 'REPORT', 'report-risk-sept'),
    );
  });

  it('draws a workspace as the api sends it, without the PROPOSAL fields', async () => {
    const at = new Date().toISOString();
    const tile = (id: string, position: number, extra: object) => ({
      id,
      workspace_id: 'ws-api',
      position,
      kind: 'sql',
      title: null,
      spec: {},
      depends_on: [],
      author_kind: 'user',
      agent_suggestion_state: null,
      latest_snapshot_id: null,
      stale: false,
      created_at: at,
      updated_at: at,
      ...extra,
    });
    server.use(
      http.get('*/v1/workspaces/:id', () =>
        HttpResponse.json({
          id: 'ws-api',
          data_space_id: 'ds',
          owner_id: 'u',
          title: 'Phiên từ api',
          description: null,
          params: { kỳ: 'T10/2026' },
          template_of_skill_id: null,
          created_from: 'blank',
          created_from_ref: null,
          tile_count: 3,
          last_refreshed_at: null,
          status: 'active',
          created_at: at,
          updated_at: at,
          participants: [],
          permission: 'owner',
          tiles: [
            tile('t-2', 2, {
              spec: { sql: 'select 2' },
              stale: true,
              access: 'denied',
              stale_data: true,
              definition_changed: true,
            }),
            tile('t-1', 1, { title: 'Mở đầu', kind: 'text', spec: { md: '# Mở đầu' } }),
            tile('t-3', 3, { author_kind: 'agent', agent_suggestion_state: 'dismissed' }),
          ],
        }),
      ),
    );
    routeId = 'ws-api';
    renderWithToast(<SessionsPage />);
    const tiles = await screen.findAllByRole('article');
    expect(tiles.map((t) => t.getAttribute('aria-label'))).toEqual(['Ô 1 · Mở đầu', 'Ô 2 · SQL']);
    expect(screen.getByText('select 2')).toBeInTheDocument();
    expect(screen.getByText(/tham số phiên: kỳ = T10\/2026/)).toBeInTheDocument();
    expect(screen.getByText('Ô 2 dùng số cũ và cần chạy lại.')).toBeInTheDocument();
    // AC-02-03-02: the tile on data hidden from the reader says so; the other one does not.
    expect(within(tiles[1]).getByText('Không có quyền xem dữ liệu của ô này')).toBeInTheDocument();
    expect(within(tiles[0]).queryByText(/Không có quyền/)).toBeNull();
    // AC-02-02-02, AC-02-02-05: what its last refresh found is said on the tile.
    expect(within(tiles[1]).getByText('Đã tính theo định nghĩa mới')).toBeInTheDocument();
    expect(within(tiles[1]).getByText('Dữ liệu cũ')).toBeInTheDocument();
  });

  it('keeps the page usable when the session fails to load', async () => {
    routeId = 'ws-missing';
    renderWithToast(<SessionsPage />);
    expect(await screen.findByText(/Không tải được phiên làm việc/)).toBeInTheDocument();
  });

  it('AC-02-06-03 bỏ đề xuất thì không còn ô', async () => {
    routeId = 'ws-npl-sept';
    renderWithToast(<SessionsPage />);
    const proposal = await screen.findByRole('article', { name: /Ô 5 · Kiểm tra khoản cơ cấu/ });
    fireEvent.click(within(proposal).getByRole('button', { name: 'Bỏ' }));
    await waitFor(() =>
      expect(screen.queryByRole('article', { name: /Kiểm tra khoản cơ cấu/ })).toBeNull(),
    );
  });

  it('AC-02-06-03 nhận đề xuất thì ô được thêm vào phiên', async () => {
    routeId = 'ws-npl-sept';
    renderWithToast(<SessionsPage />);
    const proposal = await screen.findByRole('article', { name: /Ô 5 · Kiểm tra khoản cơ cấu/ });
    fireEvent.click(within(proposal).getByRole('button', { name: 'Thêm ô' }));
    await waitFor(() =>
      expect(within(proposal).queryByRole('button', { name: 'Thêm ô' })).toBeNull(),
    );
    expect(
      screen.getByRole('article', { name: /Ô 5 · Kiểm tra khoản cơ cấu/ }),
    ).toBeInTheDocument();
    expect(within(proposal).queryByText('Đề xuất của agent')).toBeNull();
  });

  it('AC-02-01-04 ô không có chiều chi nhánh giữ kết quả và hiện không áp bộ lọc', async () => {
    const at = new Date().toISOString();
    const tile = (id: string, position: number, title: string, spec: object) => ({
      id,
      workspace_id: 'ws-filter',
      position,
      kind: 'sql',
      title,
      spec,
      depends_on: [],
      author_kind: 'user',
      agent_suggestion_state: null,
      latest_snapshot_id: null,
      stale: false,
      created_at: at,
      updated_at: at,
    });
    server.use(
      http.get('*/v1/workspaces/:id', () =>
        HttpResponse.json({
          id: 'ws-filter',
          data_space_id: 'ds',
          owner_id: 'u',
          title: 'Phiên lọc',
          description: null,
          params: { 'chi nhánh': 'Hà Nội' },
          template_of_skill_id: null,
          created_from: 'blank',
          created_from_ref: null,
          tile_count: 2,
          last_refreshed_at: null,
          status: 'active',
          created_at: at,
          updated_at: at,
          participants: [],
          permission: 'owner',
          tiles: [
            tile('t-all', 1, 'Toàn hàng', { sql: 'SELECT total FROM company', dimensions: [] }),
            tile('t-branch', 2, 'Theo chi nhánh', {
              summary: '1,84% tại Hà Nội',
              dimensions: ['chi nhánh'],
            }),
          ],
        }),
      ),
    );
    routeId = 'ws-filter';
    renderWithToast(<SessionsPage />);
    const whole = await screen.findByRole('article', { name: 'Ô 1 · Toàn hàng' });
    expect(within(whole).getByText('SELECT total FROM company')).toBeInTheDocument();
    expect(await within(whole).findByText('không áp bộ lọc')).toBeInTheDocument();
    const branch = screen.getByRole('article', { name: 'Ô 2 · Theo chi nhánh' });
    expect(within(branch).getByText('1,84% tại Hà Nội')).toBeInTheDocument();
    expect(within(branch).queryByText('không áp bộ lọc')).toBeNull();
  });

  it('AC-02-03-02 ô không có quyền hiện không có quyền, ô khác vẫn hiện số', async () => {
    const at = new Date().toISOString();
    const tile = (id: string, position: number, title: string, summary: string) => ({
      id,
      workspace_id: 'ws-rights',
      position,
      kind: 'sql',
      title,
      spec: { summary },
      depends_on: [],
      author_kind: 'user',
      agent_suggestion_state: null,
      latest_snapshot_id: null,
      stale: false,
      created_at: at,
      updated_at: at,
    });
    server.use(
      http.get('*/v1/workspaces/:id', () =>
        HttpResponse.json({
          id: 'ws-rights',
          data_space_id: 'ds',
          owner_id: 'u',
          title: 'Phiên quyền',
          description: null,
          params: {},
          template_of_skill_id: null,
          created_from: 'blank',
          created_from_ref: null,
          tile_count: 2,
          last_refreshed_at: null,
          status: 'active',
          created_at: at,
          updated_at: at,
          participants: [],
          permission: 'view',
          tiles: [
            tile('t-hidden', 1, 'Dư nợ chi tiết', 'không có quyền'),
            tile('t-open', 2, 'Nợ xấu theo vùng', '1,84%'),
          ],
        }),
      ),
    );
    routeId = 'ws-rights';
    renderWithToast(<SessionsPage />);
    const hidden = await screen.findByRole('article', { name: 'Ô 1 · Dư nợ chi tiết' });
    expect(within(hidden).getByText('không có quyền')).toBeInTheDocument();
    expect(within(hidden).queryByText('1,84%')).toBeNull();
    expect(screen.getByRole('article', { name: 'Ô 2 · Nợ xấu theo vùng' })).toHaveTextContent(
      '1,84%',
    );
  });

  it('AC-02-05-06 bình luận trên ô đã đổi mang nhãn ô đã thay đổi', async () => {
    routeId = 'ws-npl-sept';
    server.use(
      http.get('*/v1/tiles/:tileId/comments', ({ params }) =>
        HttpResponse.json({
          items:
            params.tileId === 'tile-npl-region'
              ? [
                  {
                    id: 'c-old',
                    tile_id: 'tile-npl-region',
                    author: { kind: 'person', name: 'Lê Minh Châu' },
                    body: 'Viết khi ô còn bản cũ',
                    created_at: new Date().toISOString(),
                    tile_changed: true,
                  },
                  {
                    id: 'c-new',
                    tile_id: 'tile-npl-region',
                    author: { kind: 'person', name: 'Đỗ Hải Yến' },
                    body: 'Viết sau khi ô đổi',
                    created_at: new Date().toISOString(),
                    tile_changed: false,
                  },
                ]
              : [],
          tasks: [],
          next_page_token: '',
        }),
      ),
    );
    renderWithToast(<SessionsPage />);
    const panel = await screen.findByRole('complementary', { name: 'Bình luận' });
    expect(await within(panel).findByText('ô đã thay đổi')).toBeInTheDocument();
    expect(within(panel).getAllByText('ô đã thay đổi')).toHaveLength(1);
    expect(within(panel).getByText('Viết sau khi ô đổi')).toBeInTheDocument();
  });

  it('AC-02-05-05 hỏi chia sẻ phiên khi nhắc người chưa xem được', async () => {
    routeId = 'ws-npl-sept';
    renderWithToast(<SessionsPage />);
    const panel = await screen.findByRole('complementary', { name: 'Bình luận' });
    const box = within(panel).getByRole('textbox', { name: 'Bình luận' });
    fireEvent.change(box, { target: { value: '@Trần xem giúp ô này' } });
    fireEvent.submit(box.closest('form')!);
    const ask = await screen.findByRole('alertdialog', {
      name: 'Chia sẻ phiên cho người được nhắc?',
    });
    expect(within(ask).getByText(/không nhận nội dung/)).toBeInTheDocument();
    fireEvent.click(within(ask).getByRole('button', { name: 'Chưa chia sẻ' }));
    expect(await within(panel).findByText('@Trần xem giúp ô này')).toBeInTheDocument();
    expect(screen.queryByRole('dialog', { name: /Chia sẻ “/ })).toBeNull();
  });

  it('AC-02-03-03 không chia sẻ cho người chưa là thành viên và gợi ý cấp quyền', async () => {
    routeId = 'ws-npl-sept';
    const saved: { principal_id: string }[][] = [];
    server.use(
      http.post('*/v1/workspaces/:id/shares:preview', async ({ request }) => {
        const body = (await request.json()) as {
          shares: { principal_id: string; principal_type: string; permission: string }[];
        };
        return HttpResponse.json({
          items: body.shares.map((share) => ({
            principal_type: share.principal_type,
            principal_id: share.principal_id,
            permission: share.permission,
            can_open: share.principal_id !== 'u-an',
            reason: share.principal_id === 'u-an' ? 'not_data_space_member' : null,
            row_scope_limited: false,
            visible_tile_ids: [],
            hidden_tiles: [],
          })),
        });
      }),
      http.put('*/v1/workspaces/:id/shares', async ({ request }) => {
        const body = (await request.json()) as { shares: { principal_id: string }[] };
        saved.push(body.shares);
        return HttpResponse.json({ items: [], next_page_token: '' });
      }),
    );
    renderWithToast(<SessionsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Chia sẻ' }));
    const dialog = await screen.findByRole('dialog', { name: /Chia sẻ “/ });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Thêm người, nhóm' }), {
      target: { value: 'Trần' },
    });
    fireEvent.click(await within(dialog).findByRole('button', { name: /Trần Bảo An/ }));
    expect(await within(dialog).findByText(/Gửi yêu cầu cấp quyền/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getAllByRole('button', { name: 'Chia sẻ' }).at(-1)!);
    await waitFor(() => expect(saved.length).toBe(1));
    expect(saved[0].map((share) => share.principal_id)).not.toContain('u-an');
  });
});

describe('ReportReviewPage', () => {
  it('shows the report with its checks and keeps Phát hành closed while one fails', async () => {
    routeId = 'report-risk-sept';
    renderWithToast(<ReportReviewPage />);
    expect(
      await screen.findByRole('heading', { name: 'Nợ xấu bán lẻ tháng 9/2026' }),
    ).toBeInTheDocument();
    expect(screen.getByText('chưa gắn nguồn')).toBeInTheDocument();
    expect(screen.getByText('“19 khoản” chưa gắn nguồn')).toBeInTheDocument();
    expect(screen.getByText('Chờ duyệt')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Phát hành' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });

  it('publishes once every check passes', async () => {
    routeId = 'report-risk-sept';
    // A copy whose checks all pass.
    const passing = {
      id: 'report-risk-sept',
      workspace_id: 'ws-npl-sept',
      status: 'pending_review',
      drafted_by: 'Agent Báo cáo',
      tile_count: 4,
      drafted_at: new Date().toISOString(),
      reviewer_name: 'Phạm Đức Long',
      document: {
        heading: 'Nợ xấu bán lẻ tháng 9/2026',
        summary: '',
        figures: [],
        recommendation: '',
      },
      checks: [{ ok: true, title: 'Số có căn cứ', detail: '12/12 số gắn với ô hoặc chỉ số' }],
      recipients_text: 'GRP-RISK-ANALYST',
    };
    const published: string[] = [];
    // :publish answers with the bare report row; the page reads the review again.
    server.use(
      http.get('*/v1/session-reports/:id', () =>
        HttpResponse.json(published.length ? { ...passing, status: 'published' } : passing),
      ),
      http.post('*/v1/session-reports/:action', ({ params }) => {
        published.push(String(params.action));
        return HttpResponse.json({ id: passing.id, status: 'published' });
      }),
    );
    renderWithToast(<ReportReviewPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Phát hành' }));
    expect(await screen.findByText('Đã phát hành')).toBeInTheDocument();
    expect(published).toEqual(['report-risk-sept:publish']);
  });

  it('says only what the api row holds: no tile count, reviewer or recipients it does not send', async () => {
    routeId = 'report-wire';
    // ReportView as the api sends it: no drafter, tile count, reviewer or recipients.
    server.use(
      http.get('*/v1/session-reports/:id', () =>
        HttpResponse.json({
          id: 'report-wire',
          workspace_id: 'ws-npl-sept',
          status: 'ready',
          title: 'Nợ xấu bán lẻ tháng 9/2026',
          body_ref: 'reports/report-wire.md',
          checks: { grounded: { ok: true, title: 'Số có căn cứ', detail: '' } },
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          approved_by: null,
          published_at: null,
          hitl_request_id: null,
          version: 1,
        }),
      ),
      http.get('*/v1/session-reports/:id/document', () =>
        HttpResponse.json({ code: 'not_found' }, { status: 404 }),
      ),
    );
    renderWithToast(<ReportReviewPage />);
    expect(await screen.findByText('Chờ duyệt')).toBeInTheDocument();
    expect(screen.getByText(/^Agent Báo cáo soạn từ các ô của phiên lúc/)).toBeInTheDocument();
    expect(screen.queryByText(/0 ô/)).not.toBeInTheDocument();
    expect(screen.queryByText(/· người duyệt/)).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Gửi tới' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Sửa nội dung' })).not.toBeInTheDocument();
  });

  it('asks for a note before requesting changes', async () => {
    routeId = 'report-risk-sept';
    renderWithToast(<ReportReviewPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Yêu cầu sửa' }));
    fireEvent.click(screen.getByRole('button', { name: 'Gửi yêu cầu' }));
    expect(screen.getByText(/Ghi điều cần sửa/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole('textbox', { name: 'Điều cần sửa' }), {
      target: { value: 'Gắn “19 khoản” với ô 5.' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi yêu cầu' }));
    expect(await screen.findByText('Đã yêu cầu sửa')).toBeInTheDocument();
  });

  it('AC-02-07-04 nhận định độ tin thấp giữ báo cáo nháp và đánh dấu đoạn', async () => {
    routeId = 'report-confidence';
    server.use(
      http.get('*/v1/session-reports/:id', () =>
        HttpResponse.json({
          id: 'report-confidence',
          workspace_id: 'ws-npl-sept',
          status: 'draft',
          title: 'Nợ xấu bán lẻ tháng 9/2026',
          body_ref: 'reports/report-confidence.md',
          checks: [{ ok: false, title: 'Độ tin cậy', detail: 'Một nhận định còn độ tin thấp' }],
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          approved_by: null,
          published_at: null,
          hitl_request_id: null,
          version: 1,
          document: {
            heading: 'Nợ xấu bán lẻ tháng 9/2026',
            summary: '',
            figures: [],
            recommendation: 'Nợ có thể tăng tiếp nếu cơ cấu chưa được xác nhận.',
          },
        }),
      ),
      http.get('*/v1/session-reports/:id/document', () =>
        HttpResponse.json({ code: 'not_found' }, { status: 404 }),
      ),
    );
    renderWithToast(<ReportReviewPage />);
    expect(await screen.findByText('Đang soạn')).toBeInTheDocument();
    expect(screen.getByText('độ tin thấp')).toBeInTheDocument();
    expect(screen.getByText(/Nợ có thể tăng tiếp/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Phát hành' })).toBeNull();
  });

  it('AC-02-07-07 đoạn đang kiểm tra thì không phát hành được', async () => {
    routeId = 'report-reviewing';
    server.use(
      http.get('*/v1/session-reports/:id', () =>
        HttpResponse.json({
          id: 'report-reviewing',
          workspace_id: 'ws-npl-sept',
          status: 'ready',
          title: 'Nợ xấu bán lẻ tháng 9/2026',
          body_ref: 'reports/report-reviewing.md',
          checks: [{ ok: true, title: 'Số có căn cứ', detail: 'đạt' }],
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          approved_by: null,
          published_at: null,
          hitl_request_id: null,
          version: 1,
          document: {
            heading: 'Nợ xấu bán lẻ tháng 9/2026',
            summary: 'Đoạn này đang kiểm tra lại với số đã nộp.',
            figures: [],
            recommendation: '',
          },
        }),
      ),
      http.get('*/v1/session-reports/:id/document', () =>
        HttpResponse.json({ code: 'not_found' }, { status: 404 }),
      ),
    );
    renderWithToast(<ReportReviewPage />);
    expect(
      await screen.findByText('Đoạn mang nhãn đang kiểm tra, chưa phát hành được.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Phát hành' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });
});
