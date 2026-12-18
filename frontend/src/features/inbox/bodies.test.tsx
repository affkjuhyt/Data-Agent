/**
 * The proposal and conflict bodies of the request drawer against the v1 mock: deciding a
 * proposal and choosing between two sources, both leaving the request resolved.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { listInbox } from '../../lib/v1/api';
import { inboxFixture } from '../../mocks/fixtures';
import type { ProposalWire } from '../../lib/v1/types';
import { createHandlers } from '../../mocks/handlers';
import { ConflictBody } from './ConflictBody';
import { ProposalBody } from './ProposalBody';

const onDone = vi.fn();
const proposalBody = (proposalId: string) => (
  <ProposalBody proposalId={proposalId} onDone={onDone} />
);
const conflict = inboxFixture().find((r) => r.id === 'hitl-core-vs-dwh')!;

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.resetHandlers(...createHandlers()));
afterEach(() => onDone.mockReset());
afterAll(() => server.close());

const wrap = (ui: React.ReactNode) => render(<ToastProvider>{ui}</ToastProvider>);

describe('ProposalBody', () => {
  it('shows the change, its effect and the checks, and accepting resolves the request', async () => {
    wrap(proposalBody('pr-0318'));
    expect(await screen.findByRole('heading', { name: /NPL_RATIO v5/ })).toBeInTheDocument();
    expect(
      screen.getByText(
        'Chứng nhận chỉ số Tỷ lệ nợ xấu (NPL_RATIO), phiên bản 5, thay phiên bản 4.',
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: 'Công thức' })).toBeInTheDocument();
    expect(screen.getByText('+0,12 điểm · 214 khoản')).toBeInTheDocument();
    expect(screen.getByText('Bộ câu hỏi chuẩn 96,8% (v4: 96,5%)')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Chấp nhận' }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    const open = await listInbox({ status: 'open' });
    expect(open.items.map((r) => r.id)).not.toContain('hitl-npl-v5');
  });

  it('asks for a reason before rejecting', async () => {
    wrap(proposalBody('pr-0318'));
    fireEvent.click(await screen.findByRole('button', { name: 'Từ chối' }));
    const dialog = screen.getByRole('alertdialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Từ chối' }));
    expect(
      await screen.findByText('Ghi lý do từ chối để agent biết cần sửa gì.'),
    ).toBeInTheDocument();
    expect(onDone).not.toHaveBeenCalled();

    fireEvent.change(screen.getByRole('textbox', { name: 'Lý do từ chối (bắt buộc)' }), {
      target: { value: 'QĐ chưa áp cho kỳ đã nộp' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Từ chối' }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
  });
});

/** A proposal as the api sends it: no PROPOSAL display fields, jsonb the producer chose. */
const fromApi = (eval_run: ProposalWire['eval_run']): ProposalWire => ({
  id: '0192f0aa-0000-7000-8000-000000000001',
  diff_stale: false,
  stale_reason: null,
  data_space_id: '0192f0aa-0000-7000-8000-0000000000d5',
  kind: 'metric_change',
  target_service: 'semantic',
  target_ref: null,
  title: 'Đổi định nghĩa CASA_RATIO',
  diff: { sql: 'balance_type IN (1, 2)' },
  summary: {
    headline: 'Đổi định nghĩa CASA_RATIO',
    fields: [{ label: 'sql', before: null, after: 'balance_type IN (1, 2)' }],
    checks_note: null,
    preview_note: null,
  },
  reason: null,
  evidence: [],
  impact: {},
  impact_level: 'medium',
  proposed_by: '0192f0aa-0000-7000-8000-0000000000a1',
  assignee_id: null,
  eval_run_id: eval_run?.id ?? null,
  eval_run,
  changed_results: [],
  reviews: [],
  requires_compliance: false,
  status: 'pending_review',
  expires_at: new Date(Date.now() + 86_400_000).toISOString(),
  applied_at: null,
  created_at: new Date().toISOString(),
  updated_at: new Date().toISOString(),
});

