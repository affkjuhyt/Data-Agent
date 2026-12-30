/**
 * Dữ liệu · Nguồn against the v1 mock: the workspace (list beside the inspector), the empty
 * state that only offers doors the product can read, the table profile, jobs and a collection.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import type { ReactNode } from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import JobsPage from './JobsPage';
import SourceDetailPage from './SourceDetailPage';
import SourcesPage from './SourcesPage';
import TableProfilePage from './TableProfilePage';
import UploadPage from './UploadPage';
import { closeFacet, openFacet } from '../../test-utils/facets';

const app = vi.hoisted(() => ({
  navigate: vi.fn(),
  routeId: undefined as string | undefined,
  searchStr: '',
}));
vi.mock('../../AppStateContext', () => ({ useAppState: () => app }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.use(...createHandlers()));
afterEach(() => {
  // The manage pages keep their filters in the address; each test starts from a clean one.
  window.history.replaceState(null, '', '/');
  server.resetHandlers();
  app.navigate.mockReset();
  app.routeId = undefined;
  app.searchStr = '';
});
afterAll(() => server.close());

const renderPage = (page: ReactNode) => render(<ToastProvider>{page}</ToastProvider>);

/** Picks a file in the header's chooser and waits for its column review. */
async function uploadFile(name: string) {
  // The file input behind "Tải tệp" is hidden from the accessibility tree.
  fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, {
    target: { files: [new File(['x'], name)] },
  });
  await screen.findByRole('heading', { name });
}

