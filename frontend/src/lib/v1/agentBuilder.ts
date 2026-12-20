import { nameCode } from '../nameCode';
import { readAgent } from './api';
import { type Page, V1Error, api, ok, okAs } from './client';
import { unusableSkillsText } from './agentTemplates';
import type { components } from './schema';
import type { AgentDef, AgentRun, AgentWire } from './types';
import { startEvalRun } from './agentControl';
import { getMe, type Me } from './me';
import { formatDate, formatDuration } from '../formatVN';

/*
 * P13 agent authoring on the v1 API ("Đặc tả API" A2/A3, group Agent; tables agent.agent_config,
 * agent_tool, agent_trigger, agent_memory of tab 3): draft a config from words (UC-13-01), save
 * config versions and triggers (UC-13-02/03), test-run a version (UC-13-04), deploy it
 * (UC-13-05) and manage the agent's memory (UC-13-07).
 *
 * Fields marked PROPOSAL are what the screens need and the spec does not have yet. The api's
 * shapes (schema.ts) are read into the screens' here; a missing PROPOSAL field gets a value
 * derived from what the api sent, or is left empty.
 */

type Schemas = components['schemas'];

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

type Uuid = string;
type Timestamp = string;

export type Autonomy = 'suggest_only' | 'propose_approve' | 'act_then_report';
export type ConfigStatus = 'draft' | 'testing' | 'passed' | 'deployed' | 'superseded';

/** agent.agent_tool */
export interface AgentTool {
  tool: string;
  permission_level: 'read' | 'write_derived' | 'send_external';
  requires_checkpoint: boolean;
  /** Ids the tool may act on; kept as read so a save does not widen the tool. */
  allowed_targets?: Uuid[] | null;
}

/** One "Agent phải dừng và hỏi khi" condition (agent_config.checkpoints item). */
export interface Checkpoint {
  id: string;
  /** PROPOSAL: the condition in words; the spec stores checkpoints as free jsonb. */
  text: string;
  enabled: boolean;
  /** Stored as the plain string the worker matches by name ("before_write_derived"). */
  asText?: boolean;
}

/** agent.agent_config: one version; editing always makes a new one (BR-69). */
export interface AgentConfig {
  id: Uuid;
  agent_id: Uuid;
  version: number;
  goal: string;
  data_scope: Record<string, unknown>;
  skill_ids: Uuid[];
  autonomy: Autonomy;
  checkpoints: Checkpoint[];
  denied_actions: string[];
  limits: Record<string, number>;
  /** Which model runs each task; the page does not edit it, a save sends it back. */
  model_by_task?: Record<string, unknown>;
  change_note: string | null;
  status: ConfigStatus;
  tools: AgentTool[];
  created_at: Timestamp;
  /** PROPOSAL: data_scope in words, "mart.credit_risk, Core banking (chỉ đọc)". */
  data_scope_text: string;
}

export type TriggerKind = 'schedule' | 'event' | 'threshold' | 'agent_call' | 'manual';

/** agent.agent_trigger */
export interface AgentTrigger {
  id: Uuid;
  kind: TriggerKind;
  cron: string | null;
  event_type: string | null;
  condition: Record<string, unknown>;
  enabled: boolean;
  /** The condition in words for the table: the mock's PROPOSAL wording, else cron or event. */
  description: string;
  /**
   * What the trigger was saved with that the table does not show; sent back unchanged on PUT.
   * readTrigger always sets it; a trigger made on the page (a draft) takes the api's defaults.
   */
  kept?: Pick<Schemas['TriggerIn'], 'work_calendar_id' | 'min_interval' | 'no_overlap' | 'combine'>;
}