describe('ProposalPage on the api', () => {
  it('shows the change the api describes and asks for the regressions to be reviewed (BR-28)', async () => {
    let body: unknown;
    const proposal = fromApi({
      id: '0192f0aa-0000-7000-8000-0000000000e1',
      status: 'done',
      item_count: 10,
      passed: 8,
      failed: 2,
      pass_rate: '0.8',
      regressions: 2,
      baseline_run_id: null,
      finished_at: new Date().toISOString(),
    });
    server.use(
      http.get('*/v1/proposals/:id', () => HttpResponse.json(proposal)),
      http.post('*/v1/proposals/:action', async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ ...proposal, status: 'accepted' });
      }),
    );
    wrap(proposalBody(proposal.id));
    expect(await screen.findByRole('heading', { name: /CASA_RATIO/ })).toBeInTheDocument();
    expect(screen.getByText(/balance_type IN \(1, 2\)/)).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Ảnh hưởng' })).not.toBeInTheDocument();
    expect(screen.getByText('8/10 câu đánh giá đạt')).toBeInTheDocument();
    expect(screen.getByText('2 câu đổi kết quả so với bản trước')).toBeInTheDocument();

    const accept = screen.getByRole('button', { name: 'Chấp nhận' });
    expect(accept).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(screen.getByLabelText(/Tôi đã xem từng câu đổi kết quả/));
    fireEvent.click(accept);
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(body).toEqual({ decision: 'accept', reviewed_regressions: true });
  });

  it('says a synonym in words and keeps the JSON behind "Chi tiết kỹ thuật"', async () => {
    const synonym: ProposalWire = {
      ...fromApi(null),
      kind: 'synonym',
      title: 'Từ đồng nghĩa “occupation”',
      diff: { phrase: 'occupation', target_kind: 'dimension', target_id: 'dim-9f3a' },
      summary: {
        headline: 'Thêm từ đồng nghĩa “occupation” cho chiều Nghề nghiệp.',
        fields: [
          { label: 'Cụm từ', before: null, after: 'occupation' },
          { label: 'Trỏ tới', before: null, after: 'chiều Nghề nghiệp' },
        ],
        checks_note: 'Bộ đánh giá 60 câu: 10 câu đạt trước và sau thay đổi, không câu nào tệ đi.',
        preview_note: null,
      },
    };
    server.use(http.get('*/v1/proposals/:id', () => HttpResponse.json(synonym)));
    wrap(proposalBody(synonym.id));
    expect(
      await screen.findByText('Thêm từ đồng nghĩa “occupation” cho chiều Nghề nghiệp.'),
    ).toBeInTheDocument();
    const table = screen.getByRole('table', { name: 'Thay đổi' });
    expect(
      within(table)
        .getAllByRole('columnheader')
        .map((h) => h.textContent),
    ).toEqual(['Mục', 'Hiện tại', 'Đề xuất']);
    const pointsTo = within(table).getByRole('row', { name: /Trỏ tới/ });
    expect(
      within(pointsTo)
        .getAllByRole('cell')
        .map((c) => c.textContent),
    ).toEqual(['Trỏ tới', '—', 'chiều Nghề nghiệp']);
    expect(
      screen.getByText(
        'Bộ đánh giá 60 câu: 10 câu đạt trước và sau thay đổi, không câu nào tệ đi.',
      ),
    ).toBeInTheDocument();
    // The raw diff (and its ids) only once the reviewer asks for it.
    expect(screen.queryByText(/dim-9f3a/)).not.toBeInTheDocument();
    const details = screen.getByRole('button', { name: 'Chi tiết kỹ thuật' });
    expect(details).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(details);
    expect(details).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText(/dim-9f3a/)).toBeInTheDocument();
  });

  it('reads a metric change field by field and says why there is no preview', async () => {
    const change: ProposalWire = {
      ...fromApi(null),
      kind: 'metric_change',
      title: 'Duyệt định nghĩa TON_KHO phiên bản 2',
      diff: { action: 'certify', metric_code: 'TON_KHO', preview: [] },
      summary: {
        headline: 'Chứng nhận chỉ số Tồn kho (TON_KHO), phiên bản 2, thay phiên bản 1.',
        fields: [
          { label: 'Cách tính theo kỳ', before: 'Cộng dồn trong kỳ', after: 'Giá trị cuối kỳ' },
          { label: 'Đơn vị', before: null, after: 'cái' },
        ],
        checks_note: null,
        preview_note: 'Chưa có số liệu trong 6 kỳ gần nhất để xem trước.',
      },
    };
    server.use(http.get('*/v1/proposals/:id', () => HttpResponse.json(change)));
    wrap(proposalBody(change.id));
    expect(
      await screen.findByText(
        'Chứng nhận chỉ số Tồn kho (TON_KHO), phiên bản 2, thay phiên bản 1.',
      ),
    ).toBeInTheDocument();
    const row = screen.getByRole('row', { name: /Cách tính theo kỳ/ });
    expect(
      within(row)
        .getAllByRole('cell')
        .map((c) => c.textContent),
    ).toEqual(['Cách tính theo kỳ', 'Cộng dồn trong kỳ', 'Giá trị cuối kỳ']);
    const unit = screen.getByRole('row', { name: /Đơn vị/ });
    expect(within(unit).getAllByRole('cell')[1]).toHaveTextContent('—');
    expect(
      screen.getByText('Chưa có số liệu trong 6 kỳ gần nhất để xem trước.'),
    ).toBeInTheDocument();
    expect(screen.queryByText(/"metric_code"/)).not.toBeInTheDocument();
  });

  it('AC-07-03-05: locks accepting while another proposal changed the same object', async () => {
    const stale = {
      ...fromApi(null),
      diff_stale: true,
      stale_reason: 'Đối tượng đã được đổi bởi đề xuất “Sửa từ đồng nghĩa”: tính lại diff.',
    };
    server.use(http.get('*/v1/proposals/:id', () => HttpResponse.json(stale)));
    wrap(proposalBody(stale.id));
    expect(await screen.findByText(/đã được đổi bởi đề xuất/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Chấp nhận' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
    expect(screen.getByRole('button', { name: 'Từ chối' })).not.toHaveAttribute('aria-disabled');
  });

  it('says when the proposal has not been evaluated', async () => {
    server.use(http.get('*/v1/proposals/:id', () => HttpResponse.json(fromApi(null))));
    wrap(proposalBody('p-none'));
    expect(await screen.findByText('Đề xuất này chưa chạy bộ đánh giá.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Chấp nhận' })).not.toHaveAttribute('aria-disabled');
  });
});