describe('SourcesPage', () => {
  it('lists the sources as a table and opens the one chosen beside it', async () => {
    renderPage(<SourcesPage />);
    const core = await screen.findByRole('row', { name: 'Mở Core banking' });
    expect(core).toHaveTextContent('core-db.noibo');
    expect(core).toHaveTextContent('Oracle');
    expect(core).toHaveTextContent('Đang đồng bộ');
    expect(screen.getByText('đăng nhập lỗi')).toBeInTheDocument();
    expect(screen.getByText(/Tìm thấy/)).toHaveTextContent('Tìm thấy 12 / 12 nguồn');

    fireEvent.click(core);
    const panel = await screen.findByRole('complementary', { name: 'Chi tiết nguồn' });
    expect(within(panel).getByRole('heading', { name: 'Core banking' })).toBeInTheDocument();
    expect(await within(panel).findByRole('button', { name: /LD_LOANS/ })).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole('button', { name: 'Đóng chi tiết' }));
    expect(screen.queryByRole('complementary', { name: 'Chi tiết nguồn' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Thêm nguồn' }));
    expect(app.navigate).toHaveBeenCalledWith('data', 'CONNECT');
  });

  it('shows one way of reading at a time, and only the sources to fix', async () => {
    app.searchStr = '?loai=warehouse';
    renderPage(<SourcesPage />);
    await screen.findByRole('row', { name: 'Mở DWH bán lẻ' });
    expect(screen.queryByRole('row', { name: 'Mở Core banking' })).toBeNull();
    expect(screen.getByRole('tab', { name: /Cơ sở dữ liệu/ })).toHaveAttribute(
      'aria-selected',
      'true',
    );
    fireEvent.click(screen.getByRole('tab', { name: /REST API/ }));
    expect(app.navigate).toHaveBeenCalledWith('data', 'SOURCES', undefined, {
      query: { loai: 'api', 'f.connection': '' },
      replace: true,
    });
    fireEvent.click(screen.getByRole('button', { name: 'Chỉ xem nguồn cần sửa' }));
    expect(screen.queryByRole('row', { name: 'Mở Kho dữ liệu doanh nghiệp' })).toBeNull();
    expect(screen.getByRole('row', { name: 'Mở DWH bán lẻ' })).toBeInTheDocument();
  });

  it('narrows by search and by the facets', async () => {
    renderPage(<SourcesPage />);
    await screen.findByRole('row', { name: 'Mở Core banking' });
    fireEvent.change(screen.getByRole('textbox', { name: 'Tìm nguồn' }), {
      target: { value: 'edw' },
    });
    expect(screen.queryByRole('row', { name: 'Mở Core banking' })).toBeNull();
    expect(screen.getByRole('row', { name: 'Mở Kho dữ liệu doanh nghiệp' })).toBeInTheDocument();
    fireEvent.change(screen.getByRole('textbox', { name: 'Tìm nguồn' }), { target: { value: '' } });

    const mode = openFacet('Cách đọc');
    fireEvent.click(within(mode).getByRole('checkbox', { name: 'Truy vấn tại chỗ' }));
    closeFacet();
    expect(screen.queryByRole('row', { name: 'Mở Core banking' })).toBeNull();
    expect(screen.getByRole('row', { name: 'Mở DWH bán lẻ' })).toBeInTheDocument();
  });

  it('edits the settings the api takes, and archives after a confirm', async () => {
    let patched: Record<string, unknown> | undefined;
    server.events.on('request:start', async ({ request }) => {
      if (request.method === 'PATCH')
        patched = (await request.clone().json()) as Record<string, unknown>;
    });
    renderPage(<SourcesPage />);
    await screen.findByRole('row', { name: 'Mở Core banking' });
    fireEvent.click(screen.getByRole('button', { name: 'Thao tác với Core banking' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Sửa thiết lập' }));
    // The form opens once the source's current settings are read.
    const timeout = await screen.findByRole('spinbutton', { name: 'Giới hạn truy vấn (giây)' });
    const dialog = screen.getByRole('dialog', { name: 'Sửa Core banking' });
    fireEvent.change(timeout, { target: { value: '2' } });
    fireEvent.blur(timeout);
    expect(await within(dialog).findByText('Ít nhất 5 giây.')).toBeInTheDocument();
    fireEvent.change(timeout, { target: { value: '120' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(patched).toEqual({ query_timeout_s: 120 }));
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Sửa Core banking' })).toBeNull(),
    );

    fireEvent.click(screen.getByRole('button', { name: 'Thao tác với Core banking' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Lưu trữ' }));
    const confirm = await screen.findByRole('alertdialog', { name: 'Lưu trữ Core banking?' });
    fireEvent.click(within(confirm).getByRole('button', { name: 'Lưu trữ' }));
    await waitFor(() => expect(patched).toEqual({ status: 'archived' }));
    await waitFor(() => expect(screen.queryByRole('row', { name: 'Mở Core banking' })).toBeNull());

    // The archive is its own list, and a source leaves it back to draft.
    fireEvent.click(await screen.findByRole('button', { name: /Đã lưu trữ \(\d+\)/ }));
    fireEvent.click(await screen.findByRole('button', { name: 'Thao tác với Core banking' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Khôi phục' }));
    await waitFor(() => expect(patched).toEqual({ status: 'draft' }));
    await waitFor(() => expect(screen.queryByRole('row', { name: 'Mở Core banking' })).toBeNull());
    fireEvent.click(screen.getByRole('button', { name: 'Nguồn đang dùng' }));
    expect(await screen.findByRole('row', { name: 'Mở Core banking' })).toBeInTheDocument();

    // Archived again, it is deleted from the archive for good.
    fireEvent.click(screen.getByRole('button', { name: 'Thao tác với Core banking' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Lưu trữ' }));
    fireEvent.click(
      within(await screen.findByRole('alertdialog', { name: 'Lưu trữ Core banking?' })).getByRole(
        'button',
        { name: 'Lưu trữ' },
      ),
    );
    fireEvent.click(await screen.findByRole('button', { name: /Đã lưu trữ \(\d+\)/ }));
    fireEvent.click(await screen.findByRole('button', { name: 'Thao tác với Core banking' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Xoá' }));
    fireEvent.click(
      within(await screen.findByRole('alertdialog', { name: 'Xoá Core banking?' })).getByRole(
        'button',
        { name: 'Xoá' },
      ),
    );
    // The archive left empty says so, not the first-run connector catalogue.
    expect(
      await screen.findByRole('heading', { name: 'Không có nguồn nào trong lưu trữ' }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Chưa có dữ liệu để hỏi' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Về nguồn đang dùng' }));
    expect(await screen.findAllByRole('row', { name: /Mở / })).not.toHaveLength(0);
    expect(screen.queryByRole('row', { name: 'Mở Core banking' })).toBeNull();
    server.events.removeAllListeners();
  });

  it('offers Thêm nguồn when there is no source yet', async () => {
    server.use(
      http.get('*/v1/sources', () => HttpResponse.json({ items: [], next_page_token: '' })),
    );
    renderPage(<SourcesPage />);
    expect(
      await screen.findByRole('heading', { name: 'Chưa có dữ liệu để hỏi' }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Thêm nguồn' }));
    expect(app.navigate).toHaveBeenCalledWith('data', 'CONNECT');
  });

  it('says why the list did not load, with a retry', async () => {
    server.use(
      http.get('*/v1/sources', () =>
        HttpResponse.json({ code: 'unavailable', detail: 'Hết giờ.' }, { status: 503 }),
      ),
    );
    renderPage(<SourcesPage />);
    expect(await screen.findByText(/Không tải được danh sách nguồn/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Thử lại' })).toBeInTheDocument();
  });
});

describe('TableProfilePage', () => {
  it('AC-04-02-07 labels a table description an agent wrote as a suggestion', async () => {
    app.routeId = 'src-core';
    renderPage(<SourceDetailPage />);
    const cif = (await screen.findByText('CIF_CUSTOMERS')).closest('tr')!;
    expect(within(cif).getByText('gợi ý')).toBeInTheDocument();
    const loans = screen.getByText('LD_LOANS').closest('tr')!;
    expect(within(loans).queryByText('gợi ý')).toBeNull();
  });

  it('profiles each column and shows the agent remarks', async () => {
    app.routeId = 'tbl-ld-loans';
    renderPage(<TableProfilePage />);
    expect(await screen.findByRole('heading', { name: 'LD_LOANS' })).toBeInTheDocument();
    expect(screen.getByText(/^1\.284\.562 dòng · 24 cột/)).toBeInTheDocument();
    const flag = screen.getByText('restructure_flag').closest('tr')!;
    expect(within(flag).getByText('62%')).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { name: 'Agent Chuẩn bị dữ liệu nhận xét' }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: 'Quyền' })).toBeNull();
    expect(screen.queryByRole('tab', { name: 'Mẫu dữ liệu' })).toBeNull();
    expect(screen.queryByRole('tab', { name: 'Cấu trúc & lịch sử' })).toBeNull();
    expect(screen.queryByRole('tab', { name: 'Dòng dữ liệu' })).toBeNull();
    expect(screen.getByRole('tab', { name: 'Hợp đồng dữ liệu' })).toBeInTheDocument();
  });

  it('hands the table to Hỏi đáp as the question, not an empty Ask', async () => {
    app.routeId = 'tbl-ld-loans';
    window.history.replaceState(null, '', '/');
    renderPage(<TableProfilePage />);
    await screen.findByRole('heading', { name: 'LD_LOANS' });
    fireEvent.click(
      screen.queryByRole('link', { name: 'Hỏi về bảng này' }) ??
        screen.getByRole('button', { name: 'Hỏi về bảng này' }),
    );
    expect(app.navigate).toHaveBeenCalledWith('analyst', 'ASK', undefined, {
      query: { q: expect.stringMatching(/^Bảng LD_LOANS của nguồn /) },
    });
  });

  it('refuses a crafted id without calling the API', async () => {
    app.routeId = '..%2Fadmin';
    renderPage(<TableProfilePage />);
    expect(await screen.findByText(/Đường dẫn chứa mã không hợp lệ/)).toBeInTheDocument();
  });
});

describe('JobsPage', () => {
  it('shows each job with its 24-hour strip and filters problems', async () => {
    renderPage(<JobsPage />);
    expect(await screen.findByText('retail_sales')).toBeInTheDocument();
    expect(screen.getByText('Lỗi, đăng nhập')).toBeInTheDocument();
    expect(screen.getByText('1,28 tr')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'Có vấn đề 2' }));
    expect(screen.queryByText('ld_loans')).toBeNull();
    expect(screen.getByText('card_transactions')).toBeInTheDocument();
  });

  it('resumes a paused job', async () => {
    renderPage(<JobsPage />);
    const row = (await screen.findByText('card_transactions')).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: 'Thao tác với card_transactions' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Tiếp tục' }));
    await waitFor(() => expect(within(row).getByText('Đang chạy')).toBeInTheDocument());
  });

  it('offers no run on a job of a deleted source, and deletes only what no longer runs', async () => {
    const job = (id: string, source_state: string) => ({
      id,
      name: id,
      mode: 'incremental',
      source_object: id,
      source_name: 'demo-shop',
      source_state,
      status: 'active',
      paused_reason: null,
      last_run: null,
    });
    let items = [job('orders', 'in_use'), job('customers', 'deleted')];
    const asked: unknown[] = [];
    server.use(
      http.get('*/v1/jobs', () => HttpResponse.json({ items, next_page_token: '' })),
      http.get('*/v1/job-runs', () => HttpResponse.json({ items: [], next_page_token: '' })),
      http.delete('*/v1/jobs/:id', ({ params }) => {
        asked.push(params.id);
        items = items.filter((j) => j.id !== params.id);
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderPage(<JobsPage />);
    expect(await screen.findByText('Đã ngừng, nguồn đã xoá')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Thao tác với customers' }));
    expect(screen.getAllByRole('menuitem')).toEqual([
      screen.getByRole('menuitem', { name: 'Xoá' }),
    ]);
    fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' });

    fireEvent.click(screen.getByRole('checkbox', { name: 'Chọn cả trang' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xoá' }));
    const dialog = await screen.findByRole('alertdialog', { name: 'Xoá 2 job nạp?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xoá' }));
    expect(await screen.findByRole('alertdialog', { name: 'Xoá orders?' })).toHaveTextContent(
      'tạm dừng trước rồi xoá',
    );
    expect(asked).toEqual(['customers']);
    await waitFor(() => expect(screen.queryByText('customers')).toBeNull());
  });
});

describe('UploadPage', () => {
  it('reads a spreadsheet, lets the columns be edited, and creates the table', async () => {
    renderPage(<UploadPage />);
    const file = new File(['x'], 'chi_tieu_chi_nhanh_Q4.xlsx');
    // The file input behind "Chọn tệp" is hidden from the accessibility tree.
    fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, {
      target: { files: [file] },
    });
    expect(
      await screen.findByRole('heading', { name: 'chi_tieu_chi_nhanh_Q4.xlsx' }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Agent nhận ra dòng tiêu đề ở dòng 3 \(dòng 1–2 là tiêu đề báo cáo\)/),
    ).toBeInTheDocument();
    expect(screen.getByText('upload.chi_tieu_chi_nhanh (mới)')).toBeInTheDocument();
    expect(screen.getByText('3 dòng sai')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Tên cột cho “Mã CN”'), { target: { value: 'Ma CN' } });
    expect(screen.getByLabelText('Tên cột cho “Mã CN”')).toHaveValue('ma_cn');
    fireEvent.click(screen.getByRole('button', { name: 'Tạo bảng' }));
    await waitFor(() => expect(app.navigate).toHaveBeenCalledWith('data', 'JOBS'));
  });

  it('DA-06: shows the layout it read, turns an operation off and previews the rows', async () => {
    const wire = (unpivot: boolean) => ({
      id: '0190a000-0000-7000-8000-00000000da06',
      data_space_id: '0190a000-0000-7000-8000-000000000001',
      uploader_id: '0190a000-0000-7000-8000-000000000002',
      file_name: 'doanh_thu_q1.xlsx',
      object_key: 'k',
      size_bytes: 10,
      sheet: 'Sheet',
      header_row: 5,
      encoding: null,
      decimal_sep: null,
      column_map: (unpivot
        ? ['Vùng', 'Sản phẩm', 'Kỳ', 'Doanh thu']
        : ['Vùng', 'Sản phẩm', 'Doanh thu - T1', 'Doanh thu - T2', 'Doanh thu - T3', 'Cả quý']
      ).map((header) => ({ header, name: header, type: 'string', example: '' })),
      validation: {
        row_count: 12,
        layout: {
          title_rows: 3,
          joined_header: true,
          totals: [8, 11, 12],
          fill_down: ['Vùng'],
          periods: { 'Doanh thu': ['T1', 'T2', 'T3'] },
          sum_columns: ['Cả quý'],
          apply: { drop_totals: true, fill_down: true, unpivot },
        },
      },
      error_ratio: null,
      target_dataset_id: null,
      replace_mode: null,
      expires_at: '2026-12-31T00:00:00Z',
      status: 'analyzed',
      created_at: '2026-12-12T00:00:00Z',
      updated_at: '2026-12-12T00:00:00Z',
    });
    let unpivot = true;
    const patched: unknown[] = [];
    server.use(
      http.post('*/v1/uploads', () => HttpResponse.json(wire(true), { status: 201 })),
      http.patch('*/v1/uploads/:id', async ({ request }) => {
        patched.push(await request.json());
        unpivot = false;
        return HttpResponse.json(wire(false));
      }),
      http.get('*/v1/uploads/:id/preview', () =>
        HttpResponse.json(
          unpivot
            ? {
                file_name: 'doanh_thu_q1.xlsx',
                columns: ['Vùng', 'Sản phẩm', 'Kỳ', 'Doanh thu'],
                rows: [['Miền Bắc', 'Xe đạp', 'T1', 10]],
                truncated: true,
              }
            : {
                file_name: 'doanh_thu_q1.xlsx',
                columns: ['Vùng', 'Sản phẩm', 'Doanh thu - T1', 'Cả quý'],
                rows: [['Miền Bắc', 'Xe đạp', 10, 60]],
                truncated: true,
              },
        ),
      ),
    );
    renderPage(<UploadPage />);
    fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, {
      target: { files: [new File(['x'], 'doanh_thu_q1.xlsx')] },
    });
    const card = await screen.findByRole('region', { name: 'Bố cục bảng' });
    expect(
      within(card).getByText('Dòng 1–3 là tiêu đề báo cáo, không phải dữ liệu.'),
    ).toBeInTheDocument();
    expect(within(card).getByText('Bỏ 3 dòng tổng (dòng 8, 11, 12)')).toBeInTheDocument();
    expect(within(card).getByText('Điền xuống ô trống của cột “Vùng”')).toBeInTheDocument();
    const turn = within(card).getByRole('switch', { name: /Chuyển 3 cột kỳ \(T1…T3\)/ });
    expect(turn).toHaveAttribute('aria-checked', 'true');
    expect(await within(card).findByRole('cell', { name: 'T1' })).toBeInTheDocument();
    fireEvent.click(turn);
    await waitFor(() => expect(patched).toEqual([{ layout: { unpivot: false } }]));
    expect(await within(card).findByRole('columnheader', { name: 'Cả quý' })).toBeInTheDocument();
    expect(screen.getByText('Doanh thu - T1', { selector: 'td' })).toBeInTheDocument();
  });

  it('DA-14: lists the tables of a sheet and reads the one chosen', async () => {
    const wire = (table: number) => ({
      id: '0190a000-0000-7000-8000-00000000da14',
      data_space_id: '0190a000-0000-7000-8000-000000000001',
      uploader_id: '0190a000-0000-7000-8000-000000000002',
      file_name: 'hai_bang.xlsx',
      object_key: 'k',
      size_bytes: 10,
      sheet: 'Sheet',
      header_row: table === 1 ? 7 : 2,
      encoding: null,
      decimal_sep: null,
      column_map: (table === 1 ? ['Kênh', 'Số đơn'] : ['Vùng', 'Doanh thu']).map((header) => ({
        header,
        name: header,
        type: 'string',
        example: '',
      })),
      validation: {
        layout: {
          title_rows: 1,
          first_row: table === 1 ? 6 : 1,
          joined_header: false,
          totals: [],
          fill_down: [],
          periods: {},
          sum_columns: [],
          tables: [
            { index: 0, first_row: 1, last_row: 4, title: 'DOANH THU THEO VÙNG' },
            { index: 1, first_row: 6, last_row: 10, title: 'SỐ ĐƠN THEO KÊNH' },
          ],
          table,
          apply: { drop_totals: true, fill_down: true, unpivot: true, table },
        },
      },
      error_ratio: null,
      target_dataset_id: null,
      replace_mode: null,
      expires_at: '2026-12-31T00:00:00Z',
      status: 'analyzed',
      created_at: '2026-12-13T00:00:00Z',
      updated_at: '2026-12-13T00:00:00Z',
    });
    const patched: unknown[] = [];
    server.use(
      http.post('*/v1/uploads', () => HttpResponse.json(wire(1), { status: 201 })),
      http.patch('*/v1/uploads/:id', async ({ request }) => {
        patched.push(await request.json());
        return HttpResponse.json(wire(0));
      }),
      http.get('*/v1/uploads/:id/preview', () =>
        HttpResponse.json({
          file_name: 'hai_bang.xlsx',
          columns: ['Vùng'],
          rows: [['Bắc']],
          truncated: false,
        }),
      ),
    );
    renderPage(<UploadPage />);
    fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, {
      target: { files: [new File(['x'], 'hai_bang.xlsx')] },
    });
    const card = await screen.findByRole('region', { name: 'Bố cục bảng' });
    expect(within(card).getByText('Sheet có 2 bảng; chọn bảng để tạo:')).toBeInTheDocument();
    // Rows as the sheet numbers them: the chosen table's title is row 6.
    expect(
      within(card).getByText('Dòng 6 là tiêu đề báo cáo, không phải dữ liệu.'),
    ).toBeInTheDocument();
    fireEvent.click(within(card).getByRole('button', { name: /Bảng trong sheet/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'DOANH THU THEO VÙNG (dòng 1–4)' }));
    await waitFor(() => expect(patched).toEqual([{ layout: { table: 0 } }]));
    expect(await screen.findByLabelText('Tên cột cho “Vùng”')).toBeInTheDocument();
  });

  it('reopens a file already uploaded and shows the same columns', async () => {
    renderPage(<UploadPage />);
    await uploadFile('chi_tieu_chi_nhanh_Q4.xlsx');
    fireEvent.click(screen.getByRole('button', { name: 'Danh sách tệp' }));
    const row = await screen.findByRole('row', { name: 'Mở chi_tieu_chi_nhanh_Q4.xlsx' });
    expect(row).toHaveTextContent('Chờ kiểm tra cột');
    fireEvent.click(row);
    expect(
      await screen.findByRole('heading', { name: 'chi_tieu_chi_nhanh_Q4.xlsx' }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Tên cột cho “Mã CN”')).toHaveValue('branch_code');
  });

  it('lists the uploads with search and facets, and deletes the ones chosen', async () => {
    renderPage(<UploadPage />);
    expect(await screen.findByText('Kéo tệp vào đây, hoặc chọn từ máy.')).toBeInTheDocument();
    for (const name of ['chi_tieu_Q4.xlsx', 'ke_hoach.csv', 'doanh_so.xlsx']) {
      await uploadFile(name);
      fireEvent.click(screen.getByRole('button', { name: 'Danh sách tệp' }));
    }
    await screen.findByRole('row', { name: 'Mở doanh_so.xlsx' });
    expect(screen.getByText(/Tìm thấy/)).toHaveTextContent('Tìm thấy 3 / 3 tệp');

    fireEvent.change(screen.getByRole('textbox', { name: /Tìm/ }), { target: { value: 'ke_' } });
    expect(screen.getByText(/Tìm thấy/)).toHaveTextContent('Tìm thấy 1 / 3 tệp');
    fireEvent.change(screen.getByRole('textbox', { name: /Tìm/ }), { target: { value: '' } });
    fireEvent.click(within(openFacet('Loại tệp')).getByRole('checkbox', { name: /XLSX/ }));
    closeFacet();
    expect(screen.getByText(/Tìm thấy/)).toHaveTextContent('Tìm thấy 2 / 3 tệp, 1 bộ lọc');

    fireEvent.click(screen.getByRole('checkbox', { name: 'Chọn chi_tieu_Q4.xlsx' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Chọn doanh_so.xlsx' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xoá' }));
    const dialog = await screen.findByRole('alertdialog', { name: 'Xoá 2 tệp?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xoá' }));
    expect(await screen.findByText('Đã xoá 2 tệp.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Bỏ lọc (1)' }));
    await waitFor(() =>
      expect(screen.getByText(/Tìm thấy/)).toHaveTextContent('Tìm thấy 1 / 1 tệp'),
    );
  });

  it('puts the open review in the address and closes it when the address drops the id', async () => {
    const view = renderPage(<UploadPage />);
    await uploadFile('chi_tieu_Q4.xlsx');
    const id = app.navigate.mock.calls.at(-1)?.[2] as string;
    expect(app.navigate).toHaveBeenLastCalledWith('data', 'UPLOAD', id);
    app.routeId = id;
    view.rerender(
      <ToastProvider>
        <UploadPage />
      </ToastProvider>,
    );
    // Clicking Tải tệp in the nav: same page, no id.
    app.routeId = undefined;
    view.rerender(
      <ToastProvider>
        <UploadPage />
      </ToastProvider>,
    );
    expect(await screen.findByRole('row', { name: 'Mở chi_tieu_Q4.xlsx' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'chi_tieu_Q4.xlsx' })).toBeNull();
  });

  it('keeps Tạo bảng off and says why while the agent has not read the file', async () => {
    server.use(
      http.get('*/v1/uploads/:id', () =>
        HttpResponse.json({
          id: 'up-1',
          file_name: 'moi_tai.csv',
          size_bytes: 10,
          sheet: null,
          header_row: null,
          column_map: [],
          validation: {},
          encoding: null,
          decimal_sep: null,
          error_ratio: null,
          target_dataset_id: null,
          expires_at: '2026-12-31T00:00:00Z',
          status: 'uploaded',
          created_at: '2026-12-17T00:00:00Z',
          updated_at: '2026-12-17T00:00:00Z',
        }),
      ),
    );
    app.routeId = 'up-1';
    renderPage(<UploadPage />);
    expect(await screen.findByText(/Agent đang đọc tệp/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Tạo bảng' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });

  it('opens the upload the route names, and deletes it from its review', async () => {
    renderPage(<UploadPage />);
    await uploadFile('chi_tieu_Q4.xlsx');
    const id = (await (await fetch('http://localhost/v1/uploads')).json()).items[0].id;
    cleanup();
    app.routeId = id;
    renderPage(<UploadPage />);
    expect(await screen.findByRole('heading', { name: 'chi_tieu_Q4.xlsx' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Thao tác khác với chi_tieu_Q4.xlsx' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Xoá tệp' }));
    const dialog = await screen.findByRole('alertdialog', { name: 'Xoá chi_tieu_Q4.xlsx?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xoá' }));
    await waitFor(() => expect(app.navigate).toHaveBeenCalledWith('data', 'UPLOAD'));
  });
});
