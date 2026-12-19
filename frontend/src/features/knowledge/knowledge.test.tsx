/**
 * Trang tri thức against the v1 mock: the list (search, facets, open), the reader with filled
 * figures, the Markdown body and claims, and the write path: a new page, a new version carrying
 * the sources and claims forward, writing and dropping claims, submit, certify and retire.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import KnowledgePageView from './KnowledgePageView';

const navigate = vi.fn();
let routeId = '';
let capabilities = new Set(['steward']);
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate, routeId }) }));
vi.mock('../../components/shell/useCapabilities', () => ({ useCapabilities: () => capabilities }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  routeId = '';
  capabilities = new Set(['steward']);
  server.resetHandlers(...createHandlers());
});
afterEach(() => {
  navigate.mockReset();
  window.history.replaceState(null, '', '/');
});
afterAll(() => server.close());

const page = () =>
  render(
    <ToastProvider>
      <KnowledgePageView />
    </ToastProvider>,
  );

describe('Trang tri thức, the list', () => {
  it('lists the pages with search and facets, and opens one', async () => {
    page();
    await screen.findByRole('row', { name: 'Mở Tỷ lệ CASA' });
    expect(screen.getByText(/Tìm thấy/)).toHaveTextContent('Tìm thấy 6 / 6 trang');
    fireEvent.change(screen.getByRole('textbox', { name: /Tìm/ }), { target: { value: 'casa' } });
    expect(screen.getByText(/Tìm thấy/)).toHaveTextContent('Tìm thấy 1 / 6 trang');
    fireEvent.change(screen.getByRole('textbox', { name: /Tìm/ }), { target: { value: '' } });
    const showFacets = screen.queryByRole('button', { name: 'Hiện bộ lọc' });
    if (showFacets) fireEvent.click(showFacets);
    fireEvent.click(screen.getByRole('checkbox', { name: /Thực thể/ }));
    expect(screen.getByText(/Tìm thấy/)).toHaveTextContent('Tìm thấy 2 / 6 trang, 1 bộ lọc');
    // Only a state that asks for doubt is a chip.
    expect(
      within(screen.getByRole('row', { name: 'Mở Ngân hàng K' })).getByText('Tạm mất chứng nhận'),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('row', { name: 'Mở Ngân hàng B' }));
    expect(navigate).toHaveBeenCalledWith('data', 'KNOWLEDGE', 'kp-bank-b');
  });

  it('creates a page that stays a draft while it has no claim', async () => {
    page();
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo trang' }));
    const dialog = await screen.findByRole('dialog', { name: 'Tạo trang tri thức' });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Tên trang' }), {
      target: { value: 'Lãi suất cho vay' },
    });
    const body = within(dialog).getByRole('textbox', { name: 'Nội dung' });
    // BR-162: a typed number is refused before it reaches the api.
    fireEvent.change(body, { target: { value: 'Lãi suất năm 2024.' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu nháp' }));
    expect(await within(dialog).findByText(/Không gõ số hay dấu/)).toBeInTheDocument();
    expect(within(dialog).getByText('Thêm ít nhất một nguồn.')).toBeInTheDocument();
    fireEvent.change(body, {
      target: { value: '## Định nghĩa\n\nLãi suất bình quân các khoản vay mới.' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: /Thêm nguồn/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'Trang: Tỷ lệ CASA' }));
    expect(within(dialog).getByRole('list', { name: 'Nguồn của trang' })).toHaveTextContent(
      'Tỷ lệ CASA',
    );
    fireEvent.click(within(dialog).getByRole('radio', { name: 'Xem trước' }));
    expect(within(dialog).getByText('Định nghĩa')).toBeInTheDocument();
    // BR-161: nothing to review without a claim.
    expect(within(dialog).getByRole('button', { name: 'Lưu và gửi duyệt' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu nháp' }));
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith(
        'data',
        'KNOWLEDGE',
        expect.stringMatching(/^lai-suat-cho-vay-[a-z0-9]{4}$/),
      ),
    );
    expect(await screen.findByText('Đã lưu bản nháp.')).toBeInTheDocument();
  });

  it('writes a claim on its source, cites it in the text and sends the page to review', async () => {
    page();
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo trang' }));
    const dialog = await screen.findByRole('dialog', { name: 'Tạo trang tri thức' });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Tên trang' }), {
      target: { value: 'Phí chuyển khoản' },
    });
    const body = within(dialog).getByRole('textbox', { name: 'Nội dung' });
    fireEvent.change(body, { target: { value: 'Biểu phí: ' } });
    fireEvent.click(within(dialog).getByRole('button', { name: /Thêm nguồn/ }));
    fireEvent.click(
      await screen.findByRole('option', { name: 'Tài liệu: Quy chế trích lập dự phòng nội bộ' }),
    );
    const statement = within(dialog).getByRole('textbox', { name: 'Câu khẳng định' });
    // BR-162 holds for a claim too.
    fireEvent.change(statement, { target: { value: 'Phí là 5 nghìn đồng.' } });
    fireEvent.click(within(dialog).getByRole('button', { name: /Nguồn của khẳng định/ }));
    fireEvent.click(
      await screen.findByRole('option', { name: 'Quy chế trích lập dự phòng nội bộ' }),
    );
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm khẳng định' }));
    expect(within(dialog).getByText(/Câu khẳng định không có số/)).toBeInTheDocument();
    fireEvent.change(statement, { target: { value: 'Chuyển khoản online miễn phí.' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm khẳng định' }));
    expect(within(dialog).getByRole('list', { name: 'Khẳng định của trang' })).toHaveTextContent(
      'Chuyển khoản online miễn phí.',
    );
    expect((body as HTMLTextAreaElement).value).toBe('Biểu phí: {{claim:c1}}');
    // The source a claim cites stays.
    expect(within(dialog).queryByRole('button', { name: /Bỏ nguồn/ })).toBeNull();
    // Review refuses a citation of a claim that is not written.
    fireEvent.change(body, { target: { value: 'Biểu phí: {{claim:c1}} {{claim:ghost}}' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu và gửi duyệt' }));
    expect(
      await within(dialog).findByText('Nội dung trích khẳng định không có: ghost.'),
    ).toBeInTheDocument();
    fireEvent.change(body, { target: { value: 'Biểu phí: {{claim:c1}}' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu và gửi duyệt' }));
    expect(
      await screen.findByText('Đã lưu và gửi duyệt. Người sở hữu trang duyệt ở mục Chờ bạn.'),
    ).toBeInTheDocument();
    const pageId = navigate.mock.calls.at(-1)?.[2] as string;
    const versions = await (
      await fetch(`http://localhost/v1/knowledge-pages/${pageId}/versions`)
    ).json();
    expect(versions.items[0].status).toBe('pending_review');
    const sent = await (
      await fetch(`http://localhost/v1/knowledge-page-versions/${versions.items[0].id}`)
    ).json();
    // A document is cited as the edition it is, with the hash of its file.
    expect(sent.sources[0].source_kind).toBe('document_version');
    expect(sent.sources[0].content_sha256).toMatch(/^[0-9a-f]{64}$/);
    expect(sent.sources[0].content_sha256).not.toBe('0'.repeat(64));
  });

  it('does not open the editor on a page whose draft is still open', async () => {
    await fetch('http://localhost/v1/knowledge-pages/kp-sbv-rate/versions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        body: 'Bản mới.',
        sources: [
          {
            source_key: 'a',
            source_kind: 'knowledge_page',
            source_ref: 'kp-casa',
            source_label: 'Tỷ lệ CASA',
          },
        ],
        claims: [],
      }),
    });
    page();
    fireEvent.click(
      await screen.findByRole('button', { name: 'Thao tác với Lãi suất điều hành NHNN' }),
    );
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Sửa trang' }));
    expect(
      await screen.findByText(
        'Trang đang có bản nháp v2. Gửi duyệt bản đó trước, rồi viết bản tiếp.',
      ),
    ).toBeInTheDocument();
  });

  it('offers no writing to someone without the steward capability', async () => {
    capabilities = new Set();
    page();
    await screen.findByRole('row', { name: 'Mở Tỷ lệ CASA' });
    expect(screen.queryByRole('button', { name: 'Tạo trang' })).toBeNull();
  });
});

describe('Trang tri thức, the reader', () => {
  it('shows the served version: filled figures, the body and its claims', async () => {
    routeId = 'kp-bank-b';
    page();
    expect(
      await screen.findByRole('heading', { level: 1, name: /Ngân hàng B/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'Thực thể. v5 chứng nhận 08/10/2026 bởi Lê Thu Hà. 3 khẳng định còn hiệu lực, 1 hết hiệu lực.',
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '4,90%/năm' })).toHaveClass('text-info');
    expect(screen.getByText('Hồ sơ')).toBeInTheDocument();
    // {{claim:…}} in the body reads as the claim's statement.
    expect(
      screen.getByText('Chuyển khoản liên ngân hàng online miễn phí.', { selector: 'li' }),
    ).toBeInTheDocument();
    expect(
      within(screen.getByRole('row', { name: /Sáp nhập/ })).getByText('Hết hạn'),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: /Phiên bản/ }));
    expect(await screen.findByText('Biểu phí tháng 10')).toBeInTheDocument();
    expect(screen.getByText('Đang phục vụ')).toBeInTheDocument();
  });

  it('edits into a new draft that keeps the cited source and its claim, then submits it', async () => {
    routeId = 'kp-bank-b';
    page();
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa trang' }));
    const body = await screen.findByRole('textbox', { name: 'Nội dung' });
    const dialog = screen.getByRole('dialog', { name: 'Sửa Ngân hàng B' });
    expect((body as HTMLTextAreaElement).value).toContain('## Hồ sơ');
    const sources = within(dialog).getByRole('list', { name: 'Nguồn của trang' });
    expect(sources).toHaveTextContent('Biểu phí 07/10/2026');
    expect(within(sources).getByText('có khẳng định dẫn')).toBeInTheDocument();
    expect(within(sources).queryByRole('button', { name: /Bỏ nguồn/ })).toBeNull();
    fireEvent.change(body, { target: { value: '## Hồ sơ\n\nCập nhật tuần này.' } });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Ghi chú thay đổi' }), {
      target: { value: 'Lãi suất tuần mới' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu nháp' }));
    expect(await screen.findByText('Đã lưu bản nháp.')).toBeInTheDocument();

    const draft = await (
      await fetch('http://localhost/v1/knowledge-page-versions/kpv-kp-bank-b-6')
    ).json();
    expect(draft.version.status).toBe('draft');
    expect(draft.claims).toHaveLength(1);
    expect(draft.claims[0].source_link_id).toBe(draft.sources[0].id);
    // The masked columns go with the source, so the new version's policy still masks them.
    expect(draft.sources[0].pii_column_refs).toEqual(['ws.khach_hang.so_cccd']);

    const notice = await screen.findByText(/Bản nháp v6 chưa gửi duyệt\./);
    expect(notice).toHaveTextContent('Ghi chú: Lãi suất tuần mới');
    // One open version per page: the next edit waits.
    expect(screen.getByRole('button', { name: 'Sửa trang' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Gửi duyệt' }));
    expect(await screen.findByText(/Đã gửi duyệt v6/)).toBeInTheDocument();
    expect(await screen.findByText(/v6 đang chờ người sở hữu trang duyệt/)).toBeInTheDocument();
  });

  it('drops a carried claim with its citation, which frees its source', async () => {
    routeId = 'kp-bank-b';
    page();
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa trang' }));
    const body = await screen.findByRole('textbox', { name: 'Nội dung' });
    const dialog = screen.getByRole('dialog', { name: 'Sửa Ngân hàng B' });
    expect((body as HTMLTextAreaElement).value).toContain('{{claim:phi_chuyen_khoan}}');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Bỏ khẳng định phi_chuyen_khoan' }));
    expect((body as HTMLTextAreaElement).value).not.toContain('{{claim:');
    expect(within(dialog).getByRole('button', { name: /Bỏ nguồn/ })).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Lưu và gửi duyệt' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });

  it('certifies the reviewed version the page already serves', async () => {
    routeId = 'kp-casa';
    page();
    expect(await screen.findByText(/v1 đang phục vụ, chưa chứng nhận\./)).toBeInTheDocument();
    expect(screen.getByText(/^Chỉ số\. v1 đang phục vụ\./)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Chứng nhận' }));
    expect(await screen.findByText(/Đã chứng nhận v1/)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText(/chưa chứng nhận\./)).toBeNull());
    expect(await screen.findByText(/^Chỉ số\. v1 chứng nhận/)).toBeInTheDocument();
  });

  it('retires a page after asking why', async () => {
    routeId = 'kp-fees';
    page();
    fireEvent.click(
      await screen.findByRole('button', { name: 'Thao tác khác với Biểu phí dịch vụ ngân hàng' }),
    );
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Ngừng trang' }));
    const confirm = await screen.findByRole('alertdialog');
    fireEvent.click(within(confirm).getByRole('button', { name: 'Ngừng trang' }));
    expect(await within(confirm).findByText('Ghi lý do ngừng trang.')).toBeInTheDocument();
    fireEvent.change(within(confirm).getByRole('textbox', { name: 'Lý do ngừng' }), {
      target: { value: 'Gộp vào trang Ngân hàng B' },
    });
    fireEvent.click(within(confirm).getByRole('button', { name: 'Ngừng trang' }));
    expect(
      await screen.findByText('Đã ngừng trang Biểu phí dịch vụ ngân hàng.'),
    ).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Sửa trang' })).toBeNull());
  });
});