describe('ProposalBody once decided', () => {
  it('shows the outcome and when it was decided, without the decisions', async () => {
    const decided: ProposalWire = {
      ...fromApi(null),
      status: 'accepted',
      reviews: [
        {
          id: 'rv-1',
          step: 1,
          decision: 'accept',
          note: null,
          reviewed_regressions: false,
          reviewer_id: 'u-unknown',
          decided_at: '2026-12-18T03:00:00Z',
        },
      ],
    };
    server.use(http.get('*/v1/proposals/:id', () => HttpResponse.json(decided)));
    wrap(proposalBody(decided.id));
    expect(await screen.findByText(/Kết quả: Đã chấp nhận · 18\/12\/2026/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Chấp nhận' })).not.toBeInTheDocument();
  });
});

describe('ConflictBody', () => {
  it('shows both numbers and sends the chosen source with the rule', async () => {
    wrap(<ConflictBody request={conflict} onDone={onDone} />);
    expect(await screen.findByText('2.296,4 tỷ')).toBeInTheDocument();
    expect(screen.getByText('2.298,2 tỷ')).toBeInTheDocument();
    expect(screen.getByText('Chênh 1,8 tỷ (0,08%)')).toBeInTheDocument();
    expect(screen.getByLabelText(/Dùng Core banking/)).toBeChecked();
    expect(screen.getByLabelText(/Ghi nhớ thành quy tắc/)).toBeChecked();

    fireEvent.click(screen.getByLabelText('Dùng DWH bán lẻ (theo số đã tổng hợp cho báo cáo)'));
    fireEvent.click(screen.getByRole('button', { name: 'Chọn phương án' }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    const open = await listInbox({ status: 'open' });
    expect(open.items.map((r) => r.id)).not.toContain('hitl-core-vs-dwh');
  });

  it('draws a conflict whose context has none of the drawn blocks, and still decides it', async () => {
    wrap(<ConflictBody request={{ ...conflict, context: {}, agent: null }} onDone={onDone} />);
    expect(await screen.findByRole('heading', { name: conflict.title })).toBeInTheDocument();
    expect(screen.queryByText('Agent đã kiểm tra')).not.toBeInTheDocument();
    expect(screen.getByLabelText(/Dùng Core banking/)).toBeChecked();
    fireEvent.click(screen.getByRole('button', { name: 'Chọn phương án' }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
  });
});
