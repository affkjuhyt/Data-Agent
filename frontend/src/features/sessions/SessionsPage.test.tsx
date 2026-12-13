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
    // AC-02-05-06: a comment written on an earlier result of the tile says the tile changed.
    expect(within(panel).getAllByText('Ô đã thay đổi')).toHaveLength(1);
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

  it('draws the new numbers of a tile once its stale tiles are run again', async () => {
    // As the api does it: POST :refresh answers 202 and queues the re-run; the worker writes a
    // new snapshot later, after the read that follows the POST.
    const at = new Date().toISOString();
    let run = 'run-before';
    let refreshed = false;
    let readsSinceRefresh = 0;
    server.use(
      http.get('*/v1/workspaces/:id', () => {
        if (refreshed && ++readsSinceRefresh === 2) run = 'run-after';
        return HttpResponse.json({
          id: 'ws-board',
          data_space_id: 'ds',
          owner_id: 'u',
          title: 'Bảng doanh thu',
          description: null,
          params: {},
          template_of_skill_id: null,
          created_from: 'blank',
          created_from_ref: null,
          tile_count: 1,
          last_refreshed_at: null,
          status: 'active',
          created_at: at,
          updated_at: at,
          participants: [],
          permission: 'owner',
          tiles: [
            {
              id: 't-board-revenue',
              workspace_id: 'ws-board',
              position: 1,
              kind: 'sql',
              title: 'Doanh thu',
              spec: { sql: 'select revenue' },
              depends_on: [],
              author_kind: 'user',
              agent_suggestion_state: null,
              latest_snapshot_id: run === 'run-after' ? 'snap-2' : 'snap-1',
              stale: run === 'run-before',
              created_at: at,
              updated_at: at,
            },
          ],
        });
      }),
      http.post('*/v1/workspaces/:action', () => {
        refreshed = true;
        return HttpResponse.json(
          { id: 'refresh', status: 'queued', poll_after_ms: 1000 },
          { status: 202 },
        );
      }),
      http.get('*/v1/tiles/:id/snapshots', () =>
        HttpResponse.json({
          items: [
            {
              id: run === 'run-after' ? 'snap-2' : 'snap-1',
              is_latest: true,
              status: 'ok',
              query_run_ids: [run],
              summary: {},
            },
          ],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/query-runs/:id/rows', ({ params }) =>
        HttpResponse.json({
          columns: [
            { name: 'Kỳ', type: 'text' },
            { name: 'Doanh thu', type: 'numeric' },
          ],
          items: [['T9', params.id === 'run-after' ? 'mới-250' : 'cũ-100']],
          next_page_token: '',
        }),
      ),
    );
    routeId = 'ws-board';
    renderWithToast(<SessionsPage />);
    expect(await screen.findByText('cũ-100')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Chạy lại 1 ô' }));
    expect(await screen.findByText('mới-250', undefined, { timeout: 8000 })).toBeInTheDocument();
  }, 15000);

  it('keeps the page usable when the session fails to load', async () => {
    routeId = 'ws-missing';
    renderWithToast(<SessionsPage />);
    expect(await screen.findByText(/Không tải được phiên làm việc/)).toBeInTheDocument();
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
});
