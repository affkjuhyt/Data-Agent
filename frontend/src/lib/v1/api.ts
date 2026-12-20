import { pathId, v1Send, type Page, api, ok, okAs } from './client';
import type { components, operations } from './schema';
import type {
  AgentDef,
  AgentStep,
  AgentWire,
  BehaviorPolicy,
  BehaviorPolicyWire,
  NarrativeEvent,
  DecideProposal,
  HitlOption,
  HitlWire,
  Proposal,
  ProposalImpact,
  ProposalWire,
  AgentRun,
  RunPlanStep,
  AppUser,
  DataSpace,
  Dataset,
  DatasetWire,
  GlossaryTerm,
  HitlRequest,
  Metric,
  ModelConfig,
  ResolveHitl,
  RunStatus,
  RunWire,
  Source,
  SourceWire,
  Workspace,
  WorkspaceWire,
} from './types';
import { readAppUser } from './adminAccess';
import { listModelRoutes } from './adminPlatform';
import { readBehaviorPolicy, readDataset, readSource, readWorkspace } from './types';

/*
 * The endpoints the v3.1 screens call, with the paths and parameters of "Đặc tả API" A2/A3.
 * Lists ask for the maximum page (A1.4: 500) because the overview screens count items;
 * the api sends no total (docs/design/ui.md §7).
 */
const ALL = { page_size: 500 };

/* Hộp duyệt và đánh giá */

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

const isText = (value: unknown): value is string => typeof value === 'string';

/*
 * `options`, `context`, `diff` and `impact` are jsonb that each producer fills (inbox.hitl_request,
 * inbox.proposal), so the shapes the cards draw are read, not assumed: what does not have them is
 * dropped or left null and the screen leaves that block out.
 */
function readOption(raw: unknown): HitlOption | null {
  if (isText(raw)) return { id: raw, label: raw, consequence: '' };
  if (!isRecord(raw) || !isText(raw.id)) return null;
  return {
    id: raw.id,
    label: isText(raw.label) ? raw.label : raw.id,
    consequence: isText(raw.consequence) ? raw.consequence : '',
    is_default: raw.is_default === true,
  };
}

/** The agent a run's checkpoint names in its context (worker_agent/runs.py); null for others. */
const askingAgentId = (raw: HitlWire): string | null =>
  isRecord(raw.context) && isText(raw.context.agent_id) ? raw.context.agent_id : null;

/**
 * `agents` names the agent a request's context points at: HitlView has no agent, but a run's
 * checkpoint carries its agent_id. Without a match the request has no agent, not "Agent".
 */
export function readHitl(raw: HitlWire, agents: AgentDef[] = []): HitlRequest {
  const agentId = askingAgentId(raw);
  const joined = agentId ? agents.find((a) => a.id === agentId) : undefined;
  return {
    ...raw,
    kind: raw.kind as HitlRequest['kind'],
    risk: raw.risk as HitlRequest['risk'],
    status: raw.status as HitlRequest['status'],
    context: isRecord(raw.context) ? raw.context : {},
    options: Array.isArray(raw.options)
      ? raw.options.map(readOption).filter((o): o is HitlOption => o !== null)
      : [],
    agent: raw.agent ?? (joined ? { id: joined.id, name: joined.name } : null),
  };
}

/** The agents to name requests with, read only when a request points at one. */
const agentsFor = async (raws: HitlWire[]): Promise<AgentDef[]> =>
  raws.some((r) => !r.agent && askingAgentId(r))
    ? ((await listAgents().catch(() => null))?.items ?? [])
    : [];

function readImpact(raw: unknown): ProposalImpact | null {
  if (!isRecord(raw) || !Array.isArray(raw.rows) || !Array.isArray(raw.columns)) return null;
  const [left, right] = raw.columns;
  if (!isText(left) || !isText(right)) return null;
  const rows = raw.rows.filter(
    (row): row is ProposalImpact['rows'][number] =>
      isRecord(row) && [row.period, row.before, row.after, row.delta].every(isText),
  );
  return {
    window_label: isText(raw.window_label) ? raw.window_label : '',
    columns: [left, right],
    rows,
    summary: isText(raw.summary) ? raw.summary : '',
  };
}

