import { http, HttpResponse } from 'msw';
import type {
  AgentConfig,
  AgentDetail,
  AgentDraft,
  AgentMemory,
  AgentTrigger,
  ConfigInput,
  DraftRequest,
  MemoryPatch,
  NewMemory,
  TestRun,
} from '../lib/v1/agentBuilder';
import { readAgent } from '../lib/v1/api';
import type { AgentWire } from '../lib/v1/types';
import type { components } from '../lib/v1/schema';
import { agentsFixture } from './fixtures';

/*
 * MSW handlers for agent authoring (lib/v1/agentBuilder.ts), with the data of the P13 frames:
 * "Tạo agent từ mô tả", "Agent · Cấu hình & trigger", "Kết quả chạy thử agent", "Agent · Bộ nhớ".
 * State lives in memory: a created agent, a saved version or a forgotten memory stays until reload.
 *
 * GET /v1/runs/:id answers only the test runs made here and falls through otherwise, so the run
 * handlers of handlers.ts keep the other runs; spread these handlers before those. State is kept
 * in the screens' shapes and answered in the api's (`wire`): the config as current_config,
 * triggers and memories as pages, a test run as 202 RunAccepted.
 */
const page = <T>(items: T[]) => HttpResponse.json({ items, next_page_token: '' });

const problem = (
  status: number,
  code: string,
  detail: string,
  errors?: { field: string; message: string }[],
) =>
  HttpResponse.json(
    {
      type: `https://docs.dataagent/errors/${code}`,
      title: code,
      status,
      code,
      detail,
      trace_id: 'mock',
      ...(errors ? { errors } : {}),
    },
    { status, headers: { 'Content-Type': 'application/problem+json' } },
  );

const OWNER = { id: 'user-hai-yen', name: 'Đỗ Hải Yến' };

type TemplateView = components['schemas']['TemplateView'];

/** The built-in ids are uuid5 of the kind in modules/agent/templates.py, copied as literals. */
export const BUILTIN_TEMPLATE_IDS = {
  analysis: '642241c5-26a1-547f-a73b-20c91b53ff47',
  reconcile: '209dbe2a-4775-5184-a7b2-41acfd77a983',
  report: 'ec411cab-39fb-5b17-aabc-914848f9d5d6',
} as const;

const builtinTemplate = (
  kind: keyof typeof BUILTIN_TEMPLATE_IDS,
  name: string,
  description: string,
): TemplateView => ({
  id: BUILTIN_TEMPLATE_IDS[kind],
  name,
  description,
  kind,
  source: 'builtin',
  skill_count: 0,
  use_count: 0,
  can_edit: false,
  can_delete: false,
  created_at: null,
  created_by: null,
  updated_at: null,
  from_agent_id: null,
  skills: [],
  config: {
    goal: description,
    autonomy: 'propose_approve',
    checkpoints: ['before_write_derived', 'send_external'],
    denied_actions: ['modify_source_data', 'send_external'],
    tools: [{ tool: 'query', permission_level: 'read', requires_checkpoint: false }],
  },
});

const templatesFixture = (): TemplateView[] => [
  builtinTemplate(
    'analysis',
    'Phân tích biến động',
    'Tìm nguyên nhân và bằng chứng cho các thay đổi đáng chú ý.',
  ),
  builtinTemplate(
    'reconcile',
    'Đối soát số liệu',
    'So sánh các nguồn và đưa ra danh sách chênh lệch cần xem.',
  ),
  builtinTemplate(
    'report',
    'Báo cáo định kỳ',
    'Tóm tắt chỉ số và điểm cần chú ý cho nhóm của bạn.',
  ),
];

/** A skill the copy's Data Space does not let it use: :copy drops it and lists its id, never its name. */
const RESTRICTED_SKILL = /^skill-private/;
const SKILL_NAMES: Record<string, string> = {
  'skill-variance-v4': 'Phân tích chênh lệch',
  'skill-period-compare-v3': 'So sánh kỳ',
};
/** The name of a skill the caller sees. */
const skillName = (id: string) => SKILL_NAMES[id] ?? id;

