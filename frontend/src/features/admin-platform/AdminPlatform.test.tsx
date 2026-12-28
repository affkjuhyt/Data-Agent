/**
 * The platform admin and personal settings screens against their v1 mock: what each shows,
 * the actions that change state (rollback, add model, add integration, save notifications)
 * and where each link goes.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import type { ReactElement } from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import AgentOperationsPage from './AgentOperationsPage';
import ChannelRulesPage from './ChannelRulesPage';
import IntegrationsPage from './IntegrationsPage';
import ModelsPage from './ModelsPage';
import MonitoringPage from './MonitoringPage';
import NotificationsPage from './NotificationsPage';
import ProfilePage from './ProfilePage';
import ShortcutsPage from './ShortcutsPage';

const navigate = vi.fn();
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate }) }));
// The routing audit is compliance's (/v1/admin/model-route-decisions); an org admin lacks it.
let capabilities = ['admin', 'compliance'];
vi.mock('../../lib/AuthProvider', () => ({ useAuth: () => ({ me: { capabilities } }) }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.use(...createHandlers()));
afterEach(() => {
  server.resetHandlers();
  server.events.removeAllListeners();
  navigate.mockReset();
  capabilities = ['admin', 'compliance'];
});
afterAll(() => server.close());

const renderPage = (page: ReactElement) => render(<ToastProvider>{page}</ToastProvider>);

describe('MonitoringPage', () => {
  it('shows KPIs, services, models and open alerts; "Xem nhật ký" opens Kiểm toán', async () => {
    renderPage(<MonitoringPage />);
    expect(await screen.findByText('15 / 16')).toBeInTheDocument();
    expect(screen.getByText('Ingestion khởi động lại 07:42')).toBeInTheDocument();
    expect(screen.getByText('6,8 giây')).toBeInTheDocument();
    expect(screen.getByText('mục tiêu ≤ 8 giây')).toBeInTheDocument();
    expect(screen.getByText('▲ 0,1 điểm')).toBeInTheDocument();
    const query = screen.getByText('Query engine').closest('tr')!;
    expect(within(query).getByText('Chậm')).toBeInTheDocument();
    expect(within(query).getByText('4,9 s')).toBeInTheDocument();
    expect(screen.getByText('18,2 triệu')).toBeInTheDocument();
    expect(screen.getByText('12 trang')).toBeInTheDocument();
    expect(screen.getByText('Dung lượng MinIO')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('link', { name: 'Xem nhật ký' }));
    expect(navigate).toHaveBeenCalledWith('admin', 'AUDIT');
  });
});

describe('AgentOperationsPage', () => {
  it('shows the roll-up for 7 days and sends each issue to the place that fixes it', async () => {
    renderPage(<AgentOperationsPage />);
    expect(await screen.findByText('286')).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: '7 ngày' })).toBeChecked();
    expect(screen.getByText('94,1%')).toBeInTheDocument();
    // The api does not measure how fast people answer: the KPI says nothing rather than a guess.
    expect(screen.queryByText(/trung vị phản hồi/)).toBeNull();
    expect(screen.getByText('9 · 3,1%')).toBeInTheDocument();
    expect(screen.getByText('4,2 tr')).toBeInTheDocument();
    expect(screen.getByText('2 ph 10 s')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Xem trace' }));
    expect(navigate).toHaveBeenCalledWith('agents', 'RUN', 'run-dq-0210');
    fireEvent.click(screen.getByRole('button', { name: 'So sánh 2 cấu hình' }));
    expect(navigate).toHaveBeenCalledWith('agents', 'EVALUATE', 'agent-report');

    fireEvent.click(screen.getByRole('radio', { name: '30 ngày' }));
    await waitFor(() => expect(screen.getByRole('radio', { name: '30 ngày' })).toBeChecked());
  });
});

describe('ModelsPage', () => {
  it('lists the model per task, offering no change of model the api answers 501', async () => {
    renderPage(<ModelsPage />);
    fireEvent.click(screen.getByRole('tab', { name: 'Mô hình theo tác vụ' }));
    expect(await screen.findByText('Qwen3-72B · GPU cụm A')).toBeInTheDocument();
    expect(screen.getByText('4,1 giây')).toBeInTheDocument();
    // One health check is one reading per card: the panel draws no curve over the day.
    expect(await screen.findByText(/Trung bình 70% trên 4 card/)).toBeInTheDocument();
    expect(screen.getByText('gpu-a · GPU 0')).toBeInTheDocument();
    expect(screen.queryByText(/Cao điểm/)).toBeNull();
    // PUT /v1/admin/models/{task} is refused until serving reads model_config (admin_models.py).
    expect(screen.queryByRole('button', { name: 'Thao tác với Soạn báo cáo' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Thêm mô hình' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });

  it('starts the eval run', async () => {
    renderPage(<ModelsPage />);
    fireEvent.click(screen.getByRole('tab', { name: 'Mô hình theo tác vụ' }));
    await screen.findByText('Sinh SQL');
    fireEvent.click(screen.getByRole('button', { name: 'Chạy bộ đánh giá' }));
    expect(
      await screen.findByText('Đã bắt đầu chạy bộ đánh giá cho mọi tác vụ.'),
    ).toBeInTheDocument();
  });
});

describe('ModelsPage tabs', () => {
  it('shows the AI policy on its own tab and saves a changed limit', async () => {
    renderPage(<ModelsPage />);
    fireEvent.click(screen.getByRole('tab', { name: 'Chính sách AI' }));
    const cost = await screen.findByRole('textbox', { name: 'Chi phí tối đa mỗi lượt chạy agent' });
    expect(cost).toHaveValue('50000');
    expect(screen.getByRole('textbox', { name: 'Bộ lọc đầu vào' })).toHaveValue(
      'Chặn yêu cầu lấy dữ liệu cá nhân hàng loạt',
    );
    expect(screen.queryByText('Tải GPU hiện tại')).toBeNull();
    expect(screen.getByRole('button', { name: 'Lưu chính sách' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );

    fireEvent.change(cost, { target: { value: 'abc' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu chính sách' }));
    expect(await screen.findByText(/Nhập một số từ 0 trở lên/)).toBeInTheDocument();

    fireEvent.change(cost, { target: { value: '80000' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu chính sách' }));
    expect(await screen.findByText('Đã lưu chính sách AI.')).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Lưu chính sách' })).toHaveAttribute(
        'aria-disabled',
        'true',
      ),
    );
    expect(screen.getByRole('textbox', { name: 'Chi phí tối đa mỗi lượt chạy agent' })).toHaveValue(
      '80000',
    );
  });

  it('lists providers with AC06 status and cost, and calls one to test it', async () => {
    renderPage(<ModelsPage />);
    expect(
      await screen.findByRole('tab', { name: 'Nhật ký định tuyến · 412' }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: 'Provider' }));
    expect(await screen.findByText('Provider · 3')).toBeInTheDocument();
    const a = screen.getByText('Nhà cung cấp A (API)').closest('tr')!;
    expect(within(a).getByText('Có cam kết')).toBeInTheDocument();
    expect(within(a).getByText('18,4 / 30 triệu đ')).toBeInTheDocument();
    expect(within(a).getByText('61% ngân sách tháng 10')).toBeInTheDocument();
    const b = screen.getByText('Nhà cung cấp B (API)').closest('tr')!;
    expect(within(b).getByText('Chờ duyệt AC06')).toBeInTheDocument();
    expect(within(b).getByText('chưa phát sinh')).toBeInTheDocument();
    expect(await screen.findByText('Nhật ký định tuyến · tuần 41')).toBeInTheDocument();
    expect(screen.getByText('9.860')).toBeInTheDocument();
    expect(screen.getByText('Có dữ liệu nhãn Nội bộ')).toBeInTheDocument();

    fireEvent.click(within(a).getByRole('button', { name: 'Gọi thử Nhà cung cấp A (API)' }));
    expect(await screen.findByText('Nhà cung cấp A (API) trả lời sau 1,3 s.')).toBeInTheDocument();
    fireEvent.click(within(b).getByRole('button', { name: 'Gọi thử Nhà cung cấp B (API)' }));
    expect(await screen.findByText(/Nhà cung cấp B \(API\) không trả lời/)).toBeInTheDocument();
  });

  it('turns frontier off and back on, each after a confirm', async () => {
    renderPage(<ModelsPage />);
    fireEvent.click(screen.getByRole('tab', { name: 'Provider' }));
    const toggle = await screen.findByRole('switch', { name: 'Cho phép frontier trong tổ chức' });
    expect(toggle).toBeChecked();
    expect(screen.getByText('Đang bật')).toBeInTheDocument();

    fireEvent.click(toggle);
    let dialog = screen.getByRole('alertdialog', { name: 'Tắt frontier trong tổ chức?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tắt frontier' }));
    expect(await screen.findByText('Đang tắt')).toBeInTheDocument();
    expect(
      screen.getByRole('switch', { name: 'Cho phép frontier trong tổ chức' }),
    ).not.toBeChecked();

    fireEvent.click(screen.getByRole('switch', { name: 'Cho phép frontier trong tổ chức' }));
    dialog = screen.getByRole('alertdialog', { name: 'Cho phép frontier trong tổ chức?' });
    expect(within(dialog).getByText(/Nhà cung cấp A \(API\)/)).toBeInTheDocument();
    expect(within(dialog).queryByText(/Nhà cung cấp B/)).toBeNull();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Bật frontier' }));
    expect(await screen.findByText('Đang bật')).toBeInTheDocument();
  });

  it('adds a frontier provider from a preset with a pasted key, which waits for AC06', async () => {
    const created: Record<string, unknown>[] = [];
    server.events.on('request:start', async ({ request }) => {
      if (request.method === 'POST' && request.url.endsWith('/v1/admin/model-providers'))
        created.push((await request.clone().json()) as Record<string, unknown>);
    });
    renderPage(<ModelsPage />);
    fireEvent.click(screen.getByRole('tab', { name: 'Provider' }));
    await screen.findByText('Provider · 3');
    fireEvent.click(screen.getByRole('button', { name: 'Thêm provider' }));
    const dialog = screen.getByRole('dialog', { name: 'Thêm provider' });
    const submit = within(dialog).getByRole('button', { name: 'Thêm provider' });
    expect(submit).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(await within(dialog).findByRole('button', { name: /Hãng/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'Anthropic (Claude)' }));
    expect(within(dialog).getByLabelText('Endpoint')).toHaveValue('https://api.anthropic.com/v1');
    expect(within(dialog).getByLabelText('Model mặc định')).toHaveValue('claude-opus-5-5');
    expect(within(dialog).getByLabelText('Vùng dữ liệu')).toHaveValue('Hoa Kỳ');
    expect(within(dialog).getByRole('link', { name: 'console.anthropic.com' })).toBeInTheDocument();
    // A frontier provider needs its key and a budget before it can be added.
    fireEvent.change(within(dialog).getByLabelText('Ngân sách tháng (triệu đ)'), {
      target: { value: '5' },
    });
    expect(submit).toHaveAttribute('aria-disabled', 'true');
    const key = within(dialog).getByLabelText('Khoá API');
    expect(key).toHaveAttribute('type', 'password');
    fireEvent.change(key, { target: { value: 'sk-ant-test' } });
    fireEvent.click(submit);
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(
      await screen.findByText(
        'Đã thêm Anthropic (Claude); chỉ được định tuyến sau khi AC06 duyệt.',
      ),
    ).toBeInTheDocument();
    expect(await screen.findByText('Provider · 4')).toBeInTheDocument();
    expect(created[0]).toMatchObject({
      api_style: 'anthropic_messages',
      api_key: 'sk-ant-test',
      kind: 'frontier',
    });
    const row = screen.getByText('Anthropic (Claude)').closest('tr')!;
    expect(within(row).getByText('0 / 5 triệu đ')).toBeInTheDocument();
    expect(within(row).queryByText('sk-ant-test')).toBeNull();
  });

  it('drops a pasted key when the vendor or the endpoint host changes', async () => {
    renderPage(<ModelsPage />);
    fireEvent.click(screen.getByRole('tab', { name: 'Provider' }));
    await screen.findByText('Provider · 3');
    fireEvent.click(screen.getByRole('button', { name: 'Thêm provider' }));
    const dialog = screen.getByRole('dialog', { name: 'Thêm provider' });
    fireEvent.click(await within(dialog).findByRole('button', { name: /Hãng/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'Anthropic (Claude)' }));
    const key = () => within(dialog).getByLabelText('Khoá API');
    fireEvent.change(key(), { target: { value: 'sk-ant-test' } });
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /zero retention/ }));
    // The path may change; the host may not, with the key still in the field.
    fireEvent.change(within(dialog).getByLabelText('Endpoint'), {
      target: { value: 'https://api.anthropic.com/v2' },
    });
    expect(key()).toHaveValue('sk-ant-test');
    fireEvent.change(within(dialog).getByLabelText('Endpoint'), {
      target: { value: 'https://attacker.example/v1' },
    });
    expect(key()).toHaveValue('');
    expect(within(dialog).getByText(/khoá vừa dán đã được xoá/)).toBeInTheDocument();

    fireEvent.change(key(), { target: { value: 'sk-ant-test' } });
    fireEvent.click(within(dialog).getByRole('button', { name: /Hãng/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'Ollama tại chỗ · tại chỗ' }));
    expect(within(dialog).getByLabelText(/Khoá API/)).toHaveValue('');
    fireEvent.click(within(dialog).getByRole('button', { name: /Hãng/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'Anthropic (Claude)' }));
    expect(within(dialog).getByRole('checkbox', { name: /zero retention/ })).not.toBeChecked();
  });

  it('neither offers nor loads the routing audit without compliance', async () => {
    capabilities = ['admin'];
    const routed: string[] = [];
    server.use(
      http.get('*/v1/admin/model-route-decisions', ({ request }) => {
        routed.push(request.url);
        return undefined;
      }),
    );
    renderPage(<ModelsPage />);
    expect(await screen.findByRole('tab', { name: 'Provider' })).toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: /Nhật ký định tuyến/ })).toBeNull();
    fireEvent.click(screen.getByRole('tab', { name: 'Provider' }));
    expect(await screen.findByText('Provider · 3')).toBeInTheDocument();
    expect(screen.queryByText(/Nhật ký định tuyến/)).toBeNull();
    expect(routed).toEqual([]);
  });

  it('shows the whole week on the routing log tab', async () => {
    renderPage(<ModelsPage />);
    fireEvent.click(screen.getByRole('tab', { name: /Nhật ký định tuyến/ }));
    // The audit keeps the task and the caller's kind, not the question nor who asked.
    expect((await screen.findAllByText('Viết câu trả lời, soạn báo cáo')).length).toBeGreaterThan(
      0,
    );
    expect(screen.getAllByText('Câu hỏi').length).toBeGreaterThan(0);
    expect(screen.getByRole('columnheader', { name: 'Nguồn gọi' })).toBeInTheDocument();
    expect(screen.getByText('09/10 09:42')).toBeInTheDocument();
    expect(screen.getAllByRole('row')).toHaveLength(9);
  });
});