/** Without the PROPOSAL `checks`, the eval run the proposal was tested with says the same. */
function checksOf(raw: ProposalWire): Proposal['checks'] {
  if (raw.checks) return raw.checks;
  const run = raw.eval_run;
  if (!run || run.item_count === 0) return [];
  const checks = [
    { ok: run.failed === 0, text: `${run.passed}/${run.item_count} câu đánh giá đạt` },
  ];
  if (run.regressions > 0)
    checks.push({ ok: false, text: `${run.regressions} câu đổi kết quả so với bản trước` });
  return checks;
}

function readProposal(raw: ProposalWire): Proposal {
  return {
    ...raw,
    status: raw.status as Proposal['status'],
    impact_level: raw.impact_level as Proposal['impact_level'],
    impact: readImpact(raw.impact),
    checks: checksOf(raw),
    approval: raw.approval ?? null,
    proposed_by_label: raw.proposed_by_label ?? null,
    code: raw.code ?? null,
  };
}

/** `status` 'any' drops the status filter; a subject or source_ref lists every assignee's. */
type InboxQuery = Pick<
  NonNullable<operations['listInbox']['parameters']['query']>,
  'kind' | 'status' | 'subject_kind' | 'subject_id' | 'source_ref'
>;

export const listInbox = async (query: InboxQuery = {}) => {
  const page = await ok<Page<HitlWire>>(
    api.GET('/v1/inbox', { params: { query: { ...ALL, ...query } } }),
  );
  const agents = await agentsFor(page.items);
  return { ...page, items: page.items.map((raw) => readHitl(raw, agents)) };
};

export const getHitl = async (id: string) => {
  const raw = await ok<HitlWire>(api.GET('/v1/hitl-requests/{id}', { params: { path: { id } } }));
  return readHitl(raw, await agentsFor([raw]));
};

export const resolveHitl = async (id: string, body: ResolveHitl) =>
  readHitl(
    await ok<HitlWire>(
      api.POST('/v1/hitl-requests/{id}:resolve', { params: { path: { id } }, body }),
    ),
  );

export const getProposal = async (id: string) =>
  readProposal(await ok<ProposalWire>(api.GET('/v1/proposals/{id}', { params: { path: { id } } })));

export const decideProposal = async (id: string, body: DecideProposal) =>
  readProposal(
    await ok<ProposalWire>(
      api.POST('/v1/proposals/{id}:decide', { params: { path: { id } }, body }),
    ),
  );

/* Agent */

export const readAgent = (raw: AgentWire): AgentDef => ({
  ...raw,
  kind: raw.kind as AgentDef['kind'],
  status: raw.status as AgentDef['status'],
  active_runs: raw.active_runs ?? 0,
  waiting_runs: raw.waiting_runs ?? 0,
  goal: raw.goal ?? null,
  now: raw.now ?? null,
  trigger_text: raw.trigger_text ?? null,
  permission_text: raw.permission_text ?? null,
  runs_7d: raw.runs_7d ?? null,
  active_deployment_id: raw.active_deployment_id ?? null,
});

/*
 * agent_run.narrative is the run's event log (jsonb). The story screens draw the entries that
 * read as a sentence ({at, text}); the plan edits the api records are said in words; other
 * events are the worker's and are left out.
 */
function readNarrative(raw: unknown): NarrativeEvent[] {
  if (!Array.isArray(raw)) return [];
  return raw.flatMap((entry): NarrativeEvent[] => {
    if (!isRecord(entry)) return [];
    const at = isText(entry.at) ? entry.at : isText(entry.created_at) ? entry.created_at : '';
    if (isText(entry.text)) {
      const state = entry.state === 'now' || entry.state === 'next' ? entry.state : 'done';
      const progress = typeof entry.progress === 'number' ? entry.progress : undefined;
      return [{ at, text: entry.text, state, ...(progress === undefined ? {} : { progress }) }];
    }
    if (entry.event === 'plan.edited')
      return [
        { at, text: `Kế hoạch được sửa (bản ${String(entry.plan_version ?? '')})`, state: 'done' },
      ];
    return [];
  });
}