/** The proposal of "P13 · Tạo agent từ mô tả" (2309:19992). */
function draftFixture(): AgentDraft {
  return {
    name: 'Agent Theo dõi quá hạn chi nhánh',
    code: 'OVERDUE_WATCH',
    kind: 'monitor',
    config: {
      goal: 'Phát hiện chi nhánh có nợ quá hạn 30+ tăng nhanh và giải thích vì sao',
      data_scope: { metrics: ['OVERDUE_30'] },
      data_scope_text: 'OVERDUE_30 (chưa chứng nhận) · theo chi nhánh · so tuần trước',
      skill_ids: ['skill-variance-v4', 'skill-period-compare-v3'],
      autonomy: 'propose_approve',
      checkpoints: [
        { id: 'cp-outside', text: 'Gửi cho người ngoài danh sách', enabled: true },
        { id: 'cp-cost', text: 'Chi phí một lượt vượt 30.000 đ', enabled: true },
      ],
      denied_actions: ['sửa dữ liệu gốc'],
      limits: { max_cost_per_run: 30000 },
      change_note: null,
      tools: [
        { tool: 'query', permission_level: 'read', requires_checkpoint: false },
        { tool: 'run_skill', permission_level: 'read', requires_checkpoint: false },
        { tool: 'notify', permission_level: 'send_external', requires_checkpoint: true },
      ],
    },
    triggers: [
      {
        kind: 'schedule',
        cron: '0 7 * * 1',
        event_type: null,
        condition: {},
        enabled: true,
        description: 'Thứ Hai 07:00 hằng tuần',
      },
    ],
    lines: [
      { field: 'name', label: 'Tên', text: 'Agent Theo dõi quá hạn chi nhánh', flag: null },
      {
        field: 'goal',
        label: 'Mục tiêu',
        text: 'Phát hiện chi nhánh có nợ quá hạn 30+ tăng nhanh và giải thích vì sao',
        flag: null,
      },
      { field: 'trigger', label: 'Khi nào chạy', text: 'Thứ Hai 07:00 hằng tuần', flag: null },
      {
        field: 'data',
        label: 'Dữ liệu',
        text: 'OVERDUE_30 (chưa chứng nhận) · theo chi nhánh · so tuần trước',
        flag: 'cần xem',
      },
      {
        field: 'skills',
        label: 'Kỹ năng',
        text: 'Phân rã biến động v4, So sánh kỳ v3',
        flag: null,
      },
      {
        field: 'recipients',
        label: 'Gửi tới',
        text: 'Bạn và giám đốc chi nhánh liên quan · Teams',
        flag: null,
      },
      {
        field: 'allowed',
        label: 'Được phép',
        text: 'Đọc dữ liệu, soạn tóm tắt, gửi tin nội bộ',
        flag: null,
      },
      {
        field: 'checkpoints',
        label: 'Phải hỏi bạn khi',
        text: 'Gửi cho người ngoài danh sách; chi phí một lượt vượt 30.000 đ',
        flag: null,
      },
    ],
    warning:
      'OVERDUE_30 chưa được chứng nhận: agent vẫn chạy được nhưng tin gửi sẽ ghi “số chưa chứng nhận”. Có thể nhờ Phạm Đức Long chứng nhận trước.',
  };
}

/** "P13 · Agent · Cấu hình & trigger" (2309:20146): Agent Đối soát at v5, saving makes v6. */
function reconcileSetup(agent: AgentWire): Pick<AgentDetail, 'config' | 'triggers'> {
  return {
    config: {
      id: 'cfg-reconcile-5',
      agent_id: agent.id,
      version: 5,
      goal: agent.goal ?? '',
      data_scope: { tables: ['mart.credit_risk'], sources: ['core-banking'] },
      data_scope_text: 'mart.credit_risk, Core banking (chỉ đọc)',
      skill_ids: [],
      autonomy: 'propose_approve',
      checkpoints: [
        { id: 'cp-filed', text: 'Ghi bản số liệu mới cho kỳ đã nộp (duyệt 2 bước)', enabled: true },
        { id: 'cp-material', text: 'Hai nguồn lệch vượt ngưỡng trọng yếu', enabled: true },
        { id: 'cp-ambiguous', text: 'Câu hỏi có hơn một cách hiểu hợp lệ', enabled: true },
        {
          id: 'cp-budget',
          text: 'Chi phí một lượt vượt 50.000 đ hoặc chạy quá 20 phút',
          enabled: true,
        },
      ],
      denied_actions: ['sửa dữ liệu gốc', 'xem số tài khoản', 'gửi ra ngoài tổ chức'],
      limits: { max_cost_per_run: 50000, max_duration_min: 20 },
      change_note: null,
      status: 'deployed',
      tools: [
        { tool: 'query', permission_level: 'read', requires_checkpoint: false },
        { tool: 'run_skill', permission_level: 'read', requires_checkpoint: false },
        { tool: 'create_proposal', permission_level: 'write_derived', requires_checkpoint: true },
        { tool: 'notify', permission_level: 'send_external', requires_checkpoint: true },
      ],
      created_at: '2026-10-01T02:00:00Z',
    },
    triggers: [
      {
        id: 'trg-1',
        kind: 'schedule',
        cron: '0 7 * * 1',
        event_type: null,
        condition: {},
        enabled: true,
        description: 'Thứ Hai 07:00',
      },
      {
        id: 'trg-2',
        kind: 'event',
        cron: null,
        event_type: 'period.closing',
        condition: {},
        enabled: true,
        description: 'Kỳ chốt chuyển sang “Đang chốt”',
      },
      {
        id: 'trg-3',
        kind: 'event',
        cron: null,
        event_type: 'job.succeeded',
        condition: { job: 'ld_loans', drift_pct_gt: 0.1 },
        enabled: true,
        description: 'Job nạp ld_loans xong và lệch > 0,1% so với hôm qua',
      },
      {
        id: 'trg-4',
        kind: 'manual',
        cron: null,
        event_type: null,
        condition: {},
        enabled: true,
        description: 'Người dùng giao việc từ phiên',
      },
    ],
  };
}

