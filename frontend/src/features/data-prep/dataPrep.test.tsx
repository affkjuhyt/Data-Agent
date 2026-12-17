/**
 * P06 Chuẩn bị dữ liệu against the v1 API contract: the SQL editor and saving a dataset, the pipeline
 * list and its schedule, cleaning by conversation, saving the output, approving a write-back,
 * and a lineage graph laid out from the API.
 */
import { EditorView } from '@codemirror/view';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import fc from 'fast-check';
import { delay, http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import LineagePage from './LineagePage';
import { NODE_W, layoutLineage } from './lineageLayout';
import PipelinePage from './PipelinePage';
import PipelineSavePage from './PipelineSavePage';
import PipelinesPage from './PipelinesPage';
import SqlPage from './SqlPage';
import WritebackPage from './WritebackPage';
import { getLineage } from '../../lib/v1/dataPrep';

const navigate = vi.fn();
let routeId: string | undefined;
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate, routeId }) }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  routeId = undefined;
  sessionStorage.removeItem('da.sql.history');
  server.resetHandlers(...createHandlers());
});
afterEach(() => navigate.mockReset());
afterAll(() => server.close());

const wrap = (ui: React.ReactNode) => render(<ToastProvider>{ui}</ToastProvider>);

const sqlView = () => {
  const box = screen.getByLabelText('Câu truy vấn SQL');
  const view = EditorView.findFromDOM(box);
  if (!view) throw new Error('SQL editor is not mounted');
  return view;
};

const sqlText = () => sqlView().state.doc.toString();

const replaceSql = (text: string) => {
  act(() => {
    const view = sqlView();
    view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: text } });
  });
};

const placeCaret = (offset: number) => {
  act(() => {
    sqlView().dispatch({ selection: { anchor: offset } });
  });
};