describe('ModelsPage roles', () => {
  it('opens on the roles, showing the local model LiteLLM serves for each', async () => {
    renderPage(<ModelsPage />);
    expect(await screen.findByText('Vai trò của agent · 3')).toBeInTheDocument();
    expect(screen.getByText('Mô hình tại chỗ · 1')).toBeInTheDocument();
    expect(
      screen.getByText('Phục vụ: Lập kế hoạch, Viết câu trả lời, Viết SQL'),
    ).toBeInTheDocument();
    const sql = screen.getByText('Viết SQL').closest('tr')!;
    expect(within(sql).getByText('Chỉ tại chỗ')).toBeInTheDocument();
    expect(within(sql).getByText('Mặc định tại chỗ')).toBeInTheDocument();
    expect(within(sql).queryByRole('button', { name: 'Về tại chỗ' })).toBeNull();
  });

  it('points a role at a frontier model only once the exposure is accepted, then reverts it', async () => {
    const assigned: Record<string, unknown>[] = [];
    server.events.on('request:start', async ({ request }) => {
      if (request.method === 'PUT' && request.url.includes('/v1/admin/model-roles/'))
        assigned.push((await request.clone().json()) as Record<string, unknown>);
    });
    renderPage(<ModelsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Đổi model cho Viết câu trả lời' }));
    const dialog = await screen.findByRole('dialog', { name: 'Đổi model · Viết câu trả lời' });
    fireEvent.click(await within(dialog).findByRole('button', { name: /Provider/ }));
    // Only enabled providers are offered: B still waits for AC06.
    expect(screen.queryByRole('option', { name: /Nhà cung cấp B/ })).toBeNull();
    fireEvent.click(
      await screen.findByRole('option', { name: 'Nhà cung cấp A (API) · bên ngoài' }),
    );
    expect(within(dialog).getByLabelText('Model')).toHaveValue('Mô hình frontier A');
    expect(within(dialog).getByText(/toàn bộ ngữ cảnh đó/)).toBeInTheDocument();
    const apply = within(dialog).getByRole('button', { name: 'Áp dụng' });
    expect(apply).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /Cho phép tác vụ/ }));
    expect(apply).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /chấp nhận/ }));
    fireEvent.click(apply);
    expect(
      await screen.findByText(
        '“Viết câu trả lời” đang chạy trên Nhà cung cấp A (API) · Mô hình frontier A.',
      ),
    ).toBeInTheDocument();
    expect(assigned).toEqual([
      expect.objectContaining({ model_name: 'Mô hình frontier A', accept_data_exposure: true }),
    ]);
    const row = screen.getByText('Viết câu trả lời').closest('tr')!;
    expect(await within(row).findByText('Model bên ngoài')).toBeInTheDocument();

    fireEvent.click(within(row).getByRole('button', { name: 'Về tại chỗ' }));
    const confirm = screen.getByRole('alertdialog', {
      name: 'Đưa “Viết câu trả lời” về mô hình tại chỗ?',
    });
    fireEvent.click(within(confirm).getByRole('button', { name: 'Về tại chỗ' }));
    expect(
      await screen.findByText('“Viết câu trả lời” đã về mô hình tại chỗ.'),
    ).toBeInTheDocument();
    expect(await within(row).findByText('Mặc định tại chỗ')).toBeInTheDocument();
  });

  it('names the host, and asks again for consent when the model changes', async () => {
    renderPage(<ModelsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Đổi model cho Viết câu trả lời' }));
    const dialog = await screen.findByRole('dialog', { name: 'Đổi model · Viết câu trả lời' });
    fireEvent.click(await within(dialog).findByRole('button', { name: /Provider/ }));
    fireEvent.click(
      await screen.findByRole('option', { name: 'Nhà cung cấp A (API) · bên ngoài' }),
    );
    expect(within(dialog).getAllByText(/api\.nha-cung-cap-a\.example/).length).toBeGreaterThan(0);
    const apply = within(dialog).getByRole('button', { name: 'Áp dụng' });
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /Cho phép tác vụ/ }));
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /chấp nhận/ }));
    expect(apply).not.toHaveAttribute('aria-disabled', 'true');
    fireEvent.change(within(dialog).getByLabelText('Model'), {
      target: { value: 'Mô hình frontier A-mini' },
    });
    expect(within(dialog).getByRole('checkbox', { name: /chấp nhận/ })).not.toBeChecked();
    expect(apply).toHaveAttribute('aria-disabled', 'true');
  });

  it('turns frontier on for the organisation only when said so, at the version it read', async () => {
    const written: Record<string, unknown>[] = [];
    server.events.on('request:start', async ({ request }) => {
      if (request.method === 'PUT' && request.url.endsWith('/ai-settings/frontier_routing'))
        written.push((await request.clone().json()) as Record<string, unknown>);
    });
    server.use(
      http.get('*/v1/admin/ai-settings', () =>
        HttpResponse.json([
          {
            key: 'frontier_routing',
            version: 4,
            value: { enabled: false, tasks: ['planning'], data_space_ids: [] },
          },
        ]),
      ),
    );
    renderPage(<ModelsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Đổi model cho Viết câu trả lời' }));
    const dialog = await screen.findByRole('dialog', { name: 'Đổi model · Viết câu trả lời' });
    fireEvent.click(await within(dialog).findByRole('button', { name: /Provider/ }));
    fireEvent.click(
      await screen.findByRole('option', { name: 'Nhà cung cấp A (API) · bên ngoài' }),
    );
    const allow = within(dialog).getByRole('checkbox', {
      name: /Bật model bên ngoài cho cả tổ chức/,
    });
    expect(allow).toHaveAccessibleName(/Lập kế hoạch/);
    fireEvent.click(allow);
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /chấp nhận/ }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Áp dụng' }));
    await waitFor(() => expect(written).toHaveLength(1));
    expect(written[0]).toMatchObject({
      expected_version: 4,
      value: { enabled: true, tasks: ['planning', 'answer_writing'] },
    });
  });

  it('writes no policy read before another admin changed it', async () => {
    let reads = 0;
    const written: string[] = [];
    server.events.on('request:start', ({ request }) => {
      if (request.method === 'PUT') written.push(request.url);
    });
    server.use(
      http.get('*/v1/admin/ai-settings', () => {
        reads += 1;
        return HttpResponse.json([
          {
            key: 'frontier_routing',
            version: reads === 1 ? 4 : 5,
            value: { enabled: false, tasks: [], data_space_ids: [] },
          },
        ]);
      }),
    );
    renderPage(<ModelsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Đổi model cho Viết câu trả lời' }));
    const dialog = await screen.findByRole('dialog', { name: 'Đổi model · Viết câu trả lời' });
    fireEvent.click(await within(dialog).findByRole('button', { name: /Provider/ }));
    fireEvent.click(
      await screen.findByRole('option', { name: 'Nhà cung cấp A (API) · bên ngoài' }),
    );
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /Bật model bên ngoài/ }));
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /chấp nhận/ }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Áp dụng' }));
    expect(await within(dialog).findByText(/vừa được người khác đổi/)).toBeInTheDocument();
    expect(written).toEqual([]);
  });

  it('says why roles cannot be assigned, and still lets an assignment go back', async () => {
    server.use(
      http.get('*/v1/admin/model-roles', () =>
        HttpResponse.json({
          gateway: 'ok',
          gateway_error: null,
          can_assign: false,
          assign_blocked_reason: 'Cài đặt này phục vụ nhiều tổ chức.',
          roles: [
            {
              role: 'responder',
              label: 'Viết câu trả lời',
              description: 'Vai trò viết câu trả lời.',
              task: 'answer_writing',
              local_only: false,
              fixed_reason: null,
              served_externally: true,
              serving: null,
              local: null,
              assignment: {
                provider_id: 'prov-a',
                provider_name: 'Nhà cung cấp A (API)',
                provider_kind: 'frontier',
                model_name: 'Mô hình frontier A',
                assigned_by: null,
                assigned_at: '2026-10-01T09:00:00+07:00',
              },
              drift: true,
            },
          ],
        }),
      ),
    );
    renderPage(<ModelsPage />);
    expect(await screen.findByText('Cài đặt này phục vụ nhiều tổ chức.')).toBeInTheDocument();
    const row = screen.getByText('Viết câu trả lời').closest('tr')!;
    expect(
      within(row).getByRole('button', { name: 'Đổi model cho Viết câu trả lời' }),
    ).toHaveAttribute('aria-disabled', 'true');
    expect(within(row).getByRole('button', { name: 'Về tại chỗ' })).not.toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });

  it('offers only on-site providers to a local-only role', async () => {
    renderPage(<ModelsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Đổi model cho Viết SQL' }));
    const dialog = await screen.findByRole('dialog', { name: 'Đổi model · Viết SQL' });
    fireEvent.click(await within(dialog).findByRole('button', { name: /Provider/ }));
    expect(
      await screen.findByRole('option', { name: 'vLLM tại chỗ · tại chỗ' }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: /Nhà cung cấp A/ })).toBeNull();
  });
});