function genericSetup(agent: AgentWire): Pick<AgentDetail, 'config' | 'triggers'> {
  return {
    config: {
      id: `cfg-${agent.id}-3`,
      agent_id: agent.id,
      version: 3,
      goal: agent.goal ?? '',
      data_scope: {},
      data_scope_text: 'mart.credit_risk (chỉ đọc)',
      skill_ids: [],
      autonomy: 'propose_approve',
      checkpoints: [
        { id: 'cp-ambiguous', text: 'Câu hỏi có hơn một cách hiểu hợp lệ', enabled: true },
      ],
      denied_actions: ['sửa dữ liệu gốc'],
      limits: {},
      change_note: null,
      status: 'deployed',
      tools: [{ tool: 'query', permission_level: 'read', requires_checkpoint: false }],
      created_at: '2026-09-20T02:00:00Z',
    },
    triggers: [
      {
        id: `trg-${agent.id}`,
        kind: 'schedule',
        cron: null,
        event_type: null,
        condition: {},
        enabled: true,
        description: agent.trigger_text ?? '',
      },
    ],
  };
}

const atToday = (h: number, m: number) => {
  const d = new Date();
  d.setHours(h, m, 0, 0);
  return d.toISOString();
};
const daysAgo = (n: number) => new Date(Date.now() - n * 86_400_000).toISOString();

/** "P13 · Agent · Bộ nhớ" (2310:20345): what Agent Phân tích remembers. */
function memoriesFixture(): AgentMemory[] {
  const base = {
    agent_id: 'agent-analysis',
    user_id: null,
    use_count: 0,
    created_at: '2026-09-28T02:00:00Z',
    expiry: 'days_90' as const,
  };
  return [
    {
      ...base,
      id: 'mem-1',
      scope: 'data_space',
      kind: 'decision',
      content: 'Khi giải thích nợ xấu, tách riêng khoản tái cơ cấu chưa điều chỉnh',
      expiry: 'until_wrong_2',
      source_kind: 'hitl',
      status: 'active',
      use_count: 4,
      source_text: 'Đỗ Hải Yến đóng cảnh báo #A-2291 là báo nhầm, 08:05',
      scope_text: 'Data Space',
      last_used_at: atToday(10, 20),
    },
    {
      ...base,
      id: 'mem-2',
      scope: 'data_space',
      kind: 'domain_context',
      content: '“Miền Bắc” gồm DH Bắc Bộ, ĐB sông Hồng, Trung du',
      source_kind: 'hitl',
      status: 'active',
      use_count: 9,
      source_text: 'Phạm Đức Long sửa cách hiểu, 02/10',
      scope_text: 'Toàn tổ chức',
      last_used_at: daysAgo(1),
    },
    {
      ...base,
      id: 'mem-3',
      scope: 'user',
      user_id: OWNER.id,
      kind: 'preference',
      content: 'Báo cáo cho Ban điều hành: tối đa 3 ý, số làm tròn 2 chữ số',
      source_kind: 'manual',
      status: 'active',
      use_count: 2,
      source_text: 'Đỗ Hải Yến, 28/09',
      scope_text: 'Riêng Đỗ Hải Yến',
      last_used_at: new Date(2026, 9, 6, 9, 0).toISOString(),
    },
    {
      ...base,
      id: 'mem-4',
      scope: 'data_space',
      kind: 'preference',
      content: 'Kỳ so sánh mặc định là tháng trước, không phải cùng kỳ năm trước',
      source_kind: 'run',
      status: 'pending_review',
      source_text: 'Tự học từ 12 phiên',
      scope_text: 'Data Space',
      last_used_at: null,
    },
  ];
}