/** A step as the api sends it (StepView) gets the trace fields it lacks as unknown. */
function readStep(raw: components['schemas']['StepView'] | AgentStep): AgentStep {
  if ('actor' in raw) return raw;
  const input = isRecord(raw.input) ? raw.input : {};
  return {
    seq: raw.seq,
    kind: raw.kind as AgentStep['kind'],
    name: raw.name,
    summary: raw.summary,
    status: raw.status as AgentStep['status'],
    duration_ms: raw.duration_ms,
    parent_seq: null,
    started_at: raw.started_at,
    actor: raw.kind,
    metric_text: null,
    run_as_text: null,
    rows_text: null,
    sql: isText(input.sql) ? input.sql : null,
    output: raw.output,
  };
}

/** A technical step becomes a line of the plan when the api did not send one. */
function planFromSteps(steps: AgentStep[]): RunPlanStep[] {
  const state = (status: AgentStep['status']): RunPlanStep['state'] =>
    status === 'error' ? 'error' : status === 'retried' ? 'waiting' : 'done';
  return steps.map((step) => ({
    id: String(step.seq),
    title: step.summary || step.name,
    state: state(step.status),
    detail: step.name,
    duration_text:
      step.duration_ms == null ? undefined : `${Math.max(1, Math.round(step.duration_ms / 1000))}s`,
  }));
}

/** What started a run, from agent_run.trigger_kind, when the PROPOSAL label is not sent. */
const INITIATED: Record<string, string> = {
  schedule: 'Theo lịch',
  event: 'Sự kiện',
  threshold: 'Vượt ngưỡng',
  agent_call: 'Agent khác gọi',
  manual: 'Người dùng giao',
  test: 'Chạy thử',
};

function readRun(raw: RunWire): AgentRun {
  const steps = raw.steps ? raw.steps.map(readStep) : undefined;
  return {
    ...raw,
    status: raw.status as AgentRun['status'],
    trigger_kind: raw.trigger_kind as AgentRun['trigger_kind'],
    narrative: readNarrative(raw.narrative),
    error: raw.error ?? null,
    agent_name: raw.agent_name ?? 'Agent',
    total_steps: raw.total_steps ?? null,
    eta_text: raw.eta_text ?? null,
    code: raw.code ?? `#${raw.id.slice(0, 8)}`,
    title: raw.title ?? '',
    goal: raw.goal ?? null,
    initiated_label: raw.initiated_label || INITIATED[raw.trigger_kind] || null,
    trigger_text: raw.trigger_text ?? null,
    hitl_count: raw.hitl_count ?? null,
    plan: raw.plan ?? (steps && steps.length > 0 ? planFromSteps(steps) : undefined),
    steps,
  };
}

/**
 * Runs carry the agent's id only; its name comes from the agents the viewer can see, and names
 * the run when the PROPOSAL title is missing.
 */
function named(run: AgentRun, agents: AgentDef[]): AgentRun {
  const name = agents.find((a) => a.id === run.agent_id)?.name ?? run.agent_name;
  return { ...run, agent_name: name, title: run.title || `Lượt chạy của ${name}` };
}

/** `askable`: only the agents a person can put a question to (running, with a config version). */
export const listAgents = async (query?: { askable?: boolean }): Promise<Page<AgentDef>> => {
  const page = await okAs<Page<AgentWire>>(
    api.GET('/v1/agents', { params: { query: { ...ALL, ...query } } }),
  );
  return { ...page, items: page.items.map(readAgent) };
};

export const listRuns = async (
  query: { status?: RunStatus; agent_id?: string; is_test?: boolean; page_token?: string } = {},
): Promise<Page<AgentRun>> => {
  const [page, agents] = await Promise.all([
    okAs<Page<RunWire>>(api.GET('/v1/runs', { params: { query: { ...ALL, ...query } } })),
    listAgents().catch(() => null),
  ]);
  return {
    ...page,
    items: page.items.map((r) =>
      r.agent_name ? readRun(r) : named(readRun(r), agents?.items ?? []),
    ),
  };
};

