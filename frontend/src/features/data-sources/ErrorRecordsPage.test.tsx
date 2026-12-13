/**
 * Bản ghi lỗi against the v1 mock and DlqRecordView as the api sends it: records grouped by
 * cause, totals from the jobs' dlq_pending, a group dropped with a reason, and a bulk reload, one
 * call per job, that says what the api queued, skipped and refused.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import ErrorRecordsPage from './ErrorRecordsPage';

const app = vi.hoisted(() => ({ navigate: vi.fn(), routeId: undefined as string | undefined }));
vi.mock('../../AppStateContext', () => ({ useAppState: () => app }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.use(...createHandlers()));
afterEach(() => {
  server.resetHandlers();
  app.navigate.mockReset();
});
afterAll(() => server.close());

const renderPage = () =>
  render(
    <ToastProvider>
      <ErrorRecordsPage />
    </ToastProvider>,
  );

/** DlqRecordView as the api sends it, for one job's records of one kind. */
const wireRecord = (i: number, extra: object = {}) => ({
  id: `r-${i}`,
  job_id: 'j-1',
  job_run_id: 'run-1',
  error_kind: 'missing_key',
  error: 'Thiếu customer_id',
  payload_ref: `dlq/r-${i}.json`,
  replay_count: 0,
  discard_reason: null,
  expires_at: '2026-12-01T00:00:00Z',
  created_at: '2026-11-01T00:00:00Z',
  status: 'pending',
  ...extra,
});

/** One job holding `pending` records (`queued` of them on their way), of which the DLQ list
 *  serves `records`. */
function oneJob(pending: number, records: object[], onList: () => void = () => {}, queued = 0) {
  server.use(
    http.get('*/v1/jobs', () =>
      HttpResponse.json({
        items: [
          {
            id: 'j-1',
            name: 'Nạp thẻ',
            source_object: 'dbo.CARD',
            status: 'active',
            dlq_pending: pending,
            dlq_queued: queued,
            dlq_retention_days: 30,
          },
        ],
        next_page_token: '',
      }),
    ),
    http.get('*/v1/jobs/:id/dlq', () => {
      onList();
      return HttpResponse.json({ items: records, next_page_token: '' });
    }),
  );
}