/** "v3.1 · Chi tiết · Kết quả chạy thử agent" (2072:4944), the drawer. */
function finishedTestRun<T extends TestRun>(run: T): T {
  return {
    ...run,
    status: 'succeeded',
    cost: '9200',
    finished_at: new Date().toISOString(),
    test_steps: [
      { title: 'Tính NPL theo vùng tuần 40', detail: '7 vùng · 2,1 s', state: 'done' },
      { title: 'Phát hiện DH Bắc Bộ +0,34 điểm', detail: 'Vượt ngưỡng 0,3', state: 'done' },
      {
        title: 'Hỏi: có tính khoản vay tái cơ cấu?',
        detail: 'Người thử trả lời: có',
        state: 'asked',
      },
      { title: 'Tìm nguyên nhân · đối chiếu số đã nộp', detail: 'Khớp 100%', state: 'done' },
      { title: 'Soạn tóm tắt Teams (không gửi)', detail: '182 từ · 1 biểu đồ', state: 'done' },
    ],
    test_report: {
      completed: true,
      human_questions: 1,
      policy_violations: 0,
      eval_passed: 11,
      eval_total: 12,
      data_text: 'Trên dữ liệu tuần 40',
      preview: {
        label: 'Tin nhắn Teams sẽ gửi',
        text: 'NPL bán lẻ Duyên hải Bắc Bộ tăng 0,34 điểm trong tuần 40, chủ yếu từ vay tiêu dùng không TSBĐ. Số liệu khớp báo cáo đã nộp. Chi tiết trong phiên “Theo dõi tuần 40”.',
      },
      failures: [
        '1 tình huống không đạt: tuần có ngày nghỉ lễ, agent so với tuần trước thay vì cùng số ngày làm việc.',
      ],
    },
  };
}

/** The api stores a date; the mock keeps the screen's choice (30 or 90 days, or never). */
const expiryOf = (expiresAt: string | null): AgentMemory['expiry'] => {
  if (!expiresAt) return 'never';
  const days = (new Date(expiresAt).getTime() - Date.now()) / 86_400_000;
  return days <= 45 ? 'days_30' : 'days_90';
};