export const getRun = async (id: string, view: 'simple' | 'technical' = 'simple') => {
  const raw = await okAs<RunWire>(
    api.GET('/v1/runs/{id}', { params: { path: { id }, query: { view } } }),
  );
  const run = readRun(raw);
  if (raw.agent_name) return run;
  const agent = await okAs<AgentWire>(
    api.GET('/v1/agents/{id}', { params: { path: { id: run.agent_id } } }),
  ).catch(() => null);
  return named(run, agent ? [readAgent(agent)] : []);
};

/** Pause stops safely at a step boundary; resume continues; cancel keeps partial results 30 days. */
export const controlRun = async (
  id: string,
  verb: 'pause' | 'resume' | 'cancel',
  reason?: string,
) => {
  const path = {
    pause: `/runs/${pathId(id)}:pause`,
    resume: `/runs/${pathId(id)}:resume`,
    cancel: `/runs/${pathId(id)}:cancel`,
  }[verb];
  return readRun(await v1Send<RunWire>('POST', path, verb === 'cancel' ? { reason } : undefined));
};

/**
 * POST /v1/runs/{id}:retry (A2 since 12/10/2026): a failed run again as a new run with the same
 * input and config version; 202 names it. A2 takes no body: `use_fallback` (read the agent's
 * fallback source instead of the one that failed) is ignored by the api until it has that option.
 */
export const retryRun = async (id: string, useFallback = false) =>
  // Untyped while A2's :retry takes no body: use_fallback is sent for the api to ignore.
  v1Send<components['schemas']['RunAccepted']>('POST', `/runs/${pathId(id)}:retry`, {
    use_fallback: useFallback,
  });

/* Phiên làm việc */
export const listWorkspaces = async (): Promise<Page<Workspace>> => {
  const page = await ok<Page<WorkspaceWire>>(
    api.GET('/v1/workspaces', { params: { query: { ...ALL, status: 'active' } } }),
  );
  return { ...page, items: page.items.map(readWorkspace) };
};

/* Nguồn, danh mục, lớp ngữ cảnh */
export const listSources = async (): Promise<Page<Source>> => {
  const page = await ok<Page<SourceWire>>(api.GET('/v1/sources', { params: { query: ALL } }));
  return { ...page, items: page.items.map(readSource) };
};
export const listDatasets = async (): Promise<Page<Dataset>> => {
  const page = await ok<Page<DatasetWire>>(
    api.GET('/v1/datasets', { params: { query: { ...ALL, enabled: true } } }),
  );
  return { ...page, items: page.items.map(readDataset) };
};
/** The Data Space's metrics in use: a retired one (DELETE /v1/metrics/{id} keeps the row) is not
 *  counted or listed, as the agent does not answer from it. */
export const listMetrics = async (): Promise<Page<Metric>> => {
  const page = await ok<Page<Metric>>(api.GET('/v1/metrics', { params: { query: ALL } }));
  return { ...page, items: page.items.filter((m) => m.status !== 'retired') };
};
export const listTerms = () =>
  ok<Page<GlossaryTerm>>(api.GET('/v1/terms', { params: { query: ALL } }));

/* Chính sách: the viewer's own rules, made from earlier decisions (UC-07-08) */
/** GET /v1/policies answers an array of the type asked for, not a page. */
export const listMyRules = async (): Promise<Page<BehaviorPolicy>> => {
  const rows = await okAs<BehaviorPolicyWire[]>(
    api.GET('/v1/policies', {
      params: {
        query: {
          type: 'behavior',
          scope: 'user',
          status: 'active',
        },
      },
    }),
  );
  return { items: rows.map(readBehaviorPolicy), next_page_token: '' };
};

/* Quản trị */
export const listDataSpaces = () =>
  ok<Page<DataSpace>>(api.GET('/v1/data-spaces', { params: { query: ALL } }));
/** GET /v1/admin/users read as people and agents (lib/v1/adminAccess readAppUser). */
export const listUsers = async (): Promise<Page<AppUser>> => {
  const page = await ok<Page<components['schemas']['AdminUser']>>(
    api.GET('/v1/admin/users', { params: { query: ALL } }),
  );
  return { ...page, items: page.items.map(readAppUser) };
};
/** GET /v1/admin/models answers the whole list, not a page. */
export const listModels: () => Promise<Page<ModelConfig>> = listModelRoutes;