describe('ErrorRecordsPage', () => {
  it('counts the records left to decide apart from those already queued for reload', async () => {
    // Queued records stay pending until worker-ingest loads them, and the list leaves them out;
    // the header counted them with the rest and the aside blamed the read cap for the gap.
    oneJob(
      5,
      [0, 1, 2].map((i) => wireRecord(i)),
      () => {},
      2,
    );
    renderPage();
    expect(
      await screen.findByText(/^3 bản ghi từ 1 job · 2 bản ghi đang ở hàng nạp lại ·/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Đang hiện/)).toBeNull();
  });

  it('groups records by cause and counts them per job', async () => {
    renderPage();
    expect(
      await screen.findByText(
        '1.404 bản ghi từ 2 job · giữ 30 ngày · bản ghi đã che dữ liệu cá nhân',
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: 'channel_code dài hơn 2 ký tự' })).toBeEnabled();
    expect(screen.getByText('1.399')).toBeInTheDocument();
    expect(screen.queryByText(/Đang hiện/)).toBeNull();
  });

  it('drops a group only with a reason', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Thiếu customer_id' }));
    fireEvent.click(screen.getByRole('button', { name: 'Bỏ đã chọn' }));
    const dialog = await screen.findByRole('alertdialog');
    expect(within(dialog).getByText('Bỏ 3 bản ghi?')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Bỏ bản ghi' }));
    expect(
      await within(dialog).findByText('Ghi lý do để lưu vào nhật ký kiểm toán.'),
    ).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText('Lý do'), {
      target: { value: 'Giao dịch thử' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Bỏ bản ghi' }));
    expect(await screen.findByText('Đã bỏ 3 bản ghi.')).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole('checkbox', { name: 'Thiếu customer_id' })).toBeNull(),
    );
  });

  it('shows neither a suggestion column nor a sample the api does not send', async () => {
    // DlqRecordView as the api sends it: a reference to the payload, no payload, no suggestion.
    server.use(
      http.get('*/v1/jobs/:id/dlq', ({ params }) =>
        HttpResponse.json({
          items: [
            {
              id: 'r-1',
              job_id: params.id,
              job_run_id: 'run-1',
              error_kind: 'missing_key',
              error: 'Thiếu customer_id',
              payload_ref: 'dlq/r-1.json',
              replay_count: 0,
              discard_reason: null,
              expires_at: '2026-12-01T00:00:00Z',
              created_at: '2026-11-01T00:00:00Z',
              status: 'pending',
            },
          ],
          next_page_token: '',
        }),
      ),
    );
    renderPage();
    expect(await screen.findAllByRole('checkbox', { name: 'Thiếu customer_id' })).not.toHaveLength(
      0,
    );
    expect(screen.queryByText('Cách xử lý gợi ý')).toBeNull();
    expect(screen.queryByRole('heading', { name: /Mẫu bản ghi/ })).toBeNull();
    expect(screen.queryByText('dlq/r-1.json')).toBeNull();
  });
  it('counts the pending records of the jobs, not the records one read brought back', async () => {
    oneJob(
      12_000,
      Array.from({ length: 500 }, (_, i) => wireRecord(i)),
    );
    renderPage();
    expect(
      await screen.findByText(
        '12.000 bản ghi từ 1 job · giữ 30 ngày · bản ghi đã che dữ liệu cá nhân',
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/Đang hiện 500 trong 12\.000 bản ghi chờ/)).toBeInTheDocument();
  });

  it('says what a reload queued, found on its way and was refused, and reads the list again', async () => {
    let lists = 0;
    oneJob(
      4,
      [0, 1, 2, 3].map((i) => wireRecord(i)),
      () => (lists += 1),
    );
    const posted: unknown[] = [];
    server.use(
      http.post('*/v1/jobs/:id/dlq\\:replay', async ({ request }) => {
        posted.push(await request.json());
        return HttpResponse.json(
          {
            id: 'j-1',
            status: 'pending',
            poll_after_ms: 2000,
            queued: 2,
            skipped: 1,
            refused: [
              {
                code: 'invalid_state',
                detail: 'Only a pending record is replayed.',
                record_ids: ['r-3'],
              },
            ],
          },
          { status: 202 },
        );
      }),
    );
    renderPage();
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Thiếu customer_id' }));
    const before = lists;
    fireEvent.click(screen.getByRole('button', { name: 'Nạp lại đã chọn' }));
    expect(
      await screen.findByText(
        'Đã đưa 2 bản ghi vào hàng nạp lại; 1 bản ghi đã ở hàng nạp lại hoặc đã nạp; 1 bản ghi không nạp lại được: đã khoá sau ba lần nạp lỗi, hoặc đã bị bỏ.',
      ),
    ).toBeInTheDocument();
    // One call for the job, with every record of the group.
    expect(posted).toEqual([{ record_ids: ['r-0', 'r-1', 'r-2', 'r-3'] }]);
    await waitFor(() => expect(lists).toBeGreaterThan(before));
  });

  it('draws only what DlqRecordView carries and leaves the reload to the api', async () => {
    // Fields an older mock sent and the api never does: no drift link, sample or fix is drawn
    // from them, and no client-side guard stops the reload before the api answers.
    let posted = 0;
    oneJob(1, [
      wireRecord(0, {
        blocked_by_drift_id: 'drift-1',
        sample: '{ "txn_id": "T1" }',
        suggestion: 'Chấp nhận thay đổi cấu trúc rồi nạp lại',
        impact_text: 'Agent thiếu dữ liệu',
      }),
    ]);
    server.use(
      http.post('*/v1/jobs/:id/dlq\\:replay', () => {
        posted += 1;
        return HttpResponse.json(
          { id: 'j-1', status: 'pending', poll_after_ms: 2000, queued: 1, skipped: 0, refused: [] },
          { status: 202 },
        );
      }),
    );
    renderPage();
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Thiếu customer_id' }));
    expect(screen.queryByRole('button', { name: 'Mở thay đổi cấu trúc' })).toBeNull();
    expect(screen.queryByText(/thay đổi cấu trúc được chấp nhận/)).toBeNull();
    expect(screen.queryByRole('heading', { name: /Mẫu bản ghi/ })).toBeNull();
    expect(screen.queryByText('Cách xử lý gợi ý')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Nạp lại đã chọn' }));
    expect(await screen.findByText('Đã đưa 1 bản ghi vào hàng nạp lại.')).toBeInTheDocument();
    expect(posted).toBe(1);
  });
});
