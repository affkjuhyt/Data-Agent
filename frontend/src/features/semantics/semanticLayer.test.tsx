/**
 * The semantic layer against the v1 mock: the entity model with a relationship waiting for
 * review, the glossary with an ambiguous term and an unknown phrase turned into a term, and
 * the context-layer evaluation.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import ContextEvalPage from './ContextEvalPage';
import EntityModelPage from './EntityModelPage';
import GlossaryPage from './GlossaryPage';

const navigate = vi.fn();
const held = vi.hoisted(() => ({ capabilities: new Set<string>() }));
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate, routeId: '' }) }));
vi.mock('../../components/shell/useCapabilities', () => ({
  useCapabilities: () => held.capabilities,
}));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  held.capabilities = new Set();
  server.resetHandlers(...createHandlers());
});
afterEach(() => navigate.mockReset());
afterAll(() => server.close());

const wrap = (ui: React.ReactNode) => render(<ToastProvider>{ui}</ToastProvider>);

describe('EntityModelPage', () => {
  it('shows the model with a pending relationship and switches the entity on the right', async () => {
    wrap(<EntityModelPage />);
    expect(await screen.findByRole('heading', { level: 2, name: 'Khoản vay' })).toBeInTheDocument();
    expect(screen.getByText('NPL_RATIO v4')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Chi nhánh/ }));
    expect(await screen.findByRole('heading', { level: 2, name: 'Chi nhánh' })).toBeInTheDocument();

    expect(screen.getByText('1 — n')).toBeInTheDocument();
    expect(screen.getByText('n — 1 · chờ duyệt')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Nhờ agent đề xuất quan hệ' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Thêm thực thể' })).toBeNull();
  });
});

describe('EntityModelPage actions', () => {
  it('entity search focuses a node', async () => {
    wrap(<EntityModelPage />);
    await screen.findByRole('heading', { level: 2, name: 'Khoản vay' });
    const search = screen.getByRole('searchbox', { name: 'Tìm thực thể' });
    fireEvent.change(search, { target: { value: 'chi nhánh' } });
    expect(screen.getByText(/^1 \/ \d+ thực thể$/)).toBeInTheDocument();
    fireEvent.keyDown(search, { key: 'Enter' });
    expect(await screen.findByRole('heading', { level: 2, name: 'Chi nhánh' })).toBeInTheDocument();
  });

  it('zooms the diagram', async () => {
    wrap(<EntityModelPage />);
    await screen.findByRole('heading', { level: 2, name: 'Khoản vay' });
    fireEvent.click(screen.getByRole('button', { name: 'Phóng to' }));
    expect(screen.getByText('125%')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Thu nhỏ' }));
    fireEvent.click(screen.getByRole('button', { name: 'Thu nhỏ' }));
    expect(screen.getByText('75%')).toBeInTheDocument();
  });

  it('panel lists measures', async () => {
    wrap(<EntityModelPage />);
    const measures = await screen.findByRole('list', { name: 'Measure' });
    expect(within(measures).getByText('Dư nợ')).toBeInTheDocument();
    expect(within(measures).getByText('balance · sum · semi · VND')).toBeInTheDocument();
    const dimensions = screen.getByRole('list', { name: 'Chiều' });
    expect(within(dimensions).getByText('as_of_date · thời gian')).toBeInTheDocument();
  });

  it('create relationship hidden without steward', async () => {
    wrap(<EntityModelPage />);
    await screen.findByRole('heading', { level: 2, name: 'Khoản vay' });
    expect(screen.queryByRole('button', { name: 'Tạo quan hệ' })).toBeNull();
    expect(screen.queryByText('Liên kết thực thể chờ quyết định')).toBeNull();
  });

  it('create relationship posts pending_review', async () => {
    held.capabilities = new Set(['steward']);
    wrap(<EntityModelPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo quan hệ' }));
    const dialog = await screen.findByRole('dialog', { name: 'Tạo quan hệ' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gửi chờ duyệt' }));
    expect(await within(dialog).findByText('Chọn thực thể ở hai đầu.')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Đến thực thể' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Khách hàng' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Bản số' }));
    fireEvent.click(await screen.findByRole('option', { name: '1 — 1' }));
    fireEvent.change(within(dialog).getByPlaceholderText('customer_id'), {
      target: { value: 'customer_id' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gửi chờ duyệt' }));
    expect(
      await within(dialog).findByText(/Mỗi cột nguồn ghép với một cột đích/),
    ).toBeInTheDocument();
    fireEvent.change(within(dialog).getByPlaceholderText('id'), { target: { value: 'id' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gửi chờ duyệt' }));
    expect(await screen.findByText('Đã khai báo quan hệ, đang chờ duyệt.')).toBeInTheDocument();
    expect(await screen.findByText('1 — 1 · chờ duyệt')).toBeInTheDocument();
  });

  it('decide an entity link', async () => {
    held.capabilities = new Set(['admin_data']);
    wrap(<EntityModelPage />);
    expect(await screen.findByText('Liên kết thực thể chờ quyết định')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Tạo quan hệ' })).toBeNull();
    expect(await screen.findByText('KH-0107')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Xác nhận KH-0042' }));
    expect(await screen.findByText('Đã xác nhận liên kết.')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText('KH-0042')).toBeNull());
    fireEvent.click(screen.getByRole('button', { name: 'Bác KH-0107' }));
    expect(await screen.findByText('Không có liên kết nào chờ quyết định.')).toBeInTheDocument();
  });
});

describe('GlossaryPage', () => {
  it('opens on the ambiguous term with its meanings, and turns an unknown phrase into a term', async () => {
    wrap(<GlossaryPage />);
    const panel = await screen.findByRole('complementary', { name: 'Thuật ngữ Miền Bắc' });
    expect(screen.queryByRole('button', { name: 'Nhập từ tài liệu' })).toBeNull();
    expect(within(panel).getByText('Mặc định')).toBeInTheDocument();
    expect(within(panel).getByText(/nếu Data Space là Mạng lưới → hỏi người/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Thêm “khách VIP”' }));
    expect(await screen.findByText('Đã thêm “Khách VIP” ở trạng thái nháp')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText('“khách VIP”')).not.toBeInTheDocument());
    expect(await screen.findByRole('button', { name: 'Khách VIP' })).toBeInTheDocument();
  });

  it('adds a term only with both fields', async () => {
    wrap(<GlossaryPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm thuật ngữ' }));
    const dialog = screen.getByRole('dialog', { name: 'Thêm thuật ngữ' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm' }));
    expect(await within(dialog).findByText(/Nhập thuật ngữ và nghĩa/)).toBeInTheDocument();
  });
});

describe('ContextEvalPage', () => {
  it('shows the runs and the misses, and leads to the glossary', async () => {
    wrap(<ContextEvalPage />);
    // The figure of the latest run is in its card and in its row.
    expect(await screen.findAllByText('108 / 120')).toHaveLength(2);
    expect(screen.queryByRole('button', { name: 'Thêm câu hỏi từ phản hồi 👎' })).toBeNull();
    expect(screen.getByRole('row', { name: /#56 · 02\/10 .* −2 Bị chặn/ })).toBeInTheDocument();
    expect(screen.getByText('Câu trả lời sai ở lượt #58')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Chạy lại toàn bộ' }));
    expect(await screen.findByText('Đang chạy lại toàn bộ bộ câu hỏi chuẩn')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('link', { name: 'Sửa từ điển nghiệp vụ' }));
    expect(navigate).toHaveBeenCalledWith('data', 'GLOSSARY');
  });
});