/** GET /v1/agents/{id}: AgentDef with its running config and triggers. */
export interface AgentDetail extends AgentDef {
  /** "Kèm phiên bản cấu hình đang chạy": the latest version, the one the page edits. */
  config: AgentConfig | null;
  /**
   * PROPOSAL: the spec has PUT /triggers but no read; the detail carries them. null when the api
   * did not send them: the rows are unknown (AgentView.trigger_text says them in words), so
   * nothing may PUT a set that would replace rows it never read.
   */
  triggers: AgentTrigger[] | null;
  /** PROPOSAL: whose permissions the agent runs under (BR-147: the owner); '' when not known. */
  owner: { id: Uuid; name: string };
}

/* ─── UC-13-01: draft from a description ─────────────────────────────── */

export interface DraftRequest {
  description: string;
  template_ref?: string;
}

export type DraftField =
  | 'name'
  | 'goal'
  | 'trigger'
  | 'data'
  | 'skills'
  | 'recipients'
  | 'allowed'
  | 'checkpoints';

/** PROPOSAL: one row of "Agent hiểu như sau", with a flag when the user should look at it. */
export interface DraftLine {
  field: DraftField;
  label: string;
  text: string;
  flag: string | null;
}

/**
 * POST /v1/agents:draft-from-text. The spec returns an AgentConfig "phần vượt quyền chủ sở hữu
 * được đánh dấu"; PROPOSAL: the name, kind and triggers of the new agent, the readable lines and
 * a warning sentence (uncertified data) come along so the screen can show them before saving.
 */
export interface AgentDraft {
  name: string;
  code: string;
  kind: AgentDef['kind'];
  config: Omit<AgentConfig, 'id' | 'agent_id' | 'version' | 'status' | 'created_at'>;
  triggers: Omit<AgentTrigger, 'id'>[];
  lines: DraftLine[];
  warning: string | null;
}

/* ─── UC-13-04: test run ──────────────────────────────────────────────── */

/**
 * PROPOSAL: the report of a test run (agent_run with is_test), for the "Chạy thử" drawer:
 * the four checks on top, what would have been sent, and the failed test cases.
 */
export interface TestReport {
  completed: boolean;
  human_questions: number;
  policy_violations: number;
  /** The test suite's result; null when the run was not scored against one (the api's never is). */
  eval_passed: number | null;
  eval_total: number | null;
  preview: { label: string; text: string } | null;
  failures: string[];
  /** Where the run read its data, "Trên dữ liệu tuần 40". */
  data_text: string;
}

/** PROPOSAL: one step told for the drawer ("Agent đã làm"). */
export interface TestStep {
  title: string;
  detail: string;
  state: 'done' | 'asked' | 'error';
}

export interface TestRun extends Pick<
  AgentRun,
  'id' | 'agent_id' | 'config_version' | 'status' | 'cost' | 'started_at' | 'finished_at'
> {
  is_test: true;
  /** PROPOSAL: the agent's name, for the drawer title. */
  agent_name: string;
  /** PROPOSAL */
  test_steps: TestStep[];
  /** PROPOSAL: null until the run finishes. */
  test_report: TestReport | null;
}

/** agent.agent_deployment */
interface AgentDeployment {
  id: Uuid;
  agent_id: Uuid;
  config_version: number;
  traffic_pct: number;
  status: 'pending_approval' | 'rolling' | 'completed' | 'rolled_back' | 'cancelled';
}

/* ─── UC-13-07: memory ────────────────────────────────────────────────── */

export type MemoryScope = 'agent' | 'user' | 'data_space';

/**
 * PROPOSAL: when a memory stops applying ("Hạn" of "Hộp thoại · addMemory" 2095:8909): after 30 or
 * 90 days, once people correct the agent twice where it applied, or never.
 */
export type MemoryExpiry = 'days_30' | 'days_90' | 'until_wrong_2' | 'never';

