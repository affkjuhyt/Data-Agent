/**
 * Trang tri thức against the v1 mock: the list (search, facets, open), the reader with filled
 * figures, the Markdown body and claims, and the write path: a new page, a new version carrying
 * the sources and claims forward, submit, certify and retire.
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

  it('creates a page with its first version and a source, and sends it for review', async () => {
    page();
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo trang' }));
    const dialog = await screen.findByRole('dialog', { name: 'Tạo trang tri thức' });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Tên trang' }), {
      target: { value: 'Lãi suất cho vay' },
    });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Nội dung' }), {
      target: { value: '## Định nghĩa\n\nLãi suất bình quân các khoản vay mới.' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu và gửi duyệt' }));
    expect(await within(dialog).findByText('Thêm ít nhất một nguồn.')).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole('button', { name: /Thêm nguồn/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'Trang: Tỷ lệ CASA' }));
    expect(within(dialog).getByRole('list', { name: 'Nguồn của trang' })).toHaveTextContent(
      'Tỷ lệ CASA',
    );
    fireEvent.click(within(dialog).getByRole('radio', { name: 'Xem trước' }));
    expect(within(dialog).getByText('Định nghĩa')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu và gửi duyệt' }));
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith('data', 'KNOWLEDGE', 'lai-suat-cho-vay'),
    );
    expect(await screen.findByText(/Đã lưu và gửi duyệt/)).toBeInTheDocument();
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
    fireEvent.change(body, { target: { value: '## Hồ sơ\n\nCập nhật tuần 42.' } });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Ghi chú thay đổi' }), {
      target: { value: 'Lãi suất tuần 42' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu nháp' }));
    expect(await screen.findByText('Đã lưu bản nháp.')).toBeInTheDocument();

    const draft = await (
      await fetch('http://localhost/v1/knowledge-page-versions/kpv-kp-bank-b-6')
    ).json();
    expect(draft.version.status).toBe('draft');
    expect(draft.claims).toHaveLength(1);
    expect(draft.claims[0].source_link_id).toBe(draft.sources[0].id);

    const notice = await screen.findByText(/Bản nháp v6 chưa gửi duyệt\./);
    expect(notice).toHaveTextContent('Ghi chú: Lãi suất tuần 42');
    fireEvent.click(screen.getByRole('button', { name: 'Gửi duyệt' }));
    expect(await screen.findByText(/Đã gửi duyệt v6/)).toBeInTheDocument();
    expect(await screen.findByText(/v6 đang chờ người sở hữu trang duyệt/)).toBeInTheDocument();
  });

  it('certifies a reviewed version, which the page then serves', async () => {
    routeId = 'kp-casa';
    page();
    expect(await screen.findByText(/v1 đã được duyệt\./)).toBeInTheDocument();
    expect(screen.getByText(/Chưa có phiên bản được chứng nhận/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Chứng nhận' }));
    expect(await screen.findByText(/Đã chứng nhận v1/)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText(/v1 đã được duyệt\./)).toBeNull());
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