describe('SqlPage', () => {
  it('discovers the real table schema, runs the query, and saves it as a dataset', async () => {
    wrap(<SqlPage />);
    const table = await screen.findByRole('treeitem', { name: 'loans_dedup_0930' });
    expect(table).toHaveTextContent('loans_dedup_0930');
    expect(screen.getByRole('treeitem', { name: 'mart' })).toHaveAttribute('aria-expanded', 'true');
    expect(screen.queryByRole('treeitem', { name: 'Bảng dẫn xuất' })).not.toBeInTheDocument();
    await waitFor(() => expect(sqlText()).toContain('FROM mart.loans_dedup_0930'));
    const before = sqlText();
    fireEvent.click(table);
    expect(sqlText()).toBe(before);

    fireEvent.click(screen.getByRole('button', { name: /Chạy/ }));
    expect(await screen.findByText('Truy vấn xong: 20 dòng trong 0,8 giây')).toBeInTheDocument();
    expect(screen.getByText(/Quyền: Rủi ro tín dụng; cột customer_id đã che/)).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: 'ĐB sông Hồng' })).toBeInTheDocument();

    expect(screen.queryByRole('button', { name: 'Dùng NPL_RATIO v4' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Lưu thành dataset' }));
    const dialog = await screen.findByRole('dialog', { name: 'Lưu thành dataset' });
    // The Data Space defaults to the first one the caller has, once the list loads.
    await waitFor(() =>
      expect(within(dialog).getByRole('button', { name: 'Data Space' })).not.toHaveTextContent(
        'Đang tải',
      ),
    );
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    expect(await screen.findByText('Đã tạo bảng loans_npl_by_region')).toBeInTheDocument();
  });

  it('keeps the play button still and draws a bar while the query runs', async () => {
    server.use(
      http.post('*/v1/query-runs', async () => {
        await delay(300);
        return HttpResponse.json(
          {
            id: 'qr-sql-001',
            status: 'succeeded',
            row_count: 20,
            duration_ms: 800,
            permission_scope: 'Rủi ro tín dụng',
            masked_columns: ['customer_id'],
            error: null,
          },
          { status: 202 },
        );
      }),
    );
    wrap(<SqlPage />);
    await screen.findByRole('treeitem', { name: 'loans_dedup_0930' });
    const run = screen.getByRole('button', { name: /Chạy/ });
    fireEvent.click(run);
    expect(run).toHaveAttribute('data-busy', 'true');
    expect(run.querySelector('.animate-spin')).toBeNull();
    expect(document.querySelector('.sql-run-bar')).not.toBeNull();
    expect(await screen.findByText('Truy vấn xong: 20 dòng trong 0,8 giây')).toBeInTheDocument();
    expect(run).not.toHaveAttribute('data-busy');
    expect(document.querySelector('.sql-run-bar')).toBeNull();
  });

  it('refuses a statement that writes', async () => {
    wrap(<SqlPage />);
    replaceSql('DELETE FROM ld_loans');
    act(() => {
      sqlView().contentDOM.dispatchEvent(
        new KeyboardEvent('keydown', {
          key: 'Enter',
          metaKey: true,
          bubbles: true,
          cancelable: true,
        }),
      );
    });
    expect(await screen.findByText('Trình SQL chỉ chạy câu đọc dữ liệu.')).toBeInTheDocument();
  });

  it('charts a category against a number and shows the SQL the policy ran', async () => {
    wrap(<SqlPage />);
    await waitFor(() => expect(sqlText()).toContain('FROM mart.loans_dedup_0930'));
    fireEvent.click(screen.getByRole('button', { name: /Chạy/ }));
    expect(await screen.findByText('Truy vấn xong: 20 dòng trong 0,8 giây')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'Biểu đồ' }));
    expect(await screen.findByText('npl theo region')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('radio', { name: 'SQL đã chạy' }));
    expect(screen.getByText(/:policy_branch/)).toBeInTheDocument();
  });

  it('browses the schema tree without writing names into the statement', async () => {
    wrap(<SqlPage />);
    await waitFor(() => expect(sqlText()).toContain('FROM mart.loans_dedup_0930'));
    const before = sqlText();
    const table = screen.getByRole('treeitem', { name: 'loans_dedup_0930' });
    fireEvent.click(table);
    fireEvent.doubleClick(table);
    expect(sqlText()).toBe(before);

    const column = await screen.findByRole('treeitem', { name: 'balance' });
    fireEvent.click(column);
    fireEvent.doubleClick(column);
    expect(sqlText()).toBe(before);
  });

  it('filters the catalog, searches every result cell, and keeps the history in view', async () => {
    wrap(<SqlPage />);
    await screen.findByRole('treeitem', { name: 'loans_dedup_0930' });
    const catalogSearch = screen.getByLabelText('Tìm schema, bảng, cột');
    fireEvent.change(catalogSearch, { target: { value: 'khong-co-bang' } });
    expect(screen.getByText(/Không có gì khớp/)).toBeInTheDocument();
    expect(screen.queryByRole('treeitem', { name: 'loans_dedup_0930' })).not.toBeInTheDocument();

    fireEvent.change(catalogSearch, { target: { value: 'balance' } });
    expect(await screen.findByRole('treeitem', { name: 'balance' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Chạy/ }));
    expect(await screen.findByText('Truy vấn xong: 20 dòng trong 0,8 giây')).toBeInTheDocument();
    expect(screen.queryByRole('combobox', { name: 'Lọc theo region' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'Lịch sử (1)' }));
    expect(screen.getByRole('region', { name: 'Câu đã chạy' })).toBeVisible();
    fireEvent.click(screen.getByRole('radio', { name: 'Bảng' }));
    fireEvent.change(screen.getByLabelText('Tìm trong kết quả'), { target: { value: 'song' } });
    expect(screen.getByText('ĐB sông Hồng')).toBeInTheDocument();
    expect(screen.queryByText('Tây Nguyên')).not.toBeInTheDocument();
  });

  it('runs only the statement under the cursor', async () => {
    wrap(<SqlPage />);
    await waitFor(() => expect(sqlText()).toContain('FROM mart.loans_dedup_0930'));
    replaceSql('SELECT 1;\nDELETE FROM secret;');
    placeCaret(sqlText().indexOf('DELETE'));
    fireEvent.click(screen.getByRole('button', { name: /Chạy/ }));
    expect(await screen.findByText('Trình SQL chỉ chạy câu đọc dữ liệu.')).toBeInTheDocument();

    placeCaret(0);
    fireEvent.click(screen.getByRole('button', { name: /Chạy/ }));
    expect(await screen.findByText('Truy vấn xong: 20 dòng trong 0,8 giây')).toBeInTheDocument();
  });

  it('opens a certified metric when the statement names its code', async () => {
    wrap(<SqlPage />);
    await screen.findByLabelText('Câu truy vấn SQL');
    replaceSql('SELECT NPL_RATIO FROM mart.loans_dedup_0930');
    fireEvent.click(await screen.findByRole('button', { name: 'Mở NPL_RATIO' }));
    expect(navigate).toHaveBeenCalledWith('data', 'METRIC', 'exp-npl-ratio');
    expect(screen.queryByRole('button', { name: 'Dùng NPL_RATIO v4' })).not.toBeInTheDocument();
  });
});