/** agent.agent_memory */
export interface AgentMemory {
  id: Uuid;
  agent_id: Uuid | null;
  scope: MemoryScope;
  user_id: Uuid | null;
  kind: 'decision' | 'preference' | 'data_insight' | 'domain_context';
  content: string;
  source_kind: 'hitl' | 'run' | 'manual';
  status: 'pending_review' | 'active' | 'disabled' | 'conflict';
  use_count: number;
  created_at: Timestamp;
  /** PROPOSAL: where it came from, in words ("Phạm Đức Long sửa cách hiểu, 02/10"). */
  source_text: string;
  /** PROPOSAL: the scope in words ("Riêng Đỗ Hải Yến", "Toàn tổ chức"). */
  scope_text: string;
  /** PROPOSAL: the last run that used it; null when never used. */
  last_used_at: Timestamp | null;
  /** PROPOSAL: see MemoryExpiry. */
  expiry: MemoryExpiry;
}

export interface NewMemory {
  scope: MemoryScope;
  kind: AgentMemory['kind'];
  content: string;
  user_id?: Uuid;
  /** PROPOSAL: defaults to days_90 when omitted. */
  expiry?: MemoryExpiry;
}

/** What "Hộp thoại · editMemory" (2095:8961) changes; the api keeps the scope (MemoryPatch). */
export type MemoryPatch = Pick<AgentMemory, 'content' | 'expiry'>;

/* ─── Reading the api's shapes ───────────────────────────────────────── */

/** agent_config.checkpoints is free jsonb: a sentence, or {id, text, enabled}. */
const readCheckpoints = (raw: unknown): Checkpoint[] =>
  (Array.isArray(raw) ? raw : []).flatMap((c, i): Checkpoint[] =>
    typeof c === 'string'
      ? [{ id: `cp-${i}`, text: c, enabled: true, asText: true }]
      : isRecord(c) && typeof c.text === 'string'
        ? [
            {
              id: typeof c.id === 'string' ? c.id : `cp-${i}`,
              text: c.text,
              enabled: c.enabled !== false,
            },
          ]
        : [],
  );

