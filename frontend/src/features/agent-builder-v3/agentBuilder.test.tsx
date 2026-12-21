/**
 * Agent authoring against the v1 mock: drafting from words, test run and activation,
 * the config tab (versioned save, autonomy rule), the memory tab, and the runs tab.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import AgentConfigPage from './AgentConfigPage';
import CreateAgentPage from './CreateAgentPage';
import { lastUsedText } from './MemoryTab';

const navigate = vi.fn();
let routeId = '';
let dataSpace: { id: string; name: string } | null = { id: 'ds-1', name: 'Tín dụng' };
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate, routeId, dataSpace }) }));

const held = vi.hoisted(() => ({ capabilities: new Set(['create_agent']) }));
vi.mock('../../components/shell/useCapabilities', () => ({
  useCapabilities: () => held.capabilities,
}));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
// Test-run lookups fall through to the run handlers, so these go first.
beforeEach(() => server.resetHandlers(...createHandlers()));
afterEach(() => {
  navigate.mockReset();
  routeId = '';
});
afterAll(() => server.close());

const wrap = (ui: React.ReactNode) => render(<ToastProvider>{ui}</ToastProvider>);
const SLOW = { timeout: 3000 };

describe('CreateAgentPage', () => {
  it('drafts from a description, takes a correction, test-runs and activates', async () => {
    wrap(<CreateAgentPage />);
    expect(screen.getByRole('button', { name: 'Tạo agent' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );

    fireEvent.change(screen.getByLabelText('Bạn muốn agent làm gì?'), {
      target: {
        value:
          'Mỗi sáng thứ Hai, xem nợ quá hạn 30+ ngày theo chi nhánh và gửi tóm tắt cho tôi qua Teams.',
      },
    });
    expect(
      await screen.findByText('Agent Theo dõi quá hạn chi nhánh', {}, SLOW),
    ).toBeInTheDocument();
    expect(screen.getByText('cần xem')).toBeInTheDocument();
    expect(screen.getByText(/OVERDUE_30 chưa được chứng nhận/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Sửa Mục tiêu/ }));
    const input = screen.getByRole('textbox', { name: 'Mục tiêu' });
    fireEvent.change(input, { target: { value: 'Báo nợ quá hạn mỗi sáng thứ Hai' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(await screen.findByText('Báo nợ quá hạn mỗi sáng thứ Hai')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Chạy thử một lần' }));
    const drawer = await screen.findByRole('dialog');
    expect(
      within(drawer).getByText('Chạy thử · Agent Theo dõi quá hạn chi nhánh'),
    ).toBeInTheDocument();
    expect(await within(drawer).findByText('11/12 đạt', {}, SLOW)).toBeInTheDocument();
    expect(within(drawer).getByText('Tin nhắn Teams sẽ gửi')).toBeInTheDocument();
    expect(within(drawer).getByText(/1 tình huống không đạt/)).toBeInTheDocument();

    fireEvent.click(within(drawer).getByRole('button', { name: 'Kích hoạt' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('agents', 'AGENT', 'agent-new-1'));
  });

  it('a template from the url prefills the draft and sends its uuid', async () => {
    let sent: { kind: string; template_ref?: string } | undefined;
    let drafted: { template_ref?: string } | undefined;
    server.use(
      http.post('*/v1/agents:draft-from-text', async ({ request }) => {
        drafted = (await request.clone().json()) as typeof drafted;
        return undefined;
      }),
      http.post('*/v1/agents', async ({ request }) => {
        sent = (await request.clone().json()) as typeof sent;
        return undefined;
      }),
    );
    routeId = '209dbe2a-4775-5184-a7b2-41acfd77a983';
    wrap(<CreateAgentPage />);
    expect(
      await screen.findByDisplayValue(/So sánh các nguồn và đưa ra danh sách chênh lệch/, {}, SLOW),
    ).toBeInTheDocument();
    expect(
      await screen.findByText('Agent Theo dõi quá hạn chi nhánh', {}, SLOW),
    ).toBeInTheDocument();
    expect(drafted?.template_ref).toBe(routeId);

    fireEvent.click(screen.getByRole('button', { name: 'Tạo agent' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('agents', 'AGENT', 'agent-new-1'));
    expect(sent?.template_ref).toBe(routeId);
    // The draft says monitor; the template says reconcile, and the api refuses a mismatch.
    expect(sent?.kind).toBe('reconcile');
  });

  it('offers an agent-kind select and sends the chosen kind on create', async () => {
    let sent: { kind: string } | undefined;
    server.use(
      http.post('*/v1/agents', async ({ request }) => {
        sent = (await request.clone().json()) as typeof sent;
        return undefined;
      }),
    );
    wrap(<CreateAgentPage />);
    fireEvent.change(screen.getByLabelText('Bạn muốn agent làm gì?'), {
      target: {
        value:
          'Mỗi sáng thứ Hai, xem nợ quá hạn 30+ ngày theo chi nhánh và gửi tóm tắt cho tôi qua Teams.',
      },
    });
    // The draft proposes a kind; the creator may change it before creating.
    fireEvent.click(await screen.findByRole('button', { name: 'Loại agent' }, SLOW));
    fireEvent.click(await screen.findByRole('option', { name: 'Báo cáo' }));
    fireEvent.click(screen.getByRole('button', { name: 'Tạo agent' }));
    await waitFor(() => expect(sent?.kind).toBe('report'));
  });

  it('a short-named template drafts at once and its config is created as drafted', async () => {
    const id = '00000000-0000-4000-8000-00000000abcd';
    const config = {
      goal: 'Theo dõi nợ quá hạn',
      data_scope: {},
      skill_ids: [],
      autonomy: 'propose_approve',
      checkpoints: ['before_write_derived', 'send_external'],
      denied_actions: ['modify_source_data'],
      limits: { max_cost_per_run: 50000 },
      model_by_task: { plan: 'main' },
      tools: [{ tool: 'query', permission_level: 'read', requires_checkpoint: false }],
    };
    let sent: { config: unknown } | undefined;
    server.use(
      http.get('*/v1/agent-templates/:id', () =>
        HttpResponse.json({
          id,
          name: 'Theo dõi quá hạn',
          description: null,
          source: 'org',
          kind: 'monitor',
          skill_count: 0,
          use_count: 0,
          created_by: null,
          created_at: null,
          updated_at: null,
          can_edit: false,
          can_delete: false,
          config,
          skills: [],
          from_agent_id: null,
        }),
      ),
      http.post('*/v1/agents:draft-from-text', () =>
        HttpResponse.json({ ...config, template_ref: id, out_of_scope: [] }),
      ),
      http.post('*/v1/agents', async ({ request }) => {
        sent = (await request.clone().json()) as typeof sent;
        return undefined;
      }),
    );
    routeId = id;
    wrap(<CreateAgentPage />);
    expect(await screen.findByDisplayValue('Theo dõi quá hạn', {}, SLOW)).toBeInTheDocument();
    const create = await screen.findByRole('button', { name: 'Tạo agent' });
    await waitFor(() => expect(create).not.toHaveAttribute('aria-disabled', 'true'), SLOW);
    fireEvent.click(create);
    await waitFor(() => expect(sent).toBeDefined(), SLOW);
    // What the worker reads by name stays a string; model routing and limits are kept.
    expect(sent?.config).toEqual(config);
  });

  it('corrected draft lines are sent', async () => {
    let sent:
      | { name: string; config: { goal: string; checkpoints: { text: string }[] } }
      | undefined;
    server.use(
      http.post('*/v1/agents', async ({ request }) => {
        sent = (await request.clone().json()) as typeof sent;
        return undefined;
      }),
    );
    wrap(<CreateAgentPage />);
    fireEvent.change(screen.getByLabelText('Bạn muốn agent làm gì?'), {
      target: {
        value:
          'Mỗi sáng thứ Hai, xem nợ quá hạn 30+ ngày theo chi nhánh và gửi tóm tắt cho tôi qua Teams.',
      },
    });
    await screen.findByText('Agent Theo dõi quá hạn chi nhánh', {}, SLOW);
    for (const [label, value] of [
      ['Tên', 'Agent nợ quá hạn'],
      ['Mục tiêu', 'Báo nợ quá hạn mỗi sáng'],
      ['Phải hỏi bạn khi', 'Nợ tăng hơn 10%; thiếu dữ liệu tuần'],
    ]) {
      fireEvent.click(screen.getByRole('button', { name: new RegExp(`^Sửa ${label}:`) }));
      const input = screen.getByRole('textbox', { name: label });
      fireEvent.change(input, { target: { value } });
      fireEvent.keyDown(input, { key: 'Enter' });
    }
    fireEvent.click(screen.getByRole('button', { name: 'Tạo agent' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('agents', 'AGENT', 'agent-new-1'));
    expect(sent?.name).toBe('Agent nợ quá hạn');
    expect(sent?.config.goal).toBe('Báo nợ quá hạn mỗi sáng');
    expect(sent?.config.checkpoints.map((c) => c.text)).toEqual([
      'Nợ tăng hơn 10%',
      'thiếu dữ liệu tuần',
    ]);
  });

  it('a name corrected after a test run renames the agent that exists', async () => {
    let renamed: { name?: string } | undefined;
    server.use(
      http.patch('*/v1/agents/:id', async ({ request }) => {
        renamed = (await request.clone().json()) as typeof renamed;
        return undefined;
      }),
    );
    wrap(<CreateAgentPage />);
    fireEvent.change(screen.getByLabelText('Bạn muốn agent làm gì?'), {
      target: {
        value:
          'Mỗi sáng thứ Hai, xem nợ quá hạn 30+ ngày theo chi nhánh và gửi tóm tắt cho tôi qua Teams.',
      },
    });
    await screen.findByText('Agent Theo dõi quá hạn chi nhánh', {}, SLOW);
    fireEvent.click(screen.getByRole('button', { name: 'Chạy thử một lần' }));
    const drawer = await screen.findByRole('dialog', {}, SLOW);
    await within(drawer).findByText('11/12 đạt', {}, SLOW);
    fireEvent.click(within(drawer).getByRole('button', { name: 'Sửa cấu hình' }));
    fireEvent.click(screen.getByRole('button', { name: /^Sửa Tên:/ }));
    const input = screen.getByRole('textbox', { name: 'Tên' });
    fireEvent.change(input, { target: { value: 'Agent mới tên' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    fireEvent.click(screen.getByRole('button', { name: 'Tạo agent' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('agents', 'AGENT', 'agent-new-1'));
    expect(renamed?.name).toBe('Agent mới tên');
    expect(await screen.findByText('Đã tạo Agent mới tên')).toBeInTheDocument();
  });

  it('unsupported line is read-only', async () => {
    wrap(<CreateAgentPage />);
    fireEvent.change(screen.getByLabelText('Bạn muốn agent làm gì?'), {
      target: {
        value:
          'Mỗi sáng thứ Hai, xem nợ quá hạn 30+ ngày theo chi nhánh và gửi tóm tắt cho tôi qua Teams.',
      },
    });
    await screen.findByText('Agent Theo dõi quá hạn chi nhánh', {}, SLOW);
    expect(screen.queryByRole('button', { name: /^Sửa Khi nào chạy/ })).not.toBeInTheDocument();
    expect(screen.getByText('Khi nào chạy')).toBeInTheDocument();
    expect(screen.getAllByText('Sửa sau khi tạo').length).toBeGreaterThan(0);
  });

  it('takes a description handed over from a session and drops it from the URL', async () => {
    window.history.replaceState(
      null,
      '',
      '/agents/builder?description=Mỗi%20sáng%20xem%20nợ%20quá%20hạn%20theo%20chi%20nhánh&from_session=s-1',
    );
    wrap(<CreateAgentPage />);
    expect(screen.getByLabelText('Bạn muốn agent làm gì?')).toHaveValue(
      'Mỗi sáng xem nợ quá hạn theo chi nhánh',
    );
    expect(window.location.search).toBe('');
    expect(
      await screen.findByText('Agent Theo dõi quá hạn chi nhánh', {}, SLOW),
    ).toBeInTheDocument();
  });

  it('names the Data Space the agent will belong to, and needs one', async () => {
    const { unmount } = wrap(<CreateAgentPage />);
    expect(screen.getByText(/Agent thuộc Data Space Tín dụng/)).toBeInTheDocument();
    unmount();
    dataSpace = null;
    try {
      wrap(<CreateAgentPage />);
      fireEvent.click(await screen.findByRole('button', { name: /Báo cáo định kỳ/ }));
      expect(await screen.findByText('Phải hỏi bạn khi')).toBeInTheDocument();
      expect(screen.getAllByText(/Chọn một Data Space ở đầu thanh bên/).length).toBeGreaterThan(0);
      expect(screen.getByRole('button', { name: 'Tạo agent' })).toHaveAttribute(
        'aria-disabled',
        'true',
      );
    } finally {
      dataSpace = { id: 'ds-1', name: 'Tín dụng' };
    }
  });

  it('starts from a template and cancels back to the team', async () => {
    wrap(<CreateAgentPage />);
    fireEvent.click(await screen.findByRole('button', { name: /Báo cáo định kỳ/ }));
    expect(screen.getByLabelText('Bạn muốn agent làm gì?')).toHaveValue(
      'Tóm tắt chỉ số và điểm cần chú ý cho nhóm của bạn.',
    );
    expect(await screen.findByText('Phải hỏi bạn khi')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('link', { name: 'Huỷ' }));
    expect(navigate).toHaveBeenCalledWith('agents', 'TEAM');
  });
});

describe('AgentConfigPage', () => {
  it('shows triggers, autonomy and permissions, and saves a new version', async () => {
    routeId = 'agent-reconcile';
    wrap(<AgentConfigPage />);
    expect(
      await screen.findByText('Job nạp ld_loans xong và lệch > 0,1% so với hôm qua'),
    ).toBeInTheDocument();
    expect(screen.getByText('Đỗ Hải Yến (chủ sở hữu)')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Lịch sử' })).toBeNull();
    expect(screen.queryByRole('tab', { name: 'Tổng quan' })).toBeNull();
    expect(screen.queryByRole('tab', { name: 'Đánh giá' })).toBeNull();
    const save = screen.getByRole('button', { name: 'Lưu thành phiên bản v6' });
    expect(save).toHaveAttribute('aria-disabled', 'true');

    fireEvent.click(screen.getByRole('radio', { name: 'Tự làm, báo sau' }));
    fireEvent.click(save);
    expect(
      await screen.findByText(/cần bộ đánh giá đạt từ 95% và chủ sở hữu Data Space duyệt\.$/),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('radio', { name: 'Đề xuất, người duyệt' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Câu hỏi có hơn một cách hiểu hợp lệ' }));
    fireEvent.click(screen.getByRole('button', { name: 'Lưu thành phiên bản v6' }));
    expect(
      await screen.findByRole('button', { name: 'Lưu thành phiên bản v7' }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('checkbox', { name: 'Câu hỏi có hơn một cách hiểu hợp lệ' }),
    ).not.toBeChecked();
  });

  it('adds a tool (hiding ones its kind may not use) and turns skills off into a new version', async () => {
    let sent: { tools: { tool: string; requires_checkpoint: boolean }[]; skill_ids?: string[] };
    server.use(
      http.post('*/v1/agents/:id/configs', async ({ request }) => {
        sent = (await request.clone().json()) as typeof sent;
        return HttpResponse.json({ id: 'cfg-x', status: 'draft' }, { status: 201 });
      }),
    );
    routeId = 'agent-reconcile';
    wrap(<AgentConfigPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm công cụ' }));
    const dialog = await screen.findByRole('dialog');
    // report.publish is restricted to the "report" kind; agent-reconcile is a monitor.
    expect(within(dialog).queryByText('report.publish')).toBeNull();
    const row = within(dialog).getByText('doc.search').closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: 'Gắn' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Xong' }));

    fireEvent.click(screen.getByRole('radio', { name: 'Không dùng' }));
    fireEvent.click(screen.getByRole('button', { name: 'Lưu thành phiên bản v6' }));
    await waitFor(() => expect(sent).toBeDefined());
    expect(sent!.tools.map((t) => t.tool)).toContain('doc.search');
    expect(sent!.tools.find((t) => t.tool === 'doc.search')!.requires_checkpoint).toBe(false);
    expect(sent!.skill_ids ?? []).toEqual([]);
  });

  it('selects skills through the picker, sending the chosen set', async () => {
    let sent: { skill_ids?: string[] };
    server.use(
      http.post('*/v1/agents/:id/configs', async ({ request }) => {
        sent = (await request.clone().json()) as typeof sent;
        return HttpResponse.json({ id: 'cfg-x', status: 'draft' }, { status: 201 });
      }),
    );
    routeId = 'agent-reconcile';
    wrap(<AgentConfigPage />);
    await screen.findByText('Đỗ Hải Yến (chủ sở hữu)');
    // Switching to "Chọn riêng" opens the picker (the agent starts with no skills).
    fireEvent.click(screen.getByRole('radio', { name: 'Chọn riêng' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByRole('button', { name: 'Chọn 0' })).toBeInTheDocument();
    const boxes = within(dialog).getAllByRole('checkbox');
    fireEvent.click(boxes[0]);
    fireEvent.click(boxes[1]);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Chọn 2' }));
    expect(await screen.findByText('2 kỹ năng đã chọn')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Lưu thành phiên bản v6' }));
    await waitFor(() => expect(sent).toBeDefined());
    expect(sent!.skill_ids).toHaveLength(2);
  });

  it('shows tools and skills read-only without the manage capability', async () => {
    held.capabilities = new Set();
    routeId = 'agent-reconcile';
    wrap(<AgentConfigPage />);
    await screen.findByText('Đỗ Hải Yến (chủ sở hữu)');
    expect(screen.queryByRole('button', { name: 'Thêm công cụ' })).toBeNull();
    expect(screen.queryByRole('radio', { name: 'Không dùng' })).toBeNull();
    held.capabilities = new Set(['create_agent']);
  });

  it('edits a schedule and turns a trigger off, sending the whole set back', async () => {
    let sent: { triggers: Record<string, unknown>[] } | undefined;
    server.use(
      // Read what the page sends, then let the mock store it.
      http.put('*/v1/agents/:id/triggers', async ({ request }) => {
        sent = (await request.clone().json()) as typeof sent;
        return undefined;
      }),
    );
    routeId = 'agent-reconcile';
    wrap(<AgentConfigPage />);
    const save = await screen.findByRole('button', { name: 'Lưu trigger' });
    expect(save).toHaveAttribute('aria-disabled', 'true');

    fireEvent.change(screen.getByRole('textbox', { name: 'Lịch của trigger Theo lịch' }), {
      target: { value: '0 8 * * 1' },
    });
    fireEvent.click(
      screen.getByRole('checkbox', { name: 'Bật trigger Kỳ chốt chuyển sang “Đang chốt”' }),
    );
    fireEvent.click(save);
    await waitFor(() => expect(sent).toBeDefined());
    expect(sent!.triggers).toHaveLength(4);
    expect(sent!.triggers[0]).toMatchObject({ kind: 'schedule', cron: '0 8 * * 1', enabled: true });
    expect(sent!.triggers[1]).toMatchObject({ event_type: 'period.closing', enabled: false });
    expect(sent!.triggers[2]).toMatchObject({
      event_type: 'job.succeeded',
      condition: { job: 'ld_loans', drift_pct_gt: 0.1 },
      enabled: true,
    });
    // Only TriggerIn's fields go out: the table's wording is not a field of the api.
    expect(sent!.triggers.every((t) => !('description' in t))).toBe(true);
    expect(await screen.findByText('Đã lưu trigger')).toBeInTheDocument();
  });

  it('lists, forgets and adds memories', async () => {
    routeId = 'agent-analysis';
    wrap(<AgentConfigPage />);
    fireEvent.click(await screen.findByRole('tab', { name: 'Bộ nhớ' }));
    expect(
      await screen.findByText('“Miền Bắc” gồm DH Bắc Bộ, ĐB sông Hồng, Trung du'),
    ).toBeInTheDocument();
    expect(screen.getByText('Data Space · chờ duyệt')).toBeInTheDocument();
    expect(screen.getByText(/· hôm qua$/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Quên: Báo cáo cho Ban điều hành/ }));
    const dialog = screen.getByRole('alertdialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Quên' }));
    await waitFor(() => expect(screen.queryByText(/Báo cáo cho Ban điều hành/)).toBeNull());

    fireEvent.click(screen.getByRole('button', { name: 'Thêm ghi nhớ' }));
    const add = screen.getByRole('dialog', { name: 'Thêm ghi nhớ' });
    expect(within(add).getByRole('button', { name: 'Loại' })).toHaveTextContent(
      'Sở thích người dùng',
    );
    expect(within(add).getByRole('button', { name: 'Hạn' })).toHaveTextContent('90 ngày');
    const field = within(add).getByRole('textbox', { name: 'Nội dung' });
    fireEvent.change(field, { target: { value: 'Khách hàng 0123456789 là khách VIP' } });
    fireEvent.click(within(add).getByRole('button', { name: 'Lưu ghi nhớ' }));
    expect(await within(add).findByText(/không được chứa dữ liệu cá nhân/)).toBeInTheDocument();

    fireEvent.change(field, { target: { value: 'Quý tài chính bắt đầu từ tháng 4' } });
    fireEvent.click(within(add).getByRole('button', { name: 'Lưu ghi nhớ' }));
    expect(await screen.findByText('Quý tài chính bắt đầu từ tháng 4')).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('edits a memory in a dialog', async () => {
    routeId = 'agent-analysis';
    wrap(<AgentConfigPage />);
    fireEvent.click(await screen.findByRole('tab', { name: 'Bộ nhớ' }));
    fireEvent.click(await screen.findByRole('button', { name: /^Sửa: Khi giải thích nợ xấu/ }));
    const dialog = screen.getByRole('dialog', { name: 'Sửa ghi nhớ' });
    expect(
      within(dialog).getByText('Thay đổi áp dụng cho lượt chạy tiếp theo.'),
    ).toBeInTheDocument();
    expect(within(dialog).queryByRole('button', { name: 'Loại' })).not.toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Hạn' })).toHaveTextContent(
      'Tới khi sai 2 lần',
    );

    // The api keeps a memory's scope; the dialog shows it without a picker.
    expect(within(dialog).queryByRole('button', { name: 'Phạm vi' })).not.toBeInTheDocument();
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Nội dung' }), {
      target: { value: 'Khi giải thích nợ xấu, tách riêng khoản tái cơ cấu' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    expect(await screen.findByText('Đã lưu ghi nhớ')).toBeInTheDocument();
    expect(
      await screen.findByText('Khi giải thích nợ xấu, tách riêng khoản tái cơ cấu'),
    ).toBeInTheDocument();
  });

  it('asks before leaving the config tab with unsaved changes', async () => {
    routeId = 'agent-reconcile';
    wrap(<AgentConfigPage />);
    fireEvent.click(await screen.findByRole('radio', { name: 'Chỉ gợi ý' }));
    fireEvent.click(screen.getByRole('tab', { name: 'Bộ nhớ' }));
    let dialog = screen.getByRole('alertdialog');
    expect(within(dialog).getByText('Bỏ thay đổi chưa lưu?')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Huỷ' }));
    expect(screen.getByRole('tab', { name: 'Cấu hình' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('radio', { name: 'Chỉ gợi ý' })).toBeChecked();

    fireEvent.click(screen.getByRole('tab', { name: 'Bộ nhớ' }));
    dialog = screen.getByRole('alertdialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Bỏ thay đổi' }));
    expect(screen.getByRole('tab', { name: 'Bộ nhớ' })).toHaveAttribute('aria-selected', 'true');
    fireEvent.click(screen.getByRole('tab', { name: 'Cấu hình' }));
    expect(screen.getByRole('button', { name: 'Lưu thành phiên bản v6' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });

  it('lists the runs of this agent and opens one', async () => {
    routeId = 'agent-reconcile';
    wrap(<AgentConfigPage />);
    fireEvent.click(await screen.findByRole('tab', { name: 'Lượt chạy' }));
    const rows = await screen.findAllByRole('row');
    expect(rows.length).toBeGreaterThan(1);
    fireEvent.click(within(rows[1]).getAllByRole('button')[0]);
    expect(navigate).toHaveBeenCalledWith('agents', 'RUN', expect.any(String));
  });

  it('refuses an id that is not a plain id', async () => {
    routeId = '..%2Fadmin';
    wrap(<AgentConfigPage />);
    expect(await screen.findByText(/Không tải được agent/)).toBeInTheDocument();
  });
});

describe('lastUsedText', () => {
  it('writes the last use the way the table does', () => {
    const now = new Date(2026, 9, 10, 15, 0);
    expect(lastUsedText(new Date(2026, 9, 10, 10, 20).toISOString(), now)).toBe('hôm nay 10:20');
    expect(lastUsedText(new Date(2026, 9, 9, 8, 0).toISOString(), now)).toBe('hôm qua');
    expect(lastUsedText(new Date(2026, 9, 6, 9, 0).toISOString(), now)).toBe('06/10');
    expect(lastUsedText(null, now)).toBe('—');
  });
});

describe('AgentConfigPage, name, budget, versions and evaluation', () => {
  beforeEach(() => {
    routeId = 'agent-reconcile';
  });

  it('detail edits name and budget with If-Match', async () => {
    let sent: { ifMatch: string | null; body: unknown } | undefined;
    server.use(
      http.patch('*/v1/agents/agent-reconcile', async ({ request }) => {
        sent = { ifMatch: request.headers.get('If-Match'), body: await request.clone().json() };
        return undefined;
      }),
    );
    wrap(<AgentConfigPage />);
    const name = await screen.findByRole('textbox', { name: 'Tên agent' });
    expect(screen.getByRole('textbox', { name: /Ngân sách tháng/ })).toHaveValue('2000000');
    fireEvent.change(name, { target: { value: 'Agent Đối soát số dư' } });
    fireEvent.change(screen.getByRole('textbox', { name: /Ngân sách tháng/ }), {
      target: { value: '3000000' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu thông tin' }));
    expect(await screen.findByText('Đã lưu thông tin agent')).toBeInTheDocument();
    expect(sent?.ifMatch).toMatch(/^"agent-reconcile-/);
    expect(sent?.body).toEqual({ name: 'Agent Đối soát số dư', monthly_budget: '3000000' });
  });

  it('disables the goal and the save-version action without create_agent', async () => {
    held.capabilities = new Set();
    try {
      wrap(<AgentConfigPage />);
      expect(await screen.findByRole('textbox', { name: 'Mục tiêu' })).toBeDisabled();
      expect(screen.getByRole('button', { name: 'Lưu thành phiên bản v6' })).toHaveAttribute(
        'aria-disabled',
        'true',
      );
      expect(screen.queryByRole('button', { name: 'Lưu thông tin' })).toBeNull();
    } finally {
      held.capabilities = new Set(['create_agent']);
    }
  });

  it('rejects a negative or exponent budget', async () => {
    wrap(<AgentConfigPage />);
    const budget = await screen.findByRole('textbox', { name: /Ngân sách tháng/ });
    for (const bad of ['-5', '1e6']) {
      fireEvent.change(budget, { target: { value: bad } });
      expect(screen.getByRole('button', { name: 'Lưu thông tin' })).toHaveAttribute(
        'aria-disabled',
        'true',
      );
    }
    fireEvent.change(budget, { target: { value: '2500000.5' } });
    expect(screen.getByRole('button', { name: 'Lưu thông tin' })).not.toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });

  it('shows a stale edit as an error the user can retry', async () => {
    let reads = 0;
    server.use(
      http.get('*/v1/agents/agent-reconcile', () => {
        reads += 1;
        return undefined;
      }),
      http.patch('*/v1/agents/agent-reconcile', () =>
        HttpResponse.json(
          {
            type: 'x',
            title: 'x',
            status: 412,
            code: 'precondition_failed',
            detail: 'Agent đã đổi.',
          },
          { status: 412, headers: { 'Content-Type': 'application/problem+json' } },
        ),
      ),
    );
    wrap(<AgentConfigPage />);
    fireEvent.change(await screen.findByRole('textbox', { name: 'Tên agent' }), {
      target: { value: 'Tên khác' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu thông tin' }));
    expect(await screen.findByText(/Không thực hiện được: Agent đã đổi\./)).toBeInTheDocument();
    await waitFor(() => expect(reads).toBe(2));
  });

  it('Phiên bản tab lists config versions and rolls back', async () => {
    let reason: string | undefined;
    const config = (version: number, note: string | null, status: string) => ({
      id: `cfg-${version}`,
      agent_id: 'agent-reconcile',
      version,
      goal: 'g',
      data_scope: {},
      skill_ids: [],
      autonomy: 'propose_approve',
      checkpoints: [],
      denied_actions: [],
      limits: {},
      tools: [],
      change_note: note,
      status,
      eval_run_id: null,
      created_at: '2026-12-01T02:00:00Z',
    });
    server.use(
      http.get('*/v1/agents/agent-reconcile/configs', () =>
        HttpResponse.json({
          items: [config(5, 'Bản cũ', 'superseded'), config(6, 'Thêm bước đối chiếu', 'deployed')],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/deployments', () =>
        HttpResponse.json({
          items: [
            {
              id: 'dep-1',
              agent_id: 'agent-reconcile',
              agent_name: 'Agent Đối soát',
              config_version: 6,
              previous_version: 5,
              traffic_pct: 100,
              status: 'completed',
              rollback_reason: null,
              started_at: '2026-12-02T02:00:00Z',
              created_at: '2026-12-02T02:00:00Z',
            },
          ],
          next_page_token: '',
        }),
      ),
      http.post('*/v1/deployments/dep-1:rollback', async ({ request }) => {
        reason = ((await request.json()) as { reason: string }).reason;
        return HttpResponse.json({ id: 'dep-1', status: 'rolled_back', previous_version: 5 });
      }),
    );
    wrap(<AgentConfigPage />);
    fireEvent.click(await screen.findByRole('tab', { name: 'Phiên bản' }));
    expect(await screen.findByText('Thêm bước đối chiếu')).toBeInTheDocument();
    expect(screen.getByText('Bản cũ')).toBeInTheDocument();
    expect(await screen.findByText('Hoàn tất')).toBeInTheDocument();
    expect(screen.getByText('Đang triển khai')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Quay lui về v5' }));
    const dialog = screen.getByRole('alertdialog', { name: 'Quay lui về v5?' });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Lý do quay lui' }), {
      target: { value: 'Số liệu lệch' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Quay lui' }));
    expect(await screen.findByText('Đã quay lui về v5')).toBeInTheDocument();
    expect(reason).toBe('Số liệu lệch');
  });

  it('Phiên bản tab offers the rollback only on the deployment serving now', async () => {
    const deployment = (id: string, version: number, status: string, created: string) => ({
      id,
      agent_id: 'agent-reconcile',
      agent_name: 'Agent Đối soát',
      config_version: version,
      previous_version: version - 1,
      traffic_pct: 100,
      status,
      rollback_reason: null,
      started_at: created,
      created_at: created,
    });
    server.use(
      http.get('*/v1/agents/agent-reconcile/configs', () =>
        HttpResponse.json({ items: [], next_page_token: '' }),
      ),
      http.get('*/v1/deployments', () =>
        HttpResponse.json({
          items: [
            deployment('dep-old', 5, 'completed', '2026-12-01T02:00:00Z'),
            deployment('dep-new', 6, 'completed', '2026-12-02T02:00:00Z'),
          ],
          next_page_token: '',
        }),
      ),
    );
    wrap(<AgentConfigPage />);
    fireEvent.click(await screen.findByRole('tab', { name: 'Phiên bản' }));
    await screen.findByText('v6');
    expect(screen.getByRole('button', { name: 'Quay lui về v5' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Quay lui về v4' })).toBeNull();
  });

  it('Đánh giá starts an eval run', async () => {
    let started: unknown;
    server.use(
      http.post('*/v1/agents/agent-reconcile/eval-runs', async ({ request }) => {
        started = await request.clone().json();
        return undefined;
      }),
    );
    wrap(<AgentConfigPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Đánh giá' }));
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith('agents', 'EVALUATE', 'agent-reconcile'),
    );
    expect(started).toEqual({ config_version: 5 });
  });
});

describe('AgentConfigPage, suggested questions and asking the agent', () => {
  beforeEach(() => {
    routeId = 'agent-reconcile';
  });

  const patchSeen = () => {
    const seen: { ifMatch: string | null; body: unknown }[] = [];
    server.use(
      http.patch('*/v1/agents/agent-reconcile', async ({ request }) => {
        seen.push({ ifMatch: request.headers.get('If-Match'), body: await request.clone().json() });
        return undefined;
      }),
    );
    return seen;
  };

  it('edits, reorders and saves suggested questions when the viewer may manage', async () => {
    const seen = patchSeen();
    wrap(<AgentConfigPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm câu hỏi' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Câu hỏi gợi ý 1' }), {
      target: { value: '  Dư nợ tháng này?  ' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Thêm câu hỏi' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Câu hỏi gợi ý 2' }), {
      target: { value: 'Nợ xấu theo vùng?' },
    });
    fireEvent.click(screen.getAllByRole('button', { name: 'Lên' })[1]);
    fireEvent.click(screen.getByRole('button', { name: 'Lưu câu hỏi gợi ý' }));
    expect(await screen.findByText('Đã lưu câu hỏi gợi ý')).toBeInTheDocument();
    expect(seen[0].ifMatch).toMatch(/^"agent-reconcile-/);
    expect(seen[0].body).toEqual({
      suggested_questions: ['Nợ xấu theo vùng?', 'Dư nợ tháng này?'],
    });
    fireEvent.click(screen.getAllByRole('button', { name: 'Xoá' })[0]);
    expect(screen.queryByDisplayValue('Nợ xấu theo vùng?')).toBeNull();
  });

  it('shows the api message when a question is refused', async () => {
    patchSeen();
    wrap(<AgentConfigPage />);
    for (let i = 0; i < 2; i++) {
      fireEvent.click(await screen.findByRole('button', { name: 'Thêm câu hỏi' }));
      fireEvent.change(screen.getByRole('textbox', { name: `Câu hỏi gợi ý ${i + 1}` }), {
        target: { value: 'Giống nhau' },
      });
    }
    fireEvent.click(screen.getByRole('button', { name: 'Lưu câu hỏi gợi ý' }));
    expect(await screen.findByText(/Câu hỏi gợi ý không hợp lệ/)).toBeInTheDocument();
  });

  it('suggested questions are read-only without can_manage', async () => {
    held.capabilities = new Set();
    try {
      wrap(<AgentConfigPage />);
      await screen.findByRole('textbox', { name: 'Mục tiêu' });
      expect(screen.queryByRole('button', { name: 'Thêm câu hỏi' })).toBeNull();
      expect(screen.queryByRole('button', { name: 'Lưu câu hỏi gợi ý' })).toBeNull();
    } finally {
      held.capabilities = new Set(['create_agent']);
    }
  });

  it('adding is disabled at six questions', async () => {
    wrap(<AgentConfigPage />);
    const add = await screen.findByRole('button', { name: 'Thêm câu hỏi' });
    for (let i = 0; i < 6; i++) fireEvent.click(add);
    expect(screen.getAllByRole('textbox', { name: /^Câu hỏi gợi ý/ })).toHaveLength(6);
    expect(add).toHaveAttribute('aria-disabled', 'true');
  });

  it('Hỏi agent này opens Agent Chat with the agent', async () => {
    wrap(<AgentConfigPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Hỏi agent này' }));
    expect(navigate).toHaveBeenCalledWith('analyst', 'ASK', undefined, {
      query: { agent: 'agent-reconcile' },
    });
  });

  it('Hỏi agent này is hidden for a paused agent', async () => {
    // A copy is a draft: no version serves it, so it is not askable.
    const copied = await fetch('http://localhost/v1/agents/agent-reconcile:copy', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code: 'COPY', name: 'Bản sao' }),
    });
    routeId = ((await copied.json()) as { id: string }).id;
    wrap(<AgentConfigPage />);
    await screen.findByRole('textbox', { name: 'Mục tiêu' });
    expect(screen.queryByRole('button', { name: 'Hỏi agent này' })).toBeNull();
  });
});
