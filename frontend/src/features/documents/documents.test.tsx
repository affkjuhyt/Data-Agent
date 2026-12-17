/**
 * P05 Tài liệu phi cấu trúc against the v1 mock: the document viewer and its tabs, the email and
 * call viewers, the library, the quality queue, validity, answers from documents, extraction
 * schemas and the collection dialogs.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import RedirectToAsk from '../ask/RedirectToAsk';
import DocumentsPage from './DocumentsPage';
import DocumentViewerPage from './DocumentViewerPage';
import ExtractionSchemaPage from './ExtractionSchemaPage';
import QualityQueuePage from './QualityQueuePage';
import ValidityPage from './ValidityPage';

const navigate = vi.fn();
let routeId: string | undefined;
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate, routeId }) }));
vi.mock('../../components/shell/useCapabilities', () => ({
  useCapabilities: () => new Set(['admin_data']),
}));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  routeId = undefined;
  server.resetHandlers(...createHandlers());
});
afterEach(() => navigate.mockReset());
afterAll(() => server.close());

const wrap = (ui: React.ReactNode) => render(<ToastProvider>{ui}</ToastProvider>);

describe('DocumentViewerPage', () => {
  it('shows the page with the extracted fields and fixes the uncertain one', async () => {
    routeId = 'doc-hs-0187';
    wrap(<DocumentViewerPage />);
    expect(
      await screen.findByText(/Agent đã đọc hợp đồng này và trích 14 trường/),
    ).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Hợp đồng tín dụng' })).toBeInTheDocument();
    expect(screen.getByText('Trang 3 / 12')).toBeInTheDocument();
    expect(await screen.findByRole('img', { name: /Số tiền vay/ })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Trường (14)' })).toHaveAttribute(
      'aria-selected',
      'true',
    );
    expect(
      screen.getByText('Số tiền vay: độ tin thấp do chữ viết tay đè lên số in'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /báo xung đột/ })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Sửa thành 1.250.000.000' }));
    expect(await screen.findByText('Đã sửa loan_amount thành 1.250.000.000.')).toBeInTheDocument();
    expect(await screen.findByText('1.250.000.000 đ')).toBeInTheDocument();
    expect(screen.queryByText('Số tiền vay: độ tin thấp do chữ viết tay đè lên số in')).toBeNull();
  });

  it('turns pages, switches to the text and edits it in place', async () => {
    routeId = 'doc-hs-0187';
    wrap(<DocumentViewerPage />);
    await screen.findByText('Trang 3 / 12');
    fireEvent.click(screen.getByRole('radio', { name: 'Văn bản' }));
    expect(await screen.findByText(/Bên B đồng ý cho Bên A vay/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Trang sau' }));
    expect(await screen.findByText('Trang 4 / 12')).toBeInTheDocument();
    fireEvent.click(
      within(screen.getByRole('navigation', { name: 'Các trang' })).getByRole('button', {
        name: 'Trang 3',
      }),
    );
    expect(await screen.findByText('Trang 3 / 12')).toBeInTheDocument();

    fireEvent.click(await screen.findByRole('button', { name: 'Sửa văn bản trang' }));
    const text = await screen.findByRole('textbox', { name: 'Văn bản trang 3' });
    fireEvent.change(text, { target: { value: 'Bên B đồng ý cho Bên A vay 1.250.000.000 đồng.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu trang' }));
    expect(
      await screen.findByText('Đã lưu trang 3. Các đoạn sẽ được chia lại.'),
    ).toBeInTheDocument();
  });

  it('removes the document and goes back to its collection', async () => {
    routeId = 'doc-hs-0187';
    wrap(<DocumentViewerPage />);
    fireEvent.click(await screen.findByRole('button', { name: /Thao tác khác với/ }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Xoá tài liệu' }));
    fireEvent.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Xoá' }),
    );
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith('data', 'COLLECTION', expect.any(String)),
    );
  });

  it('lists chunks and history in their tabs', async () => {
    routeId = 'doc-hs-0187';
    wrap(<DocumentViewerPage />);
    // Chunks come with each page (A2), numbered in the document's order.
    fireEvent.click(await screen.findByRole('tab', { name: 'Đoạn văn' }));
    expect(await screen.findByText('Trang 3, đoạn 1')).toBeInTheDocument();
    expect(screen.getByText('Trang 5, đoạn 3')).toBeInTheDocument();
    expect(screen.getByText(/412 đoạn trong bộ sưu tập/)).toBeInTheDocument();
    // Figma's Liên kết tab is not in the design.
    expect(screen.queryByRole('tab', { name: 'Liên kết' })).toBeNull();

    // The versions, then who read or changed it from the audit log.
    fireEvent.click(screen.getByRole('tab', { name: 'Lịch sử' }));
    expect(await screen.findByText('Người dùng xem tài liệu')).toBeInTheDocument();
    expect(screen.getByText(/Agent sửa thông tin tài liệu/)).toBeInTheDocument();
    expect(screen.getByText(/Nạp Hợp đồng tín dụng/)).toBeInTheDocument();
  });

  it('opens a document of a collection from the collection screen', async () => {
    routeId = 'doc-hdtd';
    wrap(<DocumentViewerPage />);
    expect(await screen.findByText('Trang 4 / 6')).toBeInTheDocument();
    expect(screen.getByText(/trang 4 có chữ viết tay mờ/)).toBeInTheDocument();
  });

  it('draws an email thread and answers the review the agent asked for', async () => {
    routeId = 'doc-mail-3390';
    wrap(<DocumentViewerPage />);
    expect(
      await screen.findByRole('heading', { name: 'Phí trả nợ trước hạn không đúng hợp đồng' }),
    ).toBeInTheDocument();
    expect(screen.getByText('HĐTD_scan.pdf · Biên lai.jpg')).toBeInTheDocument();
    expect(screen.getByText('Khiếu nại phí · trả nợ trước hạn')).toBeInTheDocument();
    const threads = await screen.findByRole('navigation', { name: 'Các thư' });
    expect(await within(threads).findByText('Mức cao')).toBeInTheDocument();
    expect(within(threads).getAllByText('Thấp')).toHaveLength(2);

    fireEvent.click(screen.getByRole('button', { name: 'Chấp nhận' }));
    expect(await screen.findByText('Đã chấp nhận bản nháp.')).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByText('Bản nháp trả lời: hoàn 2% phí, xin lỗi khách hàng')).toBeNull(),
    );

    fireEvent.click(within(threads).getByRole('button', { name: /Đề nghị giảm lãi suất/ }));
    expect(navigate).toHaveBeenCalledWith('data', 'DOCUMENT', 'doc-mail-1180');
  });

  it('draws a call with its transcript and seeks to a line', async () => {
    routeId = 'doc-call-88213';
    wrap(<DocumentViewerPage />);
    expect(
      await screen.findByRole('heading', { name: 'Cuộc gọi #CL-88213 · 08/10 10:42' }),
    ).toBeInTheDocument();
    expect(screen.getByText('01:12 / 04:38')).toBeInTheDocument();
    expect(screen.getByText('15.000.000 đ · 20/10')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /00:15/ }));
    expect(screen.getByText('00:15 / 04:38')).toBeInTheDocument();
  });
});

describe('DocumentsPage, the library', () => {
  afterEach(() => window.history.replaceState(null, '', '/'));

  it('lists every document, narrows to a collection and opens one in the viewer', async () => {
    wrap(<DocumentsPage />);
    expect(await screen.findByText('Thông tư phân loại nợ (2024)')).toBeInTheDocument();
    expect(screen.getByText(/Tìm thấy/)).toHaveTextContent('Tìm thấy 9 / 9 tài liệu');
    expect(screen.getByText('Hết hiệu lực 30/09/2026')).toBeInTheDocument();
    expect(
      screen.getByRole('progressbar', { name: 'Tiến độ Công văn hướng dẫn trích lập 2026' }),
    ).toHaveAttribute('aria-valuenow', '62');

    // Under 1024px (jsdom) the column with the collections starts folded.
    const unfold = screen.queryByRole('button', { name: 'Hiện bộ lọc' });
    if (unfold) fireEvent.click(unfold);
    fireEvent.change(screen.getByRole('textbox', { name: 'Tìm tài liệu' }), {
      target: { value: 'TT 31' },
    });
    expect(screen.getByText(/Tìm thấy/)).toHaveTextContent('Tìm thấy 1 / 9 tài liệu');
    fireEvent.change(screen.getByRole('textbox', { name: 'Tìm tài liệu' }), {
      target: { value: '' },
    });
    fireEvent.click(screen.getByRole('checkbox', { name: /Hết hiệu lực/ }));
    expect(screen.getByText(/Tìm thấy/)).toHaveTextContent('Tìm thấy 2 / 9 tài liệu, 1 bộ lọc');
    fireEvent.click(screen.getByRole('button', { name: 'Bỏ lọc (1)' }));
    const nav = screen.getByRole('navigation', { name: 'Bộ sưu tập' });
    fireEvent.click(within(nav).getByRole('button', { name: /Văn bản pháp quy/ }));
    expect(navigate).toHaveBeenCalledWith('data', 'COLLECTION', 'col-regulation');

    fireEvent.click(screen.getByRole('row', { name: 'Mở Thông tư phân loại nợ (2024)' }));
    const panel = await screen.findByRole('complementary', { name: 'Chi tiết tài liệu' });
    expect(within(panel).getByText('TT 31/2024/TT-NHNN')).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole('link', { name: 'Mở tài liệu' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('data', 'DOCUMENT', 'doc-tt31'));
  });

  it('shows only the collection in the route, with its purpose', async () => {
    routeId = 'col-regulation';
    wrap(<DocumentsPage />);
    expect(await screen.findByRole('heading', { name: 'Văn bản pháp quy' })).toBeInTheDocument();
    expect(screen.getByText(/Tra cứu văn bản pháp quy/)).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByText(/Tìm thấy/)).toHaveTextContent('Tìm thấy 4 / 4 tài liệu'),
    );
    expect(screen.queryByText('Quy chế trích lập dự phòng nội bộ')).not.toBeInTheDocument();
  });

  it('uploads files into the collection in view', async () => {
    routeId = 'col-regulation';
    wrap(<DocumentsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Nạp tài liệu' }));
    const dialog = await screen.findByRole('dialog', { name: 'Nạp tài liệu' });
    fireEvent.change(dialog.querySelector('input[type="file"]') as HTMLInputElement, {
      target: {
        files: [
          new File(['x'], 'TT_01.pdf', { type: 'application/pdf' }),
          new File(['y'], 'TT_02.pdf', { type: 'application/pdf' }),
        ],
      },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Nạp 2 tệp' }));
    expect(
      await screen.findByText('Đã nhận 2 tệp. Agent Tài liệu đang xử lý.'),
    ).toBeInTheDocument();
  });

  it('creates a collection with the media kinds ticked and opens it', async () => {
    wrap(<DocumentsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo bộ sưu tập' }));
    const dialog = await screen.findByRole('dialog', { name: 'Tạo bộ sưu tập' });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Tên' }), {
      target: { value: 'Biên bản kiểm tra' },
    });
    expect(within(dialog).getByText('Mã: bien_ban_kiem_tra')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tạo' }));
    expect(await within(dialog).findByText('Ghi mục đích sử dụng.')).toBeInTheDocument();
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Mục đích sử dụng' }), {
      target: { value: 'kiểm tra sau cho vay' },
    });
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'PDF' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tạo' }));
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith(
        'data',
        'COLLECTION',
        expect.stringMatching(/^col-new-/),
      ),
    );
  });

  it('edits a collection that holds documents without its purpose, and archives it', async () => {
    routeId = 'col-regulation';
    wrap(<DocumentsPage />);
    await screen.findByRole('heading', { name: 'Văn bản pháp quy' });
    await screen.findByText('Thông tư phân loại nợ (2024)');
    fireEvent.click(screen.getByRole('button', { name: 'Thao tác với Văn bản pháp quy' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Sửa bộ sưu tập' }));
    // The form replaces the dialog that waited for the read.
    const purpose = await screen.findByRole('textbox', { name: 'Mục đích sử dụng' });
    const dialog = screen.getByRole('dialog', { name: 'Sửa Văn bản pháp quy' });
    expect(purpose).toBeDisabled();
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Tên' }), {
      target: { value: 'Văn bản pháp luật' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    expect(await screen.findByText('Đã lưu bộ sưu tập Văn bản pháp luật.')).toBeInTheDocument();

    fireEvent.click(await screen.findByRole('button', { name: /Thao tác với Văn bản pháp/ }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Lưu trữ' }));
    const confirm = await screen.findByRole('alertdialog');
    fireEvent.click(within(confirm).getByRole('button', { name: 'Lưu trữ' }));
    expect(await screen.findByText('Văn bản pháp luật: đã lưu trữ.')).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Nạp tài liệu' })).not.toBeInTheDocument(),
    );

    fireEvent.click(await screen.findByRole('button', { name: /Thao tác với Văn bản pháp/ }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Mở lại' }));
    expect(await screen.findByText('Văn bản pháp luật: mở lại.')).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Nạp tài liệu' })).toBeInTheDocument();
  });

  it('says why a collection could not be archived when someone changed it first', async () => {
    server.use(
      http.patch('*/v1/collections/:id', () =>
        HttpResponse.json(
          { code: 'precondition_failed', title: 'Bộ sưu tập vừa được người khác sửa.' },
          { status: 412 },
        ),
      ),
    );
    routeId = 'col-regulation';
    wrap(<DocumentsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Thao tác với Văn bản pháp quy' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Lưu trữ' }));
    fireEvent.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Lưu trữ' }),
    );
    expect(await screen.findByText(/Không đổi được Văn bản pháp quy\./)).toBeInTheDocument();
    // The confirmation stays open to try again or cancel.
    expect(screen.getByRole('alertdialog')).toBeInTheDocument();
  });

  it('edits a document and removes the ones selected', async () => {
    wrap(<DocumentsPage />);
    await screen.findByText('Biểu phí dịch vụ thẻ Q4');
    fireEvent.click(screen.getByRole('button', { name: 'Thao tác với Biểu phí dịch vụ thẻ Q4' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Sửa thông tin' }));
    const dialog = await screen.findByRole('dialog', { name: 'Sửa thông tin tài liệu' });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Số hiệu' }), {
      target: { value: 'BP-04' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    expect(await screen.findByText('Đã lưu thông tin tài liệu.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('checkbox', { name: 'Chọn Biểu phí dịch vụ thẻ Q4' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Chọn Quy trình thẩm định cho vay v7' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xoá' }));
    const confirm = await screen.findByRole('alertdialog', { name: 'Xoá 2 tài liệu?' });
    fireEvent.click(within(confirm).getByRole('button', { name: 'Xoá' }));
    expect(await screen.findByText('Đã xoá 2 tài liệu.')).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByText('Biểu phí dịch vụ thẻ Q4')).not.toBeInTheDocument(),
    );
  });
});
describe('QualityQueuePage', () => {
  it('confirms a page and moves to the next one', async () => {
    wrap(<QualityQueuePage />);
    expect(
      await screen.findByRole('heading', { name: 'Biên bản họp HĐTD 05/10 · trang 4' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Hàng chờ chất lượng · 1/3')).toBeInTheDocument();
    expect(screen.getByText(/\[TÊN NGƯỜI\]/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Xác nhận và tiếp' }));
    expect(
      await screen.findByRole('heading', { name: 'Hợp đồng tín dụng LD2409-0187 · trang 3' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Hàng chờ chất lượng · 1/2')).toBeInTheDocument();
  });

  it('asks for a reason before dropping a page', async () => {
    wrap(<QualityQueuePage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Bỏ trang này' }));
    const dialog = await screen.findByRole('dialog', { name: 'Bỏ trang này?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Bỏ trang' }));
    expect(await within(dialog).findByText('Ghi lý do bỏ trang.')).toBeInTheDocument();
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Lý do' }), {
      target: { value: 'Trang trắng' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Bỏ trang' }));
    expect(await screen.findByText('Đã bỏ Biên bản họp HĐTD 05/10 · trang 4.')).toBeInTheDocument();
  });
});

describe('ValidityPage', () => {
  it('opens the document waiting for confirmation and confirms the supersession', async () => {
    wrap(<ValidityPage />);
    expect(
      await screen.findByRole('button', { name: 'QĐ 1120/2023 · quy trình tín dụng bán lẻ' }),
    ).toBeInTheDocument();
    expect(screen.getByText('QĐ 845/2026 ban hành, thay thế toàn bộ')).toBeInTheDocument();
    expect(screen.getByText('4 câu trả lời đã lưu trong phiên')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Xác nhận bị thay thế' }));
    expect(
      await screen.findByText('Đã xác nhận QĐ 1120/2023 · quy trình tín dụng bán lẻ bị thay thế.'),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Xác nhận bị thay thế' })).toBeNull(),
    );
    expect(screen.getByText('Đã xác nhận')).toBeInTheDocument();
  });
});

describe('ExtractionSchemaPage', () => {
  it('opens the draft schema and publishes it after confirming', async () => {
    wrap(<ExtractionSchemaPage />);
    expect(await screen.findByRole('heading', { name: 'Hồ sơ tín dụng · v2' })).toBeInTheDocument();
    expect(screen.getByText('credit_file_extracted')).toBeInTheDocument();
    expect(screen.getByText('repayment_schedule')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Xuất bản v2' }));
    const dialog = await screen.findByRole('alertdialog');
    expect(within(dialog).getByText('Xuất bản lược đồ v2?')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xuất bản' }));
    expect(await screen.findByText('Đã xuất bản Hồ sơ tín dụng · v2.')).toBeInTheDocument();
    expect(await screen.findByText('Đã xuất bản')).toBeInTheDocument();
  });

  it('runs a test on the sample', async () => {
    routeId = 'xs-credit-v2';
    wrap(<ExtractionSchemaPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Chạy thử trên 50 tệp' }));
    expect(
      await screen.findByText('Agent Tài liệu đang chạy thử v2 trên 50 tệp.'),
    ).toBeInTheDocument();
  });

  it('draws a schema as A2 sends it: no proposal, no target table, a sample the worker picks', async () => {
    routeId = 'xs-a2';
    server.use(
      http.get('*/v1/extraction-schemas/xs-a2', () =>
        HttpResponse.json({
          id: 'xs-a2',
          collection_id: 'col-unknown',
          version: 1,
          fields: [{ name: 'contract_no', type: 'text', required: true, pii: false }],
          target_dataset_id: null,
          join_key: null,
          sample_accuracy: null,
          status: 'draft',
          created_at: '2026-11-09T02:00:00Z',
          updated_at: '2026-11-09T02:00:00Z',
        }),
      ),
    );
    wrap(<ExtractionSchemaPage />);
    expect(await screen.findByRole('heading', { name: 'Bộ sưu tập · v1' })).toBeInTheDocument();
    expect(screen.getByText('contract_no', { selector: 'td' })).toBeInTheDocument();
    expect(screen.getByText(/chưa gắn bảng đích/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Chạy thử trên tệp mẫu' })).toBeInTheDocument();
  });
});

describe('DOC_ASK redirect', () => {
  it('sends the legacy document ask URL to Ask', () => {
    wrap(<RedirectToAsk />);
    expect(navigate).toHaveBeenCalledWith('analysis', 'ASK');
  });
});