/** The data scope in words when the PROPOSAL `data_scope_text` is missing: its keys and values. */
const scopeText = (scope: Record<string, unknown>) =>
  Object.entries(scope)
    .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(', ') : String(v)}`)
    .join(' · ');

type ConfigWire = (Schemas['ConfigView'] | Schemas['ConfigDraft']) & { data_scope_text?: string };

function readConfigFields(raw: ConfigWire) {
  const scope = isRecord(raw.data_scope) ? raw.data_scope : {};
  return {
    goal: raw.goal,
    data_scope: scope,
    data_scope_text: raw.data_scope_text ?? scopeText(scope),
    skill_ids: raw.skill_ids,
    autonomy: raw.autonomy as Autonomy,
    checkpoints: readCheckpoints(raw.checkpoints),
    denied_actions: raw.denied_actions,
    limits: (isRecord(raw.limits) ? raw.limits : {}) as Record<string, number>,
    model_by_task: isRecord(raw.model_by_task) ? raw.model_by_task : {},
    tools: (raw.tools ?? []).map((t) => ({
      tool: t.tool,
      permission_level: t.permission_level as AgentTool['permission_level'],
      requires_checkpoint: t.requires_checkpoint ?? false,
      allowed_targets: t.allowed_targets ?? null,
    })),
  };
}

const readConfig = (raw: Schemas['ConfigView'] & { data_scope_text?: string }): AgentConfig => ({
  ...readConfigFields(raw),
  id: raw.id,
  agent_id: raw.agent_id,
  version: raw.version,
  change_note: raw.change_note,
  status: raw.status as ConfigStatus,
  created_at: raw.created_at,
});

export const readTrigger = (
  raw: Partial<Schemas['TriggerView']> &
    Pick<Schemas['TriggerView'], 'id' | 'kind'> & { description?: string },
): AgentTrigger => ({
  id: raw.id,
  kind: raw.kind as TriggerKind,
  cron: raw.cron ?? null,
  event_type: raw.event_type ?? null,
  condition: isRecord(raw.condition) ? raw.condition : {},
  enabled: raw.enabled ?? true,
  description: raw.description ?? raw.cron ?? raw.event_type ?? raw.kind,
  kept: {
    work_calendar_id: raw.work_calendar_id ?? null,
    min_interval: raw.min_interval ?? null,
    no_overlap: raw.no_overlap ?? true,
    combine: (raw.combine as Schemas['TriggerIn']['combine']) ?? 'any',
  },
});

/**
 * PUT /v1/agents/{id}/triggers replaces the whole set, so every trigger the agent has goes
 * back with every field it was read with (GET /v1/agents/{id} carries them); only what the
 * page edits (cron, enabled) differs.
 */
export const saveTriggers = async (id: string, triggers: Omit<AgentTrigger, 'id'>[]) =>
  (
    await ok<Page<Schemas['TriggerView']>>(
      api.PUT('/v1/agents/{id}/triggers', {
        params: { path: { id } },
        body: {
          triggers: triggers.map((t) => ({
            kind: t.kind,
            cron: t.cron,
            work_calendar_id: t.kept?.work_calendar_id ?? null,
            event_type: t.event_type,
            condition: t.condition,
            min_interval: t.kept?.min_interval ?? null,
            no_overlap: t.kept?.no_overlap ?? true,
            combine: t.kept?.combine ?? 'any',
            enabled: t.enabled,
          })),
        },
      }),
    )
  ).items.map(readTrigger);

/** PROPOSAL: the triggers and the owner's name come with the detail; the api has neither read. */
type AgentDetailWire = Schemas['AgentView'] &
  Pick<AgentWire, 'goal' | 'now' | 'trigger_text' | 'permission_text' | 'runs_7d'> & {
    current_config?: (Schemas['ConfigView'] & { data_scope_text?: string }) | null;
    triggers?: Schemas['TriggerView'][];
    owner?: { id: Uuid; name: string };
  };

const readAgentDetail = (raw: AgentDetailWire, viewer?: Me | null): AgentDetail => ({
  ...readAgent(raw),
  config: raw.current_config ? readConfig(raw.current_config) : null,
  triggers: raw.triggers ? raw.triggers.map(readTrigger) : null,
  // Only the viewer's own name is readable without the admin directory.
  owner: raw.owner ?? {
    id: raw.owner_user_id,
    name: viewer?.id === raw.owner_user_id ? viewer.display_name : '',
  },
});

const LINE_LABEL: Record<DraftField, string> = {
  name: 'Tên',
  goal: 'Mục tiêu',
  trigger: 'Khi nào chạy',
  data: 'Dữ liệu',
  skills: 'Kỹ năng',
  recipients: 'Gửi cho',
  allowed: 'Được làm',
  checkpoints: 'Dừng và hỏi khi',
};

const PERMISSION_TEXT: Record<AgentTool['permission_level'], string> = {
  read: 'đọc',
  write_derived: 'ghi bảng dẫn xuất',
  send_external: 'gửi ra ngoài',
};

type DraftWire = Schemas['ConfigDraft'] &
  Partial<Pick<AgentDraft, 'name' | 'code' | 'kind' | 'lines' | 'warning'>> & {
    triggers?: AgentDraft['triggers'];
    data_scope_text?: string;
  };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** What lies outside the owner's rights; a skill they cannot see is a uuid, counted, never named. */
function outOfScopeText(outOfScope: string[]): string | null {
  const skills = outOfScope.filter((item) => UUID.test(item)).length;
  const parts = [
    ...outOfScope.filter((item) => !UUID.test(item)),
    ...(skills > 0 ? [unusableSkillsText(skills)] : []),
  ];
  return parts.length > 0 ? `Ngoài quyền của bạn: ${parts.join(', ')}.` : null;
}

/**
 * The api drafts the config only (ConfigDraft). The name, code and kind of the new agent and the
 * "Agent hiểu như sau" lines are PROPOSAL; without them they come from the description and the
 * drafted config, and what lies outside the owner's rights becomes the warning.
 */
function readDraft(raw: DraftWire, description: string): AgentDraft {
  const config = { ...readConfigFields(raw), change_note: null };
  const name = raw.name ?? description.trim().split(/[.\n]/)[0].slice(0, 80);
  const line = (field: DraftField, text: string): DraftLine => ({
    field,
    label: LINE_LABEL[field],
    text,
    flag: null,
  });
  const lines =
    raw.lines ??
    [
      line('name', name),
      line('goal', config.goal),
      line('data', config.data_scope_text),
      line(
        'allowed',
        config.tools.map((t) => `${t.tool} (${PERMISSION_TEXT[t.permission_level]})`).join(', '),
      ),
      line('checkpoints', config.checkpoints.map((c) => c.text).join('; ')),
    ].filter((l) => l.text);
  return {
    name,
    code: raw.code ?? nameCode(name, 'AGENT', { upper: true }),
    kind: raw.kind ?? 'custom',
    config,
    triggers: raw.triggers ?? [],
    lines,
    warning: raw.warning ?? outOfScopeText(raw.out_of_scope),
  };
}

/** The free-text lines: name, goal and checkpoints; the others are structured and edited after creation. */
export const EDITABLE_FIELDS: readonly DraftField[] = ['name', 'goal', 'checkpoints'];

/** The draft as the person corrected it: what createAgent sends, and what the rows show. */
export function applyCorrections(
  draft: AgentDraft,
  corrections: Partial<Record<DraftField, string>>,
): AgentDraft {
  const edits = Object.entries(corrections).filter(([field]) =>
    EDITABLE_FIELDS.includes(field as DraftField),
  ) as [DraftField, string][];
  if (edits.length === 0) return draft;
  const text = Object.fromEntries(edits) as Partial<Record<DraftField, string>>;
  const checkpoints = text.checkpoints
    ?.split(';')
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part, index) => ({
      id: draft.config.checkpoints[index]?.id ?? `checkpoint-${index + 1}`,
      text: part,
      enabled: true,
    }));
  return {
    ...draft,
    name: text.name ?? draft.name,
    config: {
      ...draft.config,
      goal: text.goal ?? draft.config.goal,
      checkpoints: checkpoints ?? draft.config.checkpoints,
    },
    lines: draft.lines.map((line) =>
      text[line.field] === undefined ? line : { ...line, text: text[line.field] as string },
    ),
  };
}

type TestRunWire = Schemas['RunView'] &
  Partial<Pick<TestRun, 'agent_name' | 'test_steps' | 'test_report'>>;

type StepWire = Schemas['StepView'];

/** What a run that has ended ended as (worker_agent/runs.py TERMINAL). */
const ENDED = new Set(['succeeded', 'failed', 'cancelled']);

const stepTitle = (s: StepWire) => s.summary?.trim() || s.name;

/*
 * The drawer from the run itself, as worker-agent records a test run (runs.py `authority`): a tool
 * the config does not grant is a `skipped` step (a permission the agent lacked), one that would
 * write or send is a `simulated` step (what it would have done), and every question to a person
 * counts in hitl_count. A test run is not scored against the eval set, so the suite stays null.
 */
function stepsFromRun(steps: StepWire[]): TestStep[] {
  return steps.map((s) => ({
    title: stepTitle(s),
    detail: [s.name, s.duration_ms != null ? formatDuration(s.duration_ms) : null]
      .filter(Boolean)
      .join(' · '),
    state: s.status === 'skipped' || s.status === 'error' ? 'error' : 'done',
  }));
}

function reportFromRun(raw: Schemas['RunView'], steps: StepWire[]): TestReport | null {
  if (!ENDED.has(raw.status)) return null;
  const refused = steps.filter((s) => s.status === 'skipped');
  const simulated = steps.find((s) => s.status === 'simulated');
  return {
    completed: raw.status === 'succeeded',
    human_questions: raw.hitl_count,
    policy_violations: refused.length,
    eval_passed: null,
    eval_total: null,
    data_text: raw.as_of ? `Trên dữ liệu ngày ${formatDate(raw.as_of)}` : 'Trên dữ liệu hiện tại',
    preview: simulated ? { label: 'Sẽ gửi (chưa gửi)', text: stepTitle(simulated) } : null,
    failures: [...refused.map(stepTitle), ...(raw.error ? [raw.error] : [])],
  };
}

/**
 * The drawer's steps and report. A PROPOSAL `test_report` (the mock's) is taken as it is; the api
 * sends none, so they are read from the run's own steps once it has ended. The agent's name is
 * the caller's: RunView does not carry it.
 */
const readTestRun = (raw: TestRunWire, agentName = ''): TestRun => {
  const steps = raw.steps ?? [];
  return {
    id: raw.id,
    agent_id: raw.agent_id,
    config_version: raw.config_version,
    status: raw.status as TestRun['status'],
    cost: raw.cost,
    started_at: raw.started_at,
    finished_at: raw.finished_at,
    is_test: true,
    agent_name: raw.agent_name || agentName,
    test_steps: raw.test_steps ?? stepsFromRun(steps),
    test_report: raw.test_report ?? reportFromRun(raw, steps),
  };
};

const DAY = 86_400_000;

/** The PROPOSAL expiry as the api stores it: a date, or none ("until wrong twice" is not stored). */
const expiresAt = (expiry: MemoryExpiry | undefined) =>
  expiry === 'days_30'
    ? new Date(Date.now() + 30 * DAY).toISOString()
    : expiry === 'never' || expiry === 'until_wrong_2'
      ? null
      : new Date(Date.now() + 90 * DAY).toISOString();

const SCOPE_TEXT: Record<MemoryScope, string> = {
  agent: 'Riêng agent này',
  user: 'Riêng một người',
  data_space: 'Cả Data Space',
};

/** memory.source_kind in words, when the PROPOSAL sentence (who taught it, when) is not sent. */
const SOURCE_TEXT: Record<AgentMemory['source_kind'], string> = {
  hitl: 'Từ một quyết định trong mục Chờ bạn',
  run: 'Agent tự rút ra khi chạy',
  manual: 'Thêm tay',
};

type MemoryWire = Schemas['MemoryView'] &
  Partial<Pick<AgentMemory, 'source_text' | 'scope_text' | 'last_used_at' | 'expiry'>>;

function readMemory(raw: MemoryWire): AgentMemory {
  const days = raw.expires_at
    ? (new Date(raw.expires_at).getTime() - new Date(raw.created_at).getTime()) / DAY
    : null;
  return {
    id: raw.id,
    agent_id: raw.agent_id,
    scope: raw.scope as MemoryScope,
    user_id: raw.user_id,
    kind: raw.kind as AgentMemory['kind'],
    content: raw.content,
    source_kind: raw.source_kind as AgentMemory['source_kind'],
    status: raw.status as AgentMemory['status'],
    use_count: raw.use_count,
    created_at: raw.created_at,
    source_text:
      raw.source_text || SOURCE_TEXT[raw.source_kind as AgentMemory['source_kind']] || '',
    scope_text: raw.scope_text ?? SCOPE_TEXT[raw.scope as MemoryScope] ?? raw.scope,
    last_used_at: raw.last_used_at ?? null,
    expiry: raw.expiry ?? (days === null ? 'never' : days <= 45 ? 'days_30' : 'days_90'),
  };
}

/* ─── Endpoints ───────────────────────────────────────────────────────── */

export const draftAgent = async (body: DraftRequest) =>
  readDraft(
    await ok<DraftWire>(api.POST('/v1/agents:draft-from-text', { body })),
    body.description,
  );

/*
 * The config fields of ConfigCreate, written back as they were read, so a save that edits one
 * field keeps the others. Not typed as ConfigCreate: openapi-typescript reads its dict[str, Any]
 * columns as Record<string, never>.
 */
const configBody = (config: ConfigInput) => ({
  goal: config.goal,
  autonomy: config.autonomy,
  checkpoints: config.checkpoints.map(({ id, text, enabled, asText }) =>
    asText && enabled ? text : { id, text, enabled },
  ),
  denied_actions: config.denied_actions,
  tools: config.tools.map((t) => ({
    tool: t.tool,
    permission_level: t.permission_level,
    requires_checkpoint: t.requires_checkpoint,
    ...(t.allowed_targets ? { allowed_targets: t.allowed_targets } : {}),
  })),
  ...(config.data_scope ? { data_scope: config.data_scope } : {}),
  ...(config.skill_ids ? { skill_ids: config.skill_ids } : {}),
  ...(config.limits ? { limits: config.limits } : {}),
  ...(config.model_by_task ? { model_by_task: config.model_by_task } : {}),
  ...(config.change_note ? { change_note: config.change_note } : {}),
});

/**
 * POST /v1/agents: owner is the caller (BR-147); the agent starts as a draft. AgentCreate has no
 * triggers, so they follow in PUT /triggers.
 */
export const createAgent = async (draft: AgentDraft, templateRef?: string) => {
  const created = await okAs<AgentDetailWire>(
    api.POST('/v1/agents', {
      body: {
        code: draft.code,
        name: draft.name,
        kind: draft.kind,
        template_ref: templateRef,
        config: configBody(draft.config),
      },
    }),
  );
  if (draft.triggers.length > 0) await saveTriggers(created.id, draft.triggers);
  return readAgentDetail(created);
};

export const getAgent = async (id: string) => {
  const [raw, viewer] = await Promise.all([
    okAs<AgentDetailWire>(api.GET('/v1/agents/{id}', { params: { path: { id } } })),
    getMe().catch(() => null),
  ]);
  return readAgentDetail(raw, viewer);
};

export const listConfigs = async (id: string) => {
  const page = await ok<Page<Schemas['ConfigView']>>(
    api.GET('/v1/agents/{id}/configs', { params: { path: { id } } }),
  );
  return { ...page, items: page.items.map(readConfig) };
};

export type ConfigInput = Pick<
  AgentConfig,
  'goal' | 'autonomy' | 'checkpoints' | 'denied_actions' | 'tools'
> &
  Partial<Pick<AgentConfig, 'data_scope' | 'skill_ids' | 'limits' | 'model_by_task'>> & {
    change_note?: string | null;
  };

export const saveConfig = async (id: string, body: ConfigInput) =>
  readConfig(
    await ok<Schemas['ConfigView']>(
      api.POST('/v1/agents/{id}/configs', { params: { path: { id } }, body: configBody(body) }),
    ),
  );

/** 202 RunAccepted; 409 with errors[0].field "run_id" while another test run of the agent is open. */
export const startTrial = (id: string, body: { goal?: string; config_version?: number }) =>
  ok<Schemas['RunAccepted']>(
    api.POST('/v1/agents/{id}/test-runs', { params: { path: { id } }, body }),
  );

/** Starts a test run of a saved version; the drawer then reads the run. */
export const startTestRun = async (id: string, configVersion: number, agentName = '') => {
  const accepted = await startTrial(id, { config_version: configVersion });
  return getTestRun(accepted.id, agentName);
};

/** The technical view carries the steps the report is read from. */
export const getTestRun = async (runId: string, agentName = '') =>
  readTestRun(
    await ok<TestRunWire>(
      api.GET('/v1/runs/{id}', {
        params: { path: { id: runId }, query: { view: 'technical' } },
      }),
    ),
    agentName,
  );

const EVAL_WAIT_MS = 10 * 60_000;
const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

const configStatus = async (id: string, version: number) =>
  (await listConfigs(id)).items.find((c) => c.version === version)?.status;

/**
 * UC-13-04 before UC-13-05: only a version that passed its eval set is deployed (the api answers
 * 409 otherwise). The eval worker makes the run under the id the api reserved, so the run answers
 * 404 until it starts, and it moves the config to `passed` once the run is at the set's bar.
 * A Data Space without an eval set would never get a run: that is said before asking for one.
 */
const evaluateVersion = async (
  id: string,
  configVersion: number,
  wait: (ms: number) => Promise<void> = pause,
) => {
  const status = await configStatus(id, configVersion);
  if (status === 'passed' || status === 'deployed') return;
  const sets = await ok<Page<Schemas['EvalSetView']>>(
    api.GET('/v1/eval-sets', { params: { query: { status: 'active', page_size: 500 } } }),
  );
  const usable = sets.items.some(
    (s) =>
      s.data_space_id !== null &&
      (s.subject_type === 'context' || (s.subject_type === 'agent' && s.subject_id === id)),
  );
  if (!usable)
    throw new V1Error(
      409,
      'invalid_state',
      'Data Space chưa có bộ đánh giá; người phụ trách cần tạo bộ đánh giá trước khi kích hoạt agent.',
    );
  const accepted = await startEvalRun(id, configVersion);
  const every = accepted.poll_after_ms ?? 1500;
  let scored: Schemas['EvalRunDetail'] | null = null;
  for (let waited = 0; waited <= EVAL_WAIT_MS; waited += every) {
    const run = await ok<Schemas['EvalRunDetail']>(
      api.GET('/v1/eval-runs/{id}', { params: { path: { id: accepted.id } } }),
    ).catch((e: unknown) => {
      if (e instanceof V1Error && e.status === 404) return null;
      throw e;
    });
    if (run && run.status !== 'running') {
      // The config moves in its own transaction just after the run ends: look once more.
      if ((await configStatus(id, configVersion)) === 'passed') return;
      if (scored) break;
      scored = run;
    }
    await wait(every);
  }
  if (!scored)
    throw new V1Error(504, 'timeout', 'Bộ đánh giá chưa chạy xong; thử kích hoạt lại sau.');
  throw new V1Error(
    409,
    'invalid_state',
    `Phiên bản ${configVersion} chưa đạt bộ đánh giá: ${scored.passed}/${scored.item_count} tình huống đạt.`,
  );
};

/** "Kích hoạt": evaluated first if it has not passed, then full traffic, which waits for the
 * data owner's approval. */
export const activateAgent = async (
  id: string,
  configVersion: number,
  wait?: (ms: number) => Promise<void>,
) => {
  await evaluateVersion(id, configVersion, wait);
  return okAs<AgentDeployment>(
    api.POST('/v1/agents/{id}/deployments', {
      params: { path: { id } },
      body: {
        config_version: configVersion,
        traffic_pct: 100,
      },
    }),
  );
};

export const listMemories = async (id: string) => {
  const page = await ok<Page<MemoryWire>>(
    api.GET('/v1/agents/{id}/memories', { params: { path: { id }, query: { page_size: 500 } } }),
  );
  return { ...page, items: page.items.map(readMemory) };
};

export const addMemory = async (id: string, body: NewMemory) =>
  readMemory(
    await ok<MemoryWire>(
      api.POST('/v1/agents/{id}/memories', {
        params: { path: { id } },
        body: {
          scope: body.scope,
          kind: body.kind,
          content: body.content,
          user_id: body.user_id,
          expires_at: expiresAt(body.expiry),
        } satisfies Schemas['MemoryCreate'],
      }),
    ),
  );

/**
 * Applies from the next run (a data_space scope re-enters review). MemoryPatch changes the content
 * and the expiry; the scope is fixed once the memory exists.
 */
export const updateMemory = async (memoryId: string, body: MemoryPatch) =>
  readMemory(
    await ok<MemoryWire>(
      api.PATCH('/v1/memories/{id}', {
        params: { path: { id: memoryId } },
        body: {
          content: body.content,
          expires_at: expiresAt(body.expiry),
        } satisfies Schemas['MemoryPatch'],
      }),
    ),
  );

export const forgetMemory = async (memoryId: string) =>
  ok<void>(api.DELETE('/v1/memories/{id}', { params: { path: { id: memoryId } } }));