/** PipelineView as the api sends it, without the mock's display row. */
const pipelineView = (extra: object) => ({
  steps: [],
  input_dataset_ids: [],
  target_dataset_id: null,
  status: 'active',
  scope: 'data_space',
  cron: null,
  depends_on_pipeline_ids: [],
  trigger_on_job_id: null,
  no_overlap: true,
  on_failure: 'notify',
  owner_id: 'me',
  work_calendar_id: null,
  data_space_id: 'ds-1',
  created_at: '2026-10-01T09:00:00+07:00',
  updated_at: '2026-10-01T09:00:00+07:00',
  ...extra,
});

describe('PipelinesPage', () => {
  it('opens the lineage of the table a pipeline writes, or the picker when it has none', async () => {
    server.use(
      http.get('*/v1/pipelines', () =>
        HttpResponse.json({
          items: [
            pipelineView({
              id: 'pl-a',
              name: 'Ghi bảng',
              input_dataset_ids: ['d-in'],
              target_dataset_id: 'd-out',
            }),
            pipelineView({ id: 'pl-b', name: 'Bản nháp', status: 'draft' }),
          ],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/pipelines/:id', () => HttpResponse.json({ last_run: null })),
    );
    wrap(<PipelinesPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Thao tác với Ghi bảng' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Dòng dữ liệu/ }));
    expect(navigate).toHaveBeenLastCalledWith('data', 'LINEAGE', 'd-out');
    fireEvent.click(screen.getByRole('button', { name: 'Thao tác với Bản nháp' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Dòng dữ liệu/ }));
    expect(navigate).toHaveBeenLastCalledWith('data', 'LINEAGE', undefined);
  });

  it('asks for every field PipelineCreate needs before creating one', async () => {
    wrap(<PipelinesPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Pipeline mới' }));
    const dialog = await screen.findByRole('dialog', { name: 'Pipeline mới' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tạo và mô tả bước' }));
    expect(await within(dialog).findByText('Đặt tên pipeline.')).toBeInTheDocument();
    expect(within(dialog).getByText('Chọn ít nhất một bảng đầu vào.')).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: /Ai thấy/ })).toHaveTextContent(
      'Chỉ mình tôi',
    );
  });

  it('lists pipelines, refuses to run one waiting for its input, and saves a schedule', async () => {
    wrap(<PipelinesPage />);
    expect(
      await screen.findByText(/^5 pipeline, \d+ tạm dừng\. Pipeline chạy theo phụ thuộc/),
    ).toBeInTheDocument();
    expect(screen.getByText('raw.customers + crm → prep.customers')).toBeInTheDocument();
    expect(screen.getByText('06:12, 4 phút')).toBeInTheDocument();
    expect(screen.getByText('01/10')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Thao tác với Giao dịch thẻ theo ngày' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Chạy ngay/ }));
    expect(
      await screen.findByText(/Không chạy được: Job nạp đầu vào chưa xong/),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Thao tác với Mart rủi ro tín dụng' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Lịch chạy/ }));
    const dialog = await screen.findByRole('dialog', { name: 'Lịch chạy · mart.credit_risk' });
    expect(
      await within(dialog).findByText(/Chạy ngay khi job nạp Core banking xong/),
    ).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('radio', { name: 'Hằng ngày lúc 06:30' }));
    expect(await within(dialog).findByText(/Chạy lúc 06:30/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu lịch' }));
    expect(await screen.findByText('Đã lên lịch: Chạy lúc 06:30.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('row', { name: 'Mở Gộp khách hàng trùng' }));
    expect(navigate).toHaveBeenCalledWith('data', 'PIPELINE', 'pl-customers');
  });
});

describe('PipelinePage', () => {
  it('shows the steps with rows in and out, previews a step, and adds one by conversation', async () => {
    routeId = 'pl-loans-retail';
    wrap(<PipelinePage />);
    expect(
      await screen.findByText('Đầu vào raw.ld_loans · 1.284.562 dòng · xem trước trên 1.000 dòng'),
    ).toBeInTheDocument();
    const row2 = screen.getByRole('row', { name: /Bỏ dòng trùng loan_id/ });
    expect(within(row2).getByText('−8')).toBeInTheDocument();
    expect(screen.getAllByText('mới')).toHaveLength(3);
    expect(screen.getByText('Xem trước bước 4 trên nguồn')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('row', { name: /Chuẩn hoá branch_code/ }));
    expect(await screen.findByText('Xem trước bước 5 trên nguồn')).toBeInTheDocument();
    expect(await screen.findByText('012045')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Xem SQL' }));
    expect(screen.getByText(/LPAD\(REPLACE\(branch_code/)).toBeInTheDocument();

    const composer = screen.getByPlaceholderText('Mô tả bước tiếp theo…');
    fireEvent.change(composer, { target: { value: 'Đổi tên cột outstanding_amt thành du_no' } });
    fireEvent.keyDown(composer, { key: 'Enter' });
    expect(await screen.findByText(/Đã thêm bước 7/)).toBeInTheDocument();
    expect(
      screen.getByRole('cell', { name: 'Đổi tên cột outstanding_amt thành du_no' }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Lưu thành bảng' }));
    expect(navigate).toHaveBeenCalledWith('data', 'PIPELINE_SAVE', 'pl-loans-retail');
  });
});

describe('PipelineSavePage', () => {
  it('saves the output table with its schedule and goes back to the list', async () => {
    routeId = 'pl-loans-retail';
    wrap(<PipelineSavePage />);
    expect(await screen.findByDisplayValue('prep.loans_retail')).toBeInTheDocument();
    expect(screen.getByText('6 · tính mới')).toBeInTheDocument();
    expect(screen.getByText(/Pipeline “Mart rủi ro tín dụng” sẽ đọc bảng này/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('radio', { name: 'Theo giờ' }));
    fireEvent.click(screen.getByRole('button', { name: 'Lưu và lên lịch' }));
    expect(await screen.findByText('Đã tạo bảng loans_retail')).toBeInTheDocument();
    expect(screen.getByText('Đã lên lịch · chạy theo lịch 0 */2 * * *')).toBeInTheDocument();
    expect(navigate).toHaveBeenCalledWith('data', 'PIPELINES');
  });
});

describe('WritebackPage', () => {
  it('opens the write-back waiting for approval and approves step 1 of 2', async () => {
    wrap(<WritebackPage />);
    expect(await screen.findByText('Ghi ngược hạng tín dụng vào CRM')).toBeInTheDocument();
    expect(screen.getByText('1.240 dòng · hiển thị 5')).toBeInTheDocument();
    expect(
      screen.getByText(/31 khách hàng đang có yêu cầu điều chỉnh thủ công/),
    ).toBeInTheDocument();
    expect(screen.getByText('Sau bước 1')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Duyệt bước 1/2' }));
    expect(await screen.findByText('Đã duyệt bước 1/2 · chờ Ngô Thanh Bình')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Duyệt bước/ })).not.toBeInTheDocument();
  });

  it('needs a reason to reject', async () => {
    routeId = 'wb-0042';
    wrap(<WritebackPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Từ chối' }));
    const dialog = screen.getByRole('dialog', { name: 'Từ chối lệnh ghi ngược' });
    expect(within(dialog).getByRole('button', { name: 'Từ chối' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
    fireEvent.change(within(dialog).getByLabelText('Lý do từ chối'), {
      target: { value: 'Chờ chốt kỳ tháng 9 rồi mới ghi' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Từ chối' }));
    expect(await screen.findByText('Đã từ chối WB-0042')).toBeInTheDocument();
    // The header status and the first approver both read "Đã từ chối".
    expect(screen.getAllByText('Đã từ chối')).toHaveLength(2);
    expect(screen.queryByRole('button', { name: /Duyệt bước/ })).not.toBeInTheDocument();
  });
});

describe('LineagePage', () => {
  it('finds a node by name and opens it or its own lineage from the panel', async () => {
    routeId = 'metric-npl';
    wrap(<LineagePage />);
    await screen.findByRole('heading', { name: 'NPL_RATIO v4 đi từ đâu' });
    fireEvent.change(screen.getByRole('textbox', { name: 'Tìm trong sơ đồ' }), {
      target: { value: 'loans_retail' },
    });
    const panel = screen.getByRole('complementary', { name: 'Chi tiết' });
    expect(within(panel).getByRole('heading', { name: 'prep.loans_retail' })).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole('button', { name: 'Mở' }));
    expect(navigate).toHaveBeenLastCalledWith('data', 'TABLE', 'prep-loans');
    fireEvent.click(within(panel).getByRole('button', { name: 'Dòng dữ liệu từ đây' }));
    expect(navigate).toHaveBeenLastCalledWith('data', 'LINEAGE', 'prep-loans');
  });

  it('draws the graph from the API and explains the selected node', async () => {
    routeId = 'metric-npl';
    wrap(<LineagePage />);
    expect(
      await screen.findByRole('heading', { name: 'NPL_RATIO v4 đi từ đâu' }),
    ).toBeInTheDocument();
    const graph = screen.getByRole('group', { name: 'Sơ đồ dòng dữ liệu' });
    const nodeButtons = within(graph)
      .getAllByRole('button')
      .filter((button) => !(button.getAttribute('aria-label') ?? '').startsWith('Từ '));
    expect(nodeButtons).toHaveLength(9);

    fireEvent.click(within(graph).getByRole('button', { name: /^prep\.loans_retail/ }));
    // What made the node, read from the edge into it.
    expect(screen.getByText('pipeline')).toBeInTheDocument();

    fireEvent.click(
      within(graph).getByRole('button', { name: 'Từ raw.ld_loans đến prep.loans_retail' }),
    );
    expect(
      screen.getByRole('heading', { name: 'raw.ld_loans → prep.loans_retail' }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Phóng to' }));
    expect(screen.getByText('125%')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Đổi đối tượng' }));
    const dialog = await screen.findByRole('dialog', { name: 'Đổi đối tượng' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xem dòng dữ liệu' }));
    expect(navigate).toHaveBeenCalledWith('data', 'LINEAGE', 'metric-npl');
  });

  it('lays nodes out by depth, consumers beside the focus', async () => {
    const layout = layoutLineage(await getLineage('metric-npl'));
    const at = (id: string) => layout.nodes.find((n) => n.id === id);
    expect(at('src-core')?.x).toBe(20);
    expect(at('raw-sales')?.x).toBe(20 + NODE_W + 40);
    expect(at('mart-credit')?.x).toBe(20 + 3 * (NODE_W + 40));
    expect(at('metric-npl')?.x).toBe(20 + 4 * (NODE_W + 40));
    // Consumers share the focus column, one above and one below.
    expect(at('report-t9')?.x).toBe(20 + 4 * (NODE_W + 40));
    expect(at('report-t9')!.y).toBeLessThan(at('metric-npl')!.y);
    expect(at('agent-risk')!.y).toBeGreaterThan(at('metric-npl')!.y);
    // The mart sits between its two inputs.
    expect(at('mart-credit')!.y).toBeGreaterThan(at('prep-loans')!.y);
    expect(at('mart-credit')!.y).toBeLessThan(at('raw-sales')!.y);
    // Freshness per node is not tracked yet, so no edge is drawn as late.
    expect(layout.edges.filter((e) => e.late)).toEqual([]);
  });

  it('asks for an object instead of drawing whichever table comes first', async () => {
    let asked = 0;
    server.use(
      http.get('*/v1/lineage', () => {
        asked += 1;
        return HttpResponse.json({});
      }),
    );
    wrap(<LineagePage />);
    expect(await screen.findByText('Chọn một đối tượng để xem dòng dữ liệu')).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Sơ đồ dòng dữ liệu' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Chọn đối tượng' }));
    expect(await screen.findByRole('dialog', { name: 'Đổi đối tượng' })).toBeInTheDocument();
    expect(asked).toBe(0);
  });

  it('keeps the plain dataset id the api keys as dataset:<id>', async () => {
    // GET /v1/lineage keys a node by kind and id (pipeline/routes.py), the picker by id alone.
    routeId = 'd-1';
    server.use(
      http.get('*/v1/lineage/targets', () =>
        HttpResponse.json({
          items: [
            { id: 'd-2', label: 'dim_customer' },
            { id: 'd-1', label: 'fact_sales' },
          ],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/lineage', ({ request }) => {
        const id = new URL(request.url).searchParams.get('object_id');
        if (id !== 'd-1') return HttpResponse.json({ status: 422 }, { status: 422 });
        const root = { key: 'dataset:d-1', kind: 'dataset', id: 'd-1', name: 'fact_sales' };
        return HttpResponse.json({
          root,
          direction: 'both',
          depth: 3,
          nodes: [root],
          edges: [],
          grouped: false,
          groups: [],
        });
      }),
    );
    const downloads: string[] = [];
    URL.createObjectURL = vi.fn(() => 'blob:lineage');
    URL.revokeObjectURL = vi.fn();
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      downloads.push(this.download);
    });
    wrap(<LineagePage />);
    expect(
      await screen.findByRole('heading', { name: 'fact_sales đi từ đâu' }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Xuất sơ đồ' }));
    expect(downloads).toEqual(['dong-du-lieu-d-1.svg']);
    click.mockRestore();
    fireEvent.click(screen.getByRole('button', { name: 'Đổi đối tượng' }));
    const dialog = await screen.findByRole('dialog', { name: 'Đổi đối tượng' });
    // The picker starts on the object drawn, so confirming it keeps that object.
    expect((await within(dialog).findAllByText('fact_sales')).length).toBeGreaterThan(0);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xem dòng dữ liệu' }));
    expect(navigate).toHaveBeenCalledWith('data', 'LINEAGE', 'd-1');
  });

  it('searches the objects on the api as the reader types', async () => {
    const asked: string[] = [];
    const targets = [
      { id: 'd-1', label: 'fact_sales' },
      { id: 'd-2', label: 'dim_customer' },
      { id: 'd-3', label: 'dim_branch' },
    ];
    server.use(
      http.get('*/v1/lineage/targets', ({ request }) => {
        const q = new URL(request.url).searchParams.get('q') ?? '';
        asked.push(q);
        return HttpResponse.json({
          items: targets.filter((t) => t.label.includes(q)),
          next_page_token: '',
        });
      }),
    );
    wrap(<LineagePage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Chọn đối tượng' }));
    const dialog = await screen.findByRole('dialog', { name: 'Đổi đối tượng' });
    expect(await within(dialog).findByRole('option', { name: 'fact_sales' })).toBeInTheDocument();
    const box = within(dialog).getByRole('searchbox', { name: 'Tìm đối tượng' });
    // Typed in one go: one search for the whole word, not one per key.
    for (const text of ['d', 'di', 'dim']) fireEvent.change(box, { target: { value: text } });
    await waitFor(() =>
      expect(within(dialog).queryByRole('option', { name: 'fact_sales' })).toBeNull(),
    );
    expect(
      within(dialog)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['dim_customer', 'dim_branch']);
    expect(asked).toEqual(['', 'dim']);
    fireEvent.click(within(dialog).getByRole('option', { name: 'dim_branch' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xem dòng dữ liệu' }));
    expect(navigate).toHaveBeenCalledWith('data', 'LINEAGE', 'd-3');
  });

  it('offers every object, page after page, however many the api holds', async () => {
    await fc.assert(
      fc.asyncProperty(
        fc.array(fc.integer({ min: 0, max: 30 }), { minLength: 1, maxLength: 4 }),
        async (sizes) => {
          const starts = sizes.map((_, i) => sizes.slice(0, i).reduce((a, b) => a + b, 0));
          server.use(
            http.get('*/v1/lineage/targets', ({ request }) => {
              const token = new URL(request.url).searchParams.get('page_token') ?? '';
              const page = token ? Number(token.slice(1)) : 0;
              return HttpResponse.json({
                items: Array.from({ length: sizes[page] }, (_, i) => ({
                  id: `d-${starts[page] + i}`,
                  label: `bang_${starts[page] + i}`,
                })),
                next_page_token: page + 1 < sizes.length ? `p${page + 1}` : '',
              });
            }),
          );
          wrap(<LineagePage />);
          fireEvent.click(await screen.findByRole('button', { name: 'Chọn đối tượng' }));
          const dialog = await screen.findByRole('dialog', { name: 'Đổi đối tượng' });
          const total = sizes.reduce((a, b) => a + b, 0);
          for (let page = 1; page < sizes.length; page += 1) {
            fireEvent.click(await within(dialog).findByRole('button', { name: 'Xem thêm' }));
            const shown = starts[page] + sizes[page];
            await waitFor(() =>
              expect(within(dialog).queryAllByRole('option')).toHaveLength(shown),
            );
          }
          await waitFor(() => expect(within(dialog).queryAllByRole('option')).toHaveLength(total));
          expect(within(dialog).queryByRole('button', { name: 'Xem thêm' })).toBeNull();
          cleanup();
        },
      ),
      { numRuns: 8 },
    );
  });
});