describe('IntegrationsPage', () => {
  it('lists clients, shows the usage of the selected one and registers a new one', async () => {
    renderPage(<IntegrationsPage />);
    expect(await screen.findByText('Copilot nội bộ')).toBeInTheDocument();
    expect(screen.getByText('MCP · Ngô Thanh Bình')).toBeInTheDocument();
    // The list's own calls_24h, not a 7-day figure only a mock sent.
    expect(screen.getByRole('columnheader', { name: 'Lượt gọi 24 giờ' })).toBeInTheDocument();
    expect(screen.getByText('1.780')).toBeInTheDocument();
    expect(screen.getByText('Sắp hết hạn')).toBeInTheDocument();
    expect(
      await screen.findByText('ask_question 71% · get_metric_definition 24%'),
    ).toBeInTheDocument();
    expect(screen.getByText('5.000 lượt/ngày · hôm nay đã dùng 41%')).toBeInTheDocument();
    expect(screen.getByText('52 lượt · người dùng không có quyền dữ liệu')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Excel add-in/ }));
    expect(await screen.findByText('Excel add-in · 7 ngày')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Đăng ký client' }));
    const dialog = screen.getByRole('dialog', { name: 'Thêm tích hợp' });
    fireEvent.change(within(dialog).getByLabelText('Tên'), { target: { value: 'Ticket MCP' } });
    for (const field of ['Người phụ trách', 'Data Space']) {
      fireEvent.click(await within(dialog).findByRole('button', { name: field }));
      fireEvent.click((await screen.findAllByRole('option'))[0]);
    }
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'ask_question' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cấp client' }));
    const secret = await screen.findByRole('dialog', { name: 'Đã cấp Ticket MCP' });
    expect(within(secret).getByDisplayValue('da_sk_live_9f3c1b7e2a')).toBeInTheDocument();
    fireEvent.click(within(secret).getByRole('button', { name: 'Đã chép, đóng' }));
    expect(await screen.findByText('Ticket MCP · 7 ngày')).toBeInTheDocument();
    expect(screen.getByText('Chờ người phụ trách')).toBeInTheDocument();
  });

  it('shows a rotated secret once and revokes with a reason', async () => {
    renderPage(<IntegrationsPage />);
    expect(await screen.findByText('Copilot nội bộ · 7 ngày')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Xoay bí mật' }));
    const secret = await screen.findByRole('dialog', { name: 'Bí mật mới của Copilot nội bộ' });
    expect(within(secret).getByDisplayValue('da_sk_live_rotated_51d0')).toBeInTheDocument();
    fireEvent.click(within(secret).getByRole('button', { name: 'Đã chép, đóng' }));

    fireEvent.click(screen.getByRole('button', { name: 'Thu hồi' }));
    const revoke = screen.getByRole('dialog', { name: 'Thu hồi Copilot nội bộ?' });
    fireEvent.change(within(revoke).getByLabelText('Lý do'), { target: { value: 'Lộ bí mật' } });
    fireEvent.click(within(revoke).getByRole('button', { name: 'Thu hồi' }));
    expect(await screen.findByText('Đã thu hồi Copilot nội bộ.')).toBeInTheDocument();
  });
});