export function createAgentBuilderHandlers() {
  const team = agentsFixture();
  const agents = new Map<string, AgentDetail>(
    team.map((agent) => [
      agent.id,
      {
        ...readAgent(agent),
        ...(agent.id === 'agent-reconcile' ? reconcileSetup(agent) : genericSetup(agent)),
        owner: OWNER,
      },
    ]),
  );
  let memories = memoriesFixture();
  /** GET /v1/agents/{id} as the api sends it (AgentView), with the PROPOSAL triggers and owner. */
  const wire = (agent: AgentDetail) => ({ ...agent, current_config: agent.config });
  const revisions = new Map<string, number>();
  const etagOf = (id: string) => `"${id}-${revisions.get(id) ?? 0}"`;
  const testRuns = new Map<string, TestRun & { goal: string | null }>();
  const templates = new Map<string, TemplateView>(templatesFixture().map((t) => [t.id, t]));
  const templateRevisions = new Map<string, number>();
  const templateEtag = (id: string) => `"tpl-${id}-${templateRevisions.get(id) ?? 0}"`;
  const summary = ({
    config: _config,
    skills: _skills,
    from_agent_id: _from,
    ...rest
  }: TemplateView) => rest;
  let seq = 0;
  const evalRuns = new Set<string>();

  return [
    http.get('*/v1/agent-templates', ({ request }) => {
      const query = new URL(request.url).searchParams;
      const q = query.get('q')?.toLowerCase();
      const source = query.get('source');
      const all = [...templates.values()];
      const items = all
        .filter((t) => !source || t.source === source)
        .filter((t) => !q || `${t.name} ${t.description ?? ''}`.toLowerCase().includes(q))
        .map(summary);
      return HttpResponse.json({
        items,
        next_page_token: '',
        counts: {
          builtin: all.filter((t) => t.source === 'builtin').length,
          org: all.filter((t) => t.source === 'org').length,
        },
      });
    }),

    http.get('*/v1/agent-templates/:id', ({ params }) => {
      const template = templates.get(String(params.id));
      return template
        ? HttpResponse.json(template, { headers: { ETag: templateEtag(template.id) } })
        : problem(404, 'not_found', 'Không tìm thấy mẫu agent.');
    }),

    http.patch('*/v1/agent-templates/:id', async ({ params, request }) => {
      const template = templates.get(String(params.id));
      if (!template) return problem(404, 'not_found', 'Không tìm thấy mẫu agent.');
      if (template.source === 'builtin')
        return problem(409, 'invalid_state', 'Mẫu có sẵn không đổi được.');
      const sent = request.headers.get('If-Match');
      if (!sent) return problem(428, 'precondition_required', 'Cần If-Match.');
      if (sent !== templateEtag(template.id))
        return problem(412, 'precondition_failed', 'Mẫu đã đổi; tải lại rồi thử lại.');
      const body = (await request.json()) as { name?: string | null; description?: string | null };
      const next = {
        ...template,
        ...(body.name ? { name: body.name } : {}),
        ...('description' in body ? { description: body.description ?? null } : {}),
        updated_at: new Date().toISOString(),
      };
      templates.set(template.id, next);
      templateRevisions.set(template.id, (templateRevisions.get(template.id) ?? 0) + 1);
      return HttpResponse.json(next, { headers: { ETag: templateEtag(template.id) } });
    }),

    http.delete('*/v1/agent-templates/:id', ({ params }) => {
      const template = templates.get(String(params.id));
      if (!template) return problem(404, 'not_found', 'Không tìm thấy mẫu agent.');
      if (template.source === 'builtin')
        return problem(409, 'invalid_state', 'Mẫu có sẵn không xoá được.');
      templates.delete(template.id);
      return new HttpResponse(null, { status: 204 });
    }),

    http.post('*/v1/agents/:id\\:save-as-template', async ({ params, request }) => {
      const agent = agents.get(String(params.id));
      if (!agent?.config) return problem(404, 'not_found', 'Không tìm thấy agent.');
      const body = (await request.json()) as {
        name?: string | null;
        description?: string | null;
      };
      const now = new Date().toISOString();
      const { goal, autonomy, checkpoints, denied_actions, tools, skill_ids, limits } =
        agent.config;
      const template: TemplateView = {
        id: `00000000-0000-4000-8000-${String(++seq).padStart(12, '0')}`,
        name: body.name?.trim() || agent.name,
        description: body.description ?? goal,
        kind: agent.kind,
        source: 'org',
        skill_count: skill_ids.length,
        use_count: 0,
        can_edit: true,
        can_delete: true,
        created_at: now,
        created_by: OWNER.name,
        updated_at: now,
        from_agent_id: agent.id,
        skills: skill_ids.map((id) => ({ id, name: skillName(id), visible: true })),
        config: { goal, autonomy, checkpoints, denied_actions, tools, skill_ids, limits },
      };
      templates.set(template.id, template);
      return HttpResponse.json(template, { status: 201 });
    }),

    http.post('*/v1/agents/:id\\:copy', async ({ params, request }) => {
      const source = agents.get(String(params.id));
      if (!source?.config) return problem(404, 'not_found', 'Không tìm thấy agent.');
      const body = (await request.json()) as { code: string; name: string };
      if ([...agents.values()].some((a) => a.code === body.code))
        return problem(409, 'conflict', `Mã ${body.code} đã có agent khác dùng.`);
      const id = `agent-new-${++seq}`;
      const now = new Date().toISOString();
      const skipped = source.config.skill_ids.filter((skill) => RESTRICTED_SKILL.test(skill));
      const copy: AgentDetail = {
        ...source,
        id,
        code: body.code,
        name: body.name,
        status: 'draft',
        current_config_version: 1,
        template_ref: null,
        created_at: now,
        updated_at: now,
        spent_this_month: '0',
        active_runs: 0,
        waiting_runs: 0,
        owner: OWNER,
        config: {
          ...source.config,
          id: `cfg-${id}-1`,
          agent_id: id,
          version: 1,
          status: 'draft',
          created_at: now,
          skill_ids: source.config.skill_ids.filter((skill) => !RESTRICTED_SKILL.test(skill)),
        },
      };
      agents.set(id, copy);
      return HttpResponse.json({ ...wire(copy), skipped_skills: skipped }, { status: 201 });
    }),

    http.post(/\/v1\/agents:draft-from-text$/, async ({ request }) => {
      const body = (await request.json()) as DraftRequest;
      if (!body.description?.trim())
        return problem(422, 'validation_failed', 'Hãy mô tả việc bạn muốn giao.');
      // The wire is ConfigDraft: the config fields at the top, next to the proposal's own.
      const { config, ...proposal } = draftFixture();
      return HttpResponse.json({ ...config, ...proposal, out_of_scope: [] });
    }),

    http.post('*/v1/agents', async ({ request }) => {
      const body = (await request.json()) as Pick<AgentDraft, 'code' | 'name' | 'kind'> & {
        config: ConfigInput;
        template_ref?: string | null;
      };
      const template = body.template_ref ? templates.get(body.template_ref) : undefined;
      if (body.template_ref && !template)
        return problem(404, 'not_found', 'Không tìm thấy mẫu agent.');
      if (template && template.kind !== body.kind)
        return problem(422, 'validation_failed', 'Loại agent không khớp với mẫu.', [
          { field: 'kind', message: `Mẫu này dành cho agent loại ${template.kind}.` },
        ]);
      if (!body.name?.trim() || !body.config?.goal?.trim())
        return problem(422, 'validation_failed', 'Agent cần tên và mục tiêu.');
      if ([...agents.values()].some((a) => a.code === body.code))
        return problem(409, 'conflict', `Mã ${body.code} đã có agent khác dùng.`);
      const id = `agent-new-${++seq}`;
      const now = new Date().toISOString();
      const detail: AgentDetail = {
        id,
        data_space_id: team[0].data_space_id,
        account_user_id: `u-${id}`,
        owner_user_id: OWNER.id,
        can_manage: true,
        current_config_version: 1,
        template_ref: body.template_ref ?? null,
        created_at: now,
        updated_at: now,
        code: body.code,
        name: body.name,
        kind: body.kind,
        status: 'draft',
        paused_reason: null,
        monthly_budget: null,
        spent_this_month: '0',
        active_runs: 0,
        waiting_runs: 0,
        goal: body.config.goal,
        now: { text: 'Chưa kích hoạt', tone: 'normal' },
        trigger_text: null,
        permission_text: 'Đọc · đề xuất',
        runs_7d: { count: 0, needs_approval_pct: 0, errors: 0 },
        config: {
          data_scope: {},
          data_scope_text: '',
          skill_ids: [],
          limits: {},
          ...body.config,
          change_note: body.config.change_note ?? null,
          id: `cfg-${id}-1`,
          agent_id: id,
          version: 1,
          status: 'draft',
          created_at: now,
        },
        // AgentCreate has no triggers; they come in the PUT that follows.
        triggers: [],
        owner: OWNER,
      };
      agents.set(id, detail);
      return HttpResponse.json(wire(detail), { status: 201 });
    }),

    http.get('*/v1/agents/:id', ({ params }) => {
      const agent = agents.get(String(params.id));
      return agent
        ? HttpResponse.json(wire(agent), { headers: { ETag: etagOf(agent.id) } })
        : problem(404, 'not_found', 'Không tìm thấy agent.');
    }),

    // Name and monthly budget only; the ETag changes with every change, as the api's does.
    http.patch('*/v1/agents/:id', async ({ params, request }) => {
      const agent = agents.get(String(params.id));
      if (!agent) return problem(404, 'not_found', 'Không tìm thấy agent.');
      const sent = request.headers.get('If-Match');
      if (!sent) return problem(428, 'precondition_required', 'Cần If-Match.');
      if (sent !== etagOf(agent.id))
        return problem(412, 'precondition_failed', 'Agent đã đổi; tải lại rồi thử lại.');
      const body = (await request.json()) as {
        name?: string | null;
        monthly_budget?: string | null;
        suggested_questions?: string[];
      };
      const asked = body.suggested_questions;
      if (
        asked &&
        (asked.length > 6 ||
          asked.some((q) => q.trim() === '' || q.length > 300) ||
          new Set(asked).size !== asked.length)
      )
        return problem(422, 'validation_error', 'Câu hỏi gợi ý không hợp lệ.');
      const next = {
        ...agent,
        ...(body.name ? { name: body.name } : {}),
        ...('monthly_budget' in body ? { monthly_budget: body.monthly_budget ?? null } : {}),
        ...(asked ? { suggested_questions: asked } : {}),
      };
      agents.set(agent.id, next);
      revisions.set(agent.id, (revisions.get(agent.id) ?? 0) + 1);
      return HttpResponse.json(wire(next), { headers: { ETag: etagOf(agent.id) } });
    }),

    http.post('*/v1/agents/:id/configs', async ({ params, request }) => {
      const agent = agents.get(String(params.id));
      if (!agent) return problem(404, 'not_found', 'Không tìm thấy agent.');
      const body = (await request.json()) as ConfigInput;
      if (body.autonomy === 'act_then_report')
        return problem(
          422,
          'business_rule_violated',
          'Mức “Tự làm, báo sau” cần bộ đánh giá đạt từ 95% và chủ sở hữu Data Space duyệt.',
        );
      if (!agent.config) return problem(409, 'invalid_state', 'Agent chưa có cấu hình.');
      const config: AgentConfig = {
        ...agent.config,
        ...body,
        change_note: body.change_note ?? null,
        id: `cfg-${agent.id}-${agent.config.version + 1}`,
        version: agent.config.version + 1,
        status: 'draft',
        created_at: new Date().toISOString(),
      };
      agents.set(agent.id, { ...agent, config, goal: config.goal });
      return HttpResponse.json(config, { status: 201 });
    }),

    http.put('*/v1/agents/:id/triggers', async ({ params, request }) => {
      const agent = agents.get(String(params.id));
      if (!agent) return problem(404, 'not_found', 'Không tìm thấy agent.');
      const body = (await request.json()) as { triggers: Omit<AgentTrigger, 'id'>[] };
      const triggers = body.triggers.map((t, i) => ({ ...t, id: `trg-${agent.id}-${i}` }));
      agents.set(agent.id, {
        ...agent,
        triggers,
        trigger_text: triggers.map((t) => t.description).join(' · '),
      });
      return page(triggers);
    }),

    http.post('*/v1/agents/:id/test-runs', async ({ params, request }) => {
      const agent = agents.get(String(params.id));
      if (!agent) return problem(404, 'not_found', 'Không tìm thấy agent.');
      const { config_version, goal } = (await request.json()) as {
        config_version?: number;
        goal?: string | null;
      };
      const open = [...testRuns.values()].some(
        (r) => r.agent_id === agent.id && ['queued', 'planning', 'running'].includes(r.status),
      );
      if (open)
        return problem(409, 'invalid_state', 'Agent đang có một lượt chạy thử.', [
          { field: 'run_id', message: 'Agent đang có một lượt chạy thử; đợi lượt đó xong.' },
        ]);
      const run: TestRun & { goal: string | null } = {
        id: `test-run-${++seq}`,
        agent_id: agent.id,
        agent_name: agent.name,
        config_version: config_version ?? agent.current_config_version ?? 1,
        status: 'running',
        cost: '0',
        started_at: new Date().toISOString(),
        finished_at: null,
        is_test: true,
        goal: goal ?? null,
        test_steps: [],
        test_report: null,
      };
      testRuns.set(run.id, run);
      return HttpResponse.json(
        { id: run.id, status: run.status, poll_after_ms: 1000 },
        { status: 202, headers: { Location: `/v1/runs/${run.id}` } },
      );
    }),

    // Only the test runs made here; a list without ?is_test falls through to handlers.ts.
    http.get('*/v1/runs', ({ request }) => {
      const query = new URL(request.url).searchParams;
      if (query.get('is_test') !== 'true') return undefined;
      const agentId = query.get('agent_id');
      const items = [...testRuns.values()]
        .filter((r) => !agentId || r.agent_id === agentId)
        .reverse()
        .map((r) => ({
          id: r.id,
          agent_id: r.agent_id,
          data_space_id: team[0].data_space_id,
          config_version: r.config_version,
          status: r.status,
          trigger_kind: 'test',
          trigger_ref: null,
          current_step: null,
          cost: r.cost,
          tokens: 0,
          depth: 0,
          is_test: true,
          parent_run_id: null,
          initiated_by: null,
          as_of: null,
          goal: r.goal,
          started_at: r.started_at,
          finished_at: r.finished_at,
          created_at: r.started_at,
          hitl_count: 0,
        }));
      return page(items);
    }),

    // Test runs only; any other id falls through to the run handlers of handlers.ts.
    http.get('*/v1/runs/:id', ({ params }) => {
      const run = testRuns.get(String(params.id));
      if (!run) return undefined;
      const done = finishedTestRun(run);
      testRuns.set(run.id, done);
      return HttpResponse.json(done);
    }),

    // UC-13-04: the eval worker scores the version against the Data Space's set and passes it.
    http.get('*/v1/agents/:id/configs', ({ params }) => {
      const agent = agents.get(String(params.id));
      return agent?.config ? page([agent.config]) : undefined;
    }),
    http.post('*/v1/agents/:id/eval-runs', async ({ params }) => {
      const agent = agents.get(String(params.id));
      if (!agent?.config) return problem(404, 'not_found', 'Không tìm thấy agent.');
      const runId = `er-builder-${++seq}`;
      agents.set(agent.id, {
        ...agent,
        config: { ...agent.config, status: 'passed' },
      });
      evalRuns.add(runId);
      return HttpResponse.json(
        { id: runId, status: 'queued', poll_after_ms: 10 },
        { status: 202, headers: { Location: `/v1/eval-runs/${runId}` } },
      );
    }),
    http.get('*/v1/eval-runs/:id', ({ params }) =>
      evalRuns.has(String(params.id))
        ? HttpResponse.json({
            id: params.id,
            eval_set_id: 'eval-credit-risk',
            subject_version: 'v1',
            trigger: 'deploy',
            trigger_ref: null,
            item_count: 120,
            passed: 118,
            failed: 2,
            correct_refusals: 0,
            pass_rate: 0.9833,
            baseline_run_id: null,
            baseline: null,
            regressions: 0,
            status: 'completed',
            started_at: new Date().toISOString(),
            finished_at: new Date().toISOString(),
            created_at: new Date().toISOString(),
            results: [],
          })
        : undefined,
    ),

    http.post('*/v1/agents/:id/deployments', async ({ params, request }) => {
      const agent = agents.get(String(params.id));
      if (!agent) return problem(404, 'not_found', 'Không tìm thấy agent.');
      const { config_version, traffic_pct } = (await request.json()) as {
        config_version: number;
        traffic_pct: number;
      };
      return HttpResponse.json(
        {
          id: `dep-${++seq}`,
          agent_id: agent.id,
          config_version,
          traffic_pct,
          status: 'pending_approval',
        },
        { status: 201 },
      );
    }),

    http.get('*/v1/agents/:id/memories', ({ params }) =>
      page(memories.filter((m) => m.agent_id === params.id || m.agent_id === null)),
    ),

    http.post('*/v1/agents/:id/memories', async ({ params, request }) => {
      const body = (await request.json()) as Omit<NewMemory, 'expiry'> & {
        expires_at: string | null;
      };
      if (!body.content?.trim())
        return problem(422, 'validation_failed', 'Ghi nhớ không được để trống.');
      // BR-76: no personal data; a long digit run stands in for an account or ID number.
      if (/\d{9,}/.test(body.content))
        return problem(
          422,
          'business_rule_violated',
          'Ghi nhớ không được chứa dữ liệu cá nhân như số tài khoản.',
        );
      const memory: AgentMemory = {
        id: `mem-new-${++seq}`,
        agent_id: String(params.id),
        scope: body.scope,
        user_id: body.user_id ?? null,
        kind: body.kind,
        content: body.content.trim(),
        source_kind: 'manual',
        // A Data Space memory waits for the Data Space owner.
        status: body.scope === 'data_space' ? 'pending_review' : 'active',
        use_count: 0,
        created_at: new Date().toISOString(),
        source_text: `${OWNER.name}, vừa thêm`,
        scope_text: { agent: 'Agent này', user: `Riêng ${OWNER.name}`, data_space: 'Data Space' }[
          body.scope
        ],
        last_used_at: null,
        expiry: expiryOf(body.expires_at),
      };
      memories = [memory, ...memories];
      return HttpResponse.json(memory, { status: 201 });
    }),

    http.patch('*/v1/memories/:id', async ({ params, request }) => {
      const found = memories.find((m) => m.id === params.id);
      if (!found) return problem(404, 'not_found', 'Không tìm thấy ghi nhớ.');
      const body = (await request.json()) as { content: string; expires_at: string | null };
      if (!body.content?.trim())
        return problem(422, 'validation_failed', 'Ghi nhớ không được để trống.');
      if (/\d{9,}/.test(body.content))
        return problem(
          422,
          'business_rule_violated',
          'Ghi nhớ không được chứa dữ liệu cá nhân như số tài khoản.',
        );
      const updated: AgentMemory = {
        ...found,
        content: body.content.trim(),
        expiry: expiryOf(body.expires_at),
      };
      memories = memories.map((m) => (m.id === found.id ? updated : m));
      return HttpResponse.json(updated);
    }),

    http.delete('*/v1/memories/:id', ({ params }) => {
      if (!memories.some((m) => m.id === params.id))
        return problem(404, 'not_found', 'Không tìm thấy ghi nhớ.');
      memories = memories.filter((m) => m.id !== params.id);
      return new HttpResponse(null, { status: 204 });
    }),
  ];
}
