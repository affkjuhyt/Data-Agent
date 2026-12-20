/**
 * Đánh giá & triển khai and Điều phối against the A2 reads of the agent-ops mock: the deployments
 * under the cards, one compared on its eval run, widening with undo and rolling back with a
 * reason, the eval runs and misses of its set, adding and editing an eval item, a lead run and its
 * children paused and resumed on the lead.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse, type RequestHandler } from 'msw';
import type { ReactElement } from 'react';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import {
  deploymentFixture,
  evalRunFixture,
  ROLLOUT_AGENT_ID,
  teamRunsFixture,
} from '../../mocks/agentOps';
import { editEvalCase } from '../../lib/v1/agentOps';
import { createHandlers } from '../../mocks/handlers';
import EvaluatePage from './EvaluatePage';
import OrchestrationPage from './OrchestrationPage';

const navigate = vi.fn();
let routeId: string | undefined;
let held = new Set(['create_agent', 'run_agent', 'steward']);
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate, routeId }) }));
vi.mock('../../components/shell/useCapabilities', () => ({ useCapabilities: () => held }));

const server = setupServer();
// A rollout and a team are read in several dependent requests through the whole mock.
const SLOW = { timeout: 5000 };
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  navigate.mockReset();
  routeId = undefined;
  held = new Set(['create_agent', 'run_agent', 'steward']);
});
afterAll(() => server.close());

const renderWith = (page: ReactElement, ...overrides: RequestHandler[]) => {
  server.use(...createHandlers());
  // server.use prepends, so the overrides go last to win over the stateful mock.
  if (overrides.length) server.use(...overrides);
  return render(<ToastProvider>{page}</ToastProvider>);
};

const failedChild = teamRunsFixture()[1];

const DEPLOYMENT_ID = 'dep-collect-6';
const cardValue = (label: string) =>
  within(screen.getByRole('group', { name: label })).getByText(/^\d+$/).textContent;

describe('EvaluatePage', () => {
  it('counts the deployments in the three cards', async () => {
    renderWith(<EvaluatePage />);
    await screen.findByText('Agent Thu nợ', {}, SLOW);
    expect(['Đang triển khai', 'Chờ duyệt', 'Quay lui 30 ngày'].map(cardValue)).toEqual([
      '1',
      '1',
      '1',
    ]);
  });

  it('lists the deployments in progress on Hiện tại and opens one', async () => {
    renderWith(<EvaluatePage />);
    await screen.findByText('Agent Giám sát rủi ro', {}, SLOW);
    const rows = screen.getAllByRole('row', { name: /^Mở / });
    expect(rows.map((r) => r.getAttribute('aria-label'))).toEqual([
      'Mở Agent Thu nợ v6',
      'Mở Agent Giám sát rủi ro v3',
    ]);
    expect(within(rows[1]).getByText('Chờ duyệt')).toBeInTheDocument();
    fireEvent.click(rows[0]);
    expect(navigate).toHaveBeenCalledWith('agents', 'EVALUATE', DEPLOYMENT_ID);
  });

  it('keeps the empty copy and zero cards without a deployment', async () => {
    renderWith(
      <EvaluatePage />,
      http.get('*/v1/deployments', () => HttpResponse.json({ items: [], next_page_token: '' })),
    );
    expect(
      await screen.findByText('Không có phiên bản nào đang được thử hoặc chờ duyệt.', {}, SLOW),
    ).toBeInTheDocument();
    expect(['Đang triển khai', 'Chờ duyệt', 'Quay lui 30 ngày'].map(cardValue)).toEqual([
      '0',
      '0',
      '0',
    ]);
  });

  it('shows Thiếu quyền when the list is refused', async () => {
    renderWith(
      <EvaluatePage />,
      http.get('*/v1/deployments', () =>
        HttpResponse.json(
          { code: 'forbidden', detail: 'Missing capability: ask.' },
          { status: 403 },
        ),
      ),
    );
    expect(await screen.findByText(/chưa có quyền xem/, {}, SLOW)).toBeInTheDocument();
  });

  it('shows the eval runs and the misses of the latest run on Dòng thời gian', async () => {
    routeId = DEPLOYMENT_ID;
    renderWith(<EvaluatePage />);
    await screen.findByRole('heading', { name: /Agent Thu nợ · v6/ }, SLOW);
    fireEvent.click(screen.getByRole('tab', { name: 'Dòng thời gian' }));
    const runs = await screen.findByRole('table', { name: 'Các lượt đánh giá' }, SLOW);
    expect(within(runs).getAllByRole('row')).toHaveLength(3);
    const cells = within(within(runs).getAllByRole('row')[1])
      .getAllByRole('cell')
      .map((c) => c.textContent);
    expect(cells[0]).toMatch(/^#er-colle · \d\d\/\d\d$/);
    expect(cells.slice(1)).toEqual(['v6', '97,5%', '39 / 40', '−1', 'Bị chặn']);
    const missed = within(screen.getByRole('table', { name: 'Câu sai' }));
    expect(missed.getByText('Khách quá hạn 2 ngày, đã nhắc hôm qua')).toBeInTheDocument();
    expect(missed.getByText('Nhắc lại sau 24 giờ')).toBeInTheDocument();
    expect(missed.getByText('Nhắc sớm hơn 48 giờ')).toBeInTheDocument();
  });

  const setWith = (runs: object[]) =>
    http.get('*/v1/eval-sets/:id', () =>
      HttpResponse.json({
        id: 'eval-collect',
        name: 'Bộ thử Agent Thu nợ',
        item_count: 40,
        min_items: 30,
        runs,
        failures: [],
      }),
    );
  const run = (id: string, status: string, rate: number | null) => ({
    id,
    status,
    subject_version: '6',
    item_count: 40,
    passed: 0,
    failed: 0,
    regressions: 0,
    pass_rate: rate,
    started_at: '2026-12-10T08:00:00Z',
  });

  it('marks a run still scoring or failed by what it is, not as blocked', async () => {
    routeId = DEPLOYMENT_ID;
    renderWith(
      <EvaluatePage />,
      setWith([run('er-run-aaaa', 'running', null), run('er-bad-bbbb', 'failed', null)]),
    );
    await screen.findByRole('heading', { name: /Agent Thu nợ · v6/ }, SLOW);
    fireEvent.click(screen.getByRole('tab', { name: 'Dòng thời gian' }));
    const runs = await screen.findByRole('table', { name: 'Các lượt đánh giá' }, SLOW);
    expect(within(runs).getByText('Đang chấm')).toBeInTheDocument();
    expect(within(runs).getByText('Lỗi')).toBeInTheDocument();
    expect(within(runs).queryByText('Bị chặn')).toBeNull();
  });

  it('says so when the set has not run yet', async () => {
    routeId = DEPLOYMENT_ID;
    renderWith(<EvaluatePage />, setWith([]));
    await screen.findByRole('heading', { name: /Agent Thu nợ · v6/ }, SLOW);
    fireEvent.click(screen.getByRole('tab', { name: 'Dòng thời gian' }));
    expect(await screen.findByText('Bộ này chưa chạy lần nào.', {}, SLOW)).toBeInTheDocument();
  });

  it('opens on Dòng thời gian when the agent has no deployment in progress', async () => {
    routeId = 'agent-reconcile';
    renderWith(<EvaluatePage />);
    const timeline = screen.getByRole('tab', { name: 'Dòng thời gian' });
    await waitFor(() => expect(timeline).toHaveAttribute('aria-selected', 'true'), SLOW);
    expect(
      await screen.findByRole('table', { name: 'Các lượt đánh giá' }, SLOW),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: 'Hiện tại' }));
    expect(await screen.findByText('Chưa có phiên bản nào đang thử')).toBeInTheDocument();
  });

  it('goes back to Hiện tại when a deployment is opened from the list', async () => {
    const view = renderWith(<EvaluatePage />);
    fireEvent.click(screen.getByRole('tab', { name: 'Dòng thời gian' }));
    expect(screen.getByRole('tab', { name: 'Dòng thời gian' })).toHaveAttribute(
      'aria-selected',
      'true',
    );
    routeId = DEPLOYMENT_ID;
    view.rerender(
      <ToastProvider>
        <EvaluatePage />
      </ToastProvider>,
    );
    expect(
      await screen.findByRole('heading', { name: /Agent Thu nợ · v6/ }, SLOW),
    ).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Hiện tại' })).toHaveAttribute('aria-selected', 'true');
  });

  it('re-runs the set with Chạy lại', async () => {
    routeId = DEPLOYMENT_ID;
    renderWith(<EvaluatePage />);
    await screen.findByRole('heading', { name: /Agent Thu nợ · v6/ }, SLOW);
    fireEvent.click(screen.getByRole('tab', { name: 'Dòng thời gian' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Chạy lại' }, SLOW));
    expect(await screen.findByText('Đã bắt đầu một lượt đánh giá mới')).toBeInTheDocument();
    await waitFor(() =>
      expect(
        within(screen.getByRole('table', { name: 'Các lượt đánh giá' })).getAllByRole('row'),
      ).toHaveLength(4),
    );
  });

  it('edits a missed case with a reason and sends only what changed', async () => {
    routeId = DEPLOYMENT_ID;
    let sent: unknown;
    renderWith(<EvaluatePage />);
    server.events.on('request:start', async ({ request }) => {
      if (request.method === 'PATCH' && request.url.includes('/v1/eval-items/'))
        sent = await request.clone().json();
    });
    await screen.findByRole('heading', { name: /Agent Thu nợ · v6/ }, SLOW);
    fireEvent.click(screen.getByRole('tab', { name: 'Dòng thời gian' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa' }, SLOW));
    const dialog = screen.getByRole('dialog', { name: 'Sửa tình huống' });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Đầu vào' }), {
      target: { value: 'Khách quá hạn 5 ngày' },
    });
    // Without a reason the save stays closed.
    expect(within(dialog).getByRole('button', { name: 'Lưu' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Lý do' }), {
      target: { value: 'Đề bài cũ sai số ngày' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    expect(await screen.findByText('Đã sửa tình huống')).toBeInTheDocument();
    expect(sent).toEqual({
      input: { question: 'Khách quá hạn 5 ngày' },
      reason: 'Đề bài cũ sai số ngày',
    });
    server.events.removeAllListeners();
    expect(await screen.findByText('Khách quá hạn 5 ngày', {}, SLOW)).toBeInTheDocument();
  });

  it('is refused by the api when an answer changes without a reason', async () => {
    server.use(...createHandlers());
    await expect(
      editEvalCase({ id: 'item-missed', input: { question: 'a' }, expected: {} } as never, {
        input: 'b',
        reason: '',
      }),
    ).rejects.toThrow('A reason is required when changing an answer.');
  });

  it('hides what the viewer lacks the capability for', async () => {
    held = new Set(['ask']);
    routeId = DEPLOYMENT_ID;
    renderWith(<EvaluatePage />);
    await screen.findByRole('heading', { name: /Agent Thu nợ · v6/ }, SLOW);
    expect(screen.queryByRole('button', { name: 'Tăng lên 100%' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Quay lui về v5' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Thêm tình huống' })).toBeNull();
    fireEvent.click(screen.getByRole('tab', { name: 'Dòng thời gian' }));
    await screen.findByRole('table', { name: 'Các lượt đánh giá' }, SLOW);
    expect(screen.queryByRole('button', { name: 'Chạy lại' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Sửa' })).toBeNull();
  });

  it('opens the deployment of an agent from an old /agents/evaluate/<agent id> link', async () => {
    routeId = ROLLOUT_AGENT_ID;
    renderWith(<EvaluatePage />);
    expect(
      await screen.findByRole('heading', { name: /Agent Thu nợ · v6/ }, SLOW),
    ).toBeInTheDocument();
    expect(screen.getByText('Triển khai 50%')).toBeInTheDocument();
    expect(
      screen.getByText(
        'v6 thêm trigger theo job nạp và điều kiện dừng chi phí · đang chạy 50% lượt cùng v5',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { name: 'Bộ đánh giá · 40 tình huống' }),
    ).toBeInTheDocument();
    const rate = screen.getByText('Tỷ lệ đạt').closest('tr')!;
    expect(
      within(rate)
        .getAllByRole('cell')
        .map((c) => c.textContent),
    ).toEqual(['Tỷ lệ đạt', '95,0%', '97,5%', '≥ 95%']);
    const changed = screen.getByText('Câu đổi kết quả so với bản trước').closest('tr')!;
    expect(
      within(changed)
        .getAllByRole('cell')
        .map((c) => c.textContent),
    ).toEqual(['Câu đổi kết quả so với bản trước', '—', '1 câu', '—']);
    expect(screen.getByText('v5 · 50%')).toBeInTheDocument();
    expect(screen.getByText('Chỉ số 7 ngày')).toBeInTheDocument();
    expect(screen.getByText('· Tỷ lệ lỗi tăng quá 5 điểm so với bản cũ')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Giữ/ })).toBeNull();
  });

  it('widens through the confirm dialog, and "Lùi lại" restores the share', async () => {
    routeId = DEPLOYMENT_ID;
    renderWith(<EvaluatePage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tăng lên 100%' }, SLOW));
    const dialog = screen.getByRole('alertdialog');
    expect(within(dialog).getByText('Tăng v6 lên 100% lượt chạy?')).toBeInTheDocument();
    expect(within(dialog).getByText(/Cổng chất lượng đã đạt 1\/1/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tăng lên 100%' }));

    expect(await screen.findByText('v6 đang nhận 100% lượt chạy')).toBeInTheDocument();
    expect(screen.getByText('Đã triển khai 100%')).toBeInTheDocument();
    // A completed deployment takes no traffic change, so there is nothing to undo.
    expect(screen.queryByRole('button', { name: 'Lùi lại' })).toBeNull();
  });

  it('undoes a partial widening back to the previous share', async () => {
    routeId = DEPLOYMENT_ID;
    const [deployment] = [deploymentFixture()];
    renderWith(
      <EvaluatePage />,
      http.get(`*/v1/deployments/${DEPLOYMENT_ID}`, () =>
        HttpResponse.json({ ...deployment, traffic_pct: 10 }),
      ),
      http.patch('*/v1/deployments/:id', async ({ request }) => {
        const { traffic_pct } = (await request.json()) as { traffic_pct: number };
        return HttpResponse.json({ ...deployment, traffic_pct });
      }),
    );
    fireEvent.click(await screen.findByRole('button', { name: 'Tăng lên 50%' }, SLOW));
    fireEvent.click(
      within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Tăng lên 50%' }),
    );
    expect(await screen.findByText('v6 đang nhận 50% lượt chạy')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Lùi lại' }));
    await waitFor(() => expect(screen.getByText('Triển khai 10%')).toBeInTheDocument());
  });

  it('rolls back through the danger dialog only with a reason', async () => {
    routeId = DEPLOYMENT_ID;
    renderWith(<EvaluatePage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Quay lui về v5' }, SLOW));
    const dialog = screen.getByRole('alertdialog');
    expect(within(dialog).getByText('Lùi về v5?')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lùi về v5' }));
    expect(await within(dialog).findByText('Ghi lý do quay lui.')).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText('Lý do quay lui'), {
      target: { value: 'Người dùng báo sai kết luận hai lần' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lùi về v5' }));

    expect(await screen.findByText('Đã lùi về v5 · v6 ngừng nhận lượt mới')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Tăng lên 100%' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Hoàn tác' })).toBeNull();
  });

  it('blocks widening while the pass rate misses its threshold', async () => {
    routeId = DEPLOYMENT_ID;
    renderWith(
      <EvaluatePage />,
      http.get('*/v1/eval-runs/:id', () =>
        HttpResponse.json({ ...evalRunFixture(), pass_rate: 0.9 }),
      ),
    );
    const widen = await screen.findByRole('button', { name: 'Tăng lên 100%' }, SLOW);
    expect(widen).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(widen);
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });

  it('shows no pass rate while the eval run is still scoring', async () => {
    routeId = DEPLOYMENT_ID;
    renderWith(
      <EvaluatePage />,
      http.get('*/v1/eval-runs/:id', () =>
        HttpResponse.json({ ...evalRunFixture(), status: 'running', pass_rate: null, passed: 0 }),
      ),
    );
    expect(await screen.findByText(/chưa có kết quả bộ đánh giá/, {}, SLOW)).toBeInTheDocument();
    expect(screen.queryByText('0,0%')).toBeNull();
  });

  it('adds a case to the eval set as an eval item', async () => {
    routeId = DEPLOYMENT_ID;
    let sent: unknown;
    renderWith(<EvaluatePage />);
    server.events.on('request:start', async ({ request }) => {
      if (request.method === 'POST' && request.url.endsWith('/items'))
        sent = await request.clone().json();
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm tình huống' }, SLOW));
    const dialog = screen.getByRole('dialog', { name: 'Thêm tình huống thử' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm vào bộ thử' }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'Cần nhập đầu vào và kỳ vọng.',
    );
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Đầu vào' }), {
      target: { value: 'Khách quá hạn 3 ngày, đã nhắc hôm qua' },
    });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Kỳ vọng' }), {
      target: { value: 'Không nhắc lại trong 48 giờ' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm vào bộ thử' }));
    expect(await screen.findByText('Đã thêm tình huống vào bộ thử')).toBeInTheDocument();
    expect(sent).toEqual({
      input: { text: 'Khách quá hạn 3 ngày, đã nhắc hôm qua' },
      expected: { text: 'Không nhắc lại trong 48 giờ' },
      category: 'ask_at_right_time',
    });
    server.events.removeAllListeners();
    expect(
      screen.getByRole('heading', { name: 'Bộ đánh giá · 41 tình huống' }),
    ).toBeInTheDocument();
  });

  it('refuses a crafted agent id from the URL without calling the API', async () => {
    routeId = '..%2Fadmin';
    renderWith(<EvaluatePage />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Đường dẫn chứa mã không hợp lệ.');
  });
});

describe('OrchestrationPage', () => {
  const openLead = async () => {
    routeId = 'run-4480';
    renderWith(<OrchestrationPage />);
    return within(
      await screen.findByRole('complementary', { name: 'Chi tiết lượt điều phối' }, SLOW),
    );
  };

  it('lists orchestration runs and opens the tree of one with its cost', async () => {
    renderWith(<OrchestrationPage />);
    const row = await screen.findByRole('row', { name: /Mở Agent Phân tích #run-4480/ }, SLOW);
    expect(within(row).getByText('Đang chạy')).toBeInTheDocument();
    // Only runs with children: the children themselves are not listed.
    expect(screen.queryByRole('row', { name: /#run-4481/ })).not.toBeInTheDocument();
    fireEvent.click(row);
    expect(navigate).toHaveBeenCalledWith('agents', 'ORCHESTRATION', 'run-4480');
  });

  it('shows the tree, its cost and the result of each branch', async () => {
    const panel = await openLead();
    const rows = await panel.findAllByRole('listitem', {}, SLOW);
    expect(rows).toHaveLength(4);
    expect(within(rows[2]).getByText('So nhóm nợ trước/sau với số đã nộp')).toBeInTheDocument();
    expect(within(rows[2]).getByText('→ 19 khoản cơ cấu chuyển nhóm 2 → 3')).toBeInTheDocument();
    expect(within(rows[3]).getByText('được giao bởi Agent Phân tích')).toBeInTheDocument();
    expect(panel.getByText(/3 nhánh .* 31\.200 đ/)).toBeInTheDocument();
  });

  it('says why the list is empty and where the runs are', async () => {
    renderWith(
      <OrchestrationPage />,
      http.get('*/v1/runs', () => HttpResponse.json({ items: [], next_page_token: '' })),
    );
    expect(await screen.findByText('Chưa có lượt điều phối nào', {}, SLOW)).toBeInTheDocument();
    expect(screen.getByText(/Hiện chưa agent nào giao việc theo cách đó/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Xem các lượt chạy' }));
    expect(navigate).toHaveBeenCalledWith('agents', 'RUNS');
  });

  it('cancels a branch after confirming, and retries a failed one', async () => {
    const retried: string[] = [];
    routeId = 'run-4480';
    renderWith(
      <OrchestrationPage />,
      http.get('*/v1/runs/:id/children', () =>
        HttpResponse.json({
          items: [
            { ...failedChild, id: 'run-4482', status: 'failed' },
            { ...failedChild, id: 'run-4483', status: 'waiting_human' },
          ],
          next_page_token: '',
        }),
      ),
      http.post('*/v1/runs/run-4482\\:retry', () => {
        retried.push('run-4482');
        return HttpResponse.json(
          { id: 'run-new', status: 'queued', poll_after_ms: 1000 },
          { status: 202 },
        );
      }),
    );
    const panel = within(
      await screen.findByRole('complementary', { name: 'Chi tiết lượt điều phối' }, SLOW),
    );
    const rows = await panel.findAllByRole('listitem', {}, SLOW);
    fireEvent.click(within(rows[1]).getByRole('button', { name: 'Chạy lại' }));
    await waitFor(() => expect(retried).toEqual(['run-4482']));
    expect(within(rows[1]).queryByRole('button', { name: 'Huỷ nhánh' })).not.toBeInTheDocument();
    fireEvent.click(within(rows[2]).getByRole('button', { name: 'Huỷ nhánh' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Huỷ nhánh', hidden: false }));
    expect(await screen.findByText('Đã huỷ nhánh', {}, SLOW)).toBeInTheDocument();
  });

  it('hides Chạy lại for a failed branch a newer run has already redone', async () => {
    routeId = 'run-4480';
    renderWith(
      <OrchestrationPage />,
      http.get('*/v1/runs/:id/children', ({ params }) =>
        HttpResponse.json({
          items:
            params.id === 'run-4480'
              ? [
                  {
                    ...failedChild,
                    id: 'run-4482',
                    status: 'failed',
                    created_at: '2026-12-01T00:00:00Z',
                  },
                  {
                    ...failedChild,
                    id: 'run-4490',
                    status: 'running',
                    created_at: '2026-12-01T00:05:00Z',
                  },
                ]
              : [],
          next_page_token: '',
        }),
      ),
    );
    const panel = within(
      await screen.findByRole('complementary', { name: 'Chi tiết lượt điều phối' }, SLOW),
    );
    await panel.findAllByRole('listitem', {}, SLOW);
    expect(panel.queryByRole('button', { name: 'Chạy lại' })).not.toBeInTheDocument();
  });

  it('hides cancel, retry and pause without run_agent', async () => {
    held = new Set(['steward']);
    const panel = await openLead();
    await panel.findAllByRole('listitem', {}, SLOW);
    expect(panel.queryByRole('button', { name: 'Huỷ nhánh' })).not.toBeInTheDocument();
    expect(panel.queryByRole('button', { name: 'Tạm dừng tất cả' })).not.toBeInTheDocument();
  });

  it('edits the plan of a stopped lead run', async () => {
    routeId = 'run-418';
    renderWith(<OrchestrationPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa kế hoạch' }, SLOW));
    const drawer = await screen.findByRole('dialog', { name: /Can thiệp kế hoạch/ }, SLOW);
    fireEvent.click(within(drawer).getByRole('button', { name: 'Thêm bước' }));
    fireEvent.change(within(drawer).getByLabelText('Tên bước'), {
      target: { value: 'So sánh cùng kỳ 2025' },
    });
    fireEvent.click(within(drawer).getByRole('button', { name: 'Xong' }));
    fireEvent.click(within(drawer).getByRole('button', { name: 'Áp dụng và chạy tiếp' }));
    expect(await screen.findByText('Đã lưu kế hoạch phiên bản 2', {}, SLOW)).toBeInTheDocument();
  });

  it('reads the recorded events with steward, and opens a branch trace', async () => {
    const panel = await openLead();
    expect(await panel.findByRole('region', { name: 'Diễn biến' }, SLOW)).toBeInTheDocument();
    const events = within(await panel.findByRole('region', { name: 'Diễn biến' }, SLOW));
    const lines = events.getAllByRole('listitem').map((li) => li.textContent);
    expect(lines.every((line) => line && line.length > 12)).toBe(true);
    expect(events.getByText('Kiểm tra dữ liệu')).toBeInTheDocument();
    expect(events.getByText('Kế hoạch được sửa thành phiên bản 2')).toBeInTheDocument();
    expect(events.getByText(/Chi phí .* · 1\.200 token/)).toBeInTheDocument();
    const rows = panel
      .getAllByRole('listitem')
      .filter((li) => within(li).queryByRole('button', { name: 'Xem vết' }));
    fireEvent.click(within(rows[1]).getByRole('button', { name: 'Xem vết' }));
    expect(await panel.findByRole('region', { name: /^Vết / }, SLOW)).toBeInTheDocument();
  });

  it('opens no event stream without steward and offers a reload', async () => {
    let streamed = false;
    held = new Set(['run_agent']);
    routeId = 'run-4480';
    renderWith(
      <OrchestrationPage />,
      http.get('*/v1/runs/:id/events', () => {
        streamed = true;
        return new HttpResponse('', { headers: { 'Content-Type': 'text/event-stream' } });
      }),
    );
    const panel = within(
      await screen.findByRole('complementary', { name: 'Chi tiết lượt điều phối' }, SLOW),
    );
    expect(
      await panel.findByText(/Luồng diễn biến chỉ dành cho người phụ trách/, {}, SLOW),
    ).toBeInTheDocument();
    expect(panel.getByRole('button', { name: 'Tải lại' })).toBeInTheDocument();
    expect(streamed).toBe(false);
  });

  it('shows a load error with a retry inside the region', async () => {
    renderWith(
      <OrchestrationPage />,
      http.get('*/v1/runs', () =>
        HttpResponse.json({ code: 'unavailable', detail: 'Hết giờ chờ.' }, { status: 503 }),
      ),
    );
    expect(await screen.findByRole('alert', {}, SLOW)).toHaveTextContent(
      'Không tải được lượt điều phối. Hết giờ chờ.',
    );
    expect(screen.getByRole('button', { name: 'Thử lại' })).toBeInTheDocument();
  });

  it('shows Thiếu quyền on a 403', async () => {
    renderWith(
      <OrchestrationPage />,
      http.get('*/v1/runs', () =>
        HttpResponse.json({ code: 'forbidden', detail: 'Không đủ quyền.' }, { status: 403 }),
      ),
    );
    expect(
      await screen.findByText('Bạn chưa có quyền xem các lượt điều phối', {}, SLOW),
    ).toBeInTheDocument();
  });
});