describe('NotificationsPage', () => {
  it('keeps the locked cell on, and saves a changed choice', async () => {
    renderPage(<NotificationsPage />);
    const locked = await screen.findByRole('checkbox', {
      name: 'Agent cần tôi quyết định · Trong ứng dụng (luôn bật)',
    });
    expect(locked).toBeDisabled();
    expect(locked).toBeChecked();
    const save = screen.getByRole('button', { name: 'Lưu' });
    expect(save).toHaveAttribute('aria-disabled', 'true');

    const zalo = screen.getByRole('checkbox', { name: 'Agent cần tôi quyết định · Zalo' });
    expect(zalo).not.toBeChecked();
    fireEvent.click(zalo);
    expect(zalo).toBeChecked();
    expect(save).not.toHaveAttribute('aria-disabled');
    fireEvent.click(save);
    expect(await screen.findByText('Đã lưu cách nhận thông báo.')).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Lưu' })).toHaveAttribute('aria-disabled', 'true'),
    );

    fireEvent.click(screen.getByRole('button', { name: 'Gửi thử' }));
    expect(
      await screen.findByText('Đã gửi thông báo thử tới Trong ứng dụng, Teams, Email.'),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'quy tắc kênh' }));
    expect(navigate).toHaveBeenCalledWith('account', 'CHANNEL_RULES');
  });
});

describe('MyClients on Hồ sơ', () => {
  it('agrees to a client granted in my name, with If-Match as listed', async () => {
    let ifMatch: string | null = null;
    server.use(
      http.post(/\/v1\/me\/clients\/[^/:]+:confirm$/, ({ request }) => {
        ifMatch = request.headers.get('If-Match');
        return undefined;
      }),
    );
    renderPage(<ProfilePage />);
    const row = (await screen.findByText('Power BI phòng Rủi ro')).closest('li')!;
    expect(within(row).getByText('Chờ bạn đồng ý')).toBeInTheDocument();
    fireEvent.click(within(row).getByRole('button', { name: 'Đồng ý' }));
    expect(
      await screen.findByText('Power BI phòng Rủi ro gọi được Data Agent bằng quyền của bạn.'),
    ).toBeInTheDocument();
    expect(ifMatch).toBe('"2026-10-12T03:15:00.123456Z"');
    await waitFor(() => expect(within(row).getByText('Hoạt động')).toBeInTheDocument());
    expect(within(row).queryByRole('button', { name: 'Đồng ý' })).not.toBeInTheDocument();
  });

  it('asks to look again when an admin changed the client since it was listed', async () => {
    server.use(
      http.post(/\/v1\/me\/clients\/[^/:]+:confirm$/, () =>
        HttpResponse.json(
          { code: 'precondition_failed', detail: 'If-Match must be the ETag.' },
          { status: 412 },
        ),
      ),
    );
    renderPage(<ProfilePage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Đồng ý' }));
    expect(
      await screen.findByText(
        'Power BI phòng Rủi ro vừa được quản trị viên sửa. Xem lại rồi đồng ý.',
      ),
    ).toBeInTheDocument();
  });
});

describe('settings and channel rules', () => {
  it('shows the profile from the directory', async () => {
    renderPage(<ProfilePage />);
    expect(await screen.findByText('Đỗ Hải Yến')).toBeInTheDocument();
    expect(screen.getByText('Khối Quản lý rủi ro · Phòng Rủi ro tín dụng')).toBeInTheDocument();
    expect(screen.getByText('Chuyên viên phân tích (nhóm GRP-RISK-ANALYST)')).toBeInTheDocument();
    expect(screen.getByText('1.234,56 · ngày dd/mm/yyyy · giờ 24h')).toBeInTheDocument();
  });

  it('lists the shortcuts', () => {
    renderPage(<ShortcutsPage />);
    expect(screen.getByText('⌘K')).toBeInTheDocument();
    // Only keys something handles: no J/K, "G then …" or "hold ?".
    expect(screen.queryByText('Đi tới Trang chủ / Cần bạn / Agents')).toBeNull();
    expect(screen.queryByText('J / K')).toBeNull();
  });

  it('shows what each channel may do per kind of request', async () => {
    renderPage(<ChannelRulesPage />);
    const row = (await screen.findByText('Duyệt · rủi ro thấp (kỳ chưa nộp)')).closest('tr')!;
    expect(within(row).getByText('Duyệt + xác thực lại (SSO, OTP)')).toBeInTheDocument();
    expect(screen.getByText('Chống làm phiền')).toBeInTheDocument();
  });
});
