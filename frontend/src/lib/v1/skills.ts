import { nameCode } from '../nameCode';
import { personNames } from './me';
import { type Page, V1Error, api, ok, okAs } from './client';
import type { components } from './schema';

type Schemas = components['schemas'];

/*
 * Skills and tools, the library side of P03 (UC-03-01, UC-03-05…07, UC-13-02): the skill
 * library, the versions of one skill with its review, the agent's skill suggestions and sharing,
 * and the tool catalogue by permission level (GET /v1/tools; tools are the system's catalogue,
 * assigned to agents through their config, so there is no registering one from the screen).
 * The authoring side (definition, tests, run) lives in skillAuthoring.ts and reads these
 * types. Fields marked PROPOSAL are what the screens need and the spec does not fix yet. The
 * api's rows are read below; the screen's richer row travels under `display` when the mock sends
 * it and is said from the api's row otherwise.
 */
export type SkillStatus = 'draft' | 'testing' | 'pending_review' | 'certified' | 'deprecated';
export type SkillScope = 'data_space' | 'organization';

interface PersonRef {
  id: string;
  name: string;
}

/** GET /v1/skills — one skill at its newest version. */
export interface Skill {
  id: string;
  name: string;
  description: string;
  version: number;
  status: SkillStatus;
  /** PROPOSAL: the status in words with its detail: "Nháp · đang kiểm định", "Ngừng · thay bằng v3". */
  status_text: string;
  scope: SkillScope;
  /** PROPOSAL: "Toàn tổ chức", "Rủi ro tín dụng" — the Data Space(s) it belongs to. */
  scope_label: string;
  owner: PersonRef;
  created_by: PersonRef;
  step_count: number;
  /** Usage over the last 30 days; null when it never ran. */
  runs_30d: number | null;
  category: string;
  origin: string;
  /** False when the viewer's data permissions keep the skill from running; the reason says why. */
  runnable: boolean;
  not_runnable_reason: string | null;
  has_testing_version: boolean;
  replaced_by_skill_id: string | null;
  updated_at: string;
  /** PROPOSAL: the version waiting for review, if any ("Đang chờ duyệt"). */
  pending_version_id: string | null;
}

type SkillWire = (Schemas['SkillView'] | Schemas['SkillDetail']) & { display?: Skill };

/** skill.scope personal, data_space, org. */
const scopeOf = (raw: Schemas['SkillView']): SkillScope =>
  raw.scope === 'org' ? 'organization' : 'data_space';

const SCOPE_LABEL: Record<string, string> = {
  personal: 'Cá nhân',
  data_space: 'Data Space',
  org: 'Toàn tổ chức',
};

/*
 * The skill's status from its versions: the detail lists them, a library row says which one waits
 * for review and whether one is under test (SkillView). Replaced is deprecated, no version a draft.
 */
function statusOf(raw: SkillWire): { status: SkillStatus; pending: string | null } {
  const versions = 'versions' in raw ? (raw.versions ?? []) : [];
  const pending =
    versions.find((v) => v.status === 'pending_review')?.id ?? raw.pending_version_id ?? null;
  const testing = versions.some((v) => v.status === 'testing') || raw.has_testing_version;
  if (raw.replaced_by_skill_id) return { status: 'deprecated', pending: null };
  if (pending) return { status: 'pending_review', pending };
  if (testing) return { status: 'testing', pending: null };
  if (raw.current_version === null) return { status: 'draft', pending: null };
  return { status: 'certified', pending: null };
}

const STATUS_TEXT: Record<SkillStatus, string> = {
  draft: 'Nháp',
  testing: 'Đang kiểm định',
  pending_review: 'Chờ duyệt',
  certified: 'Đã chứng nhận',
  deprecated: 'Đã ngừng',
};

function readSkill(raw: SkillWire, names: Map<string, string>): Skill {
  if (raw.display) return raw.display;
  const { status, pending } = statusOf(raw);
  const owner = { id: raw.owner_id, name: names.get(raw.owner_id) ?? '' };
  const steps = 'published_version' in raw ? raw.published_version?.steps : null;
  return {
    id: raw.id,
    name: raw.name,
    description: raw.description ?? '',
    version: raw.current_version ?? 0,
    status,
    status_text: STATUS_TEXT[status],
    scope: scopeOf(raw),
    scope_label: SCOPE_LABEL[raw.scope] ?? raw.scope,
    owner,
    created_by: owner,
    step_count: Array.isArray(steps) ? steps.length : (raw.step_count ?? 0),
    runs_30d: raw.run_count_30d || null,
    category: raw.category,
    origin: raw.origin,
    runnable: raw.runnable,
    not_runnable_reason: raw.not_runnable_reason ?? null,
    has_testing_version: raw.has_testing_version,
    replaced_by_skill_id: raw.replaced_by_skill_id,
    updated_at: raw.updated_at,
    pending_version_id: pending,
  };
}

/** A2 filters by scope and category; `status` is the screen's, applied to the page read. */
export const listSkills = async (query: { scope?: SkillScope; status?: SkillStatus } = {}) => {
  const page = await ok<Page<SkillWire>>(
    api.GET('/v1/skills', {
      params: {
        query: {
          scope:
            query.scope === 'organization'
              ? 'org'
              : query.scope === 'data_space'
                ? 'data_space'
                : undefined,
          page_size: 500,
        },
      },
    }),
  );
  // Owners are ids; their names come from GET /v1/principals, which any reader may ask.
  const names = await personNames(page.items.map((s) => s.owner_id));
  const items = page.items.map((s) => readSkill(s, names));
  return { ...page, items: query.status ? items.filter((s) => s.status === query.status) : items };
};

export const getSkill = async (id: string) => {
  const raw = await ok<SkillWire>(api.GET('/v1/skills/{id}', { params: { path: { id } } }));
  return readSkill(raw, await personNames([raw.owner_id]));
};

/**
 * POST /v1/skills (SkillCreate) — an empty draft owned by the caller, opened in the editor
 * (skillAuthoring.ts fills its definition). It starts personal and custom; sharing widens it.
 */
export const createSkill = async (body: { name: string }) =>
  readSkill(
    await ok<SkillWire>(
      api.POST('/v1/skills', {
        body: {
          code: nameCode(body.name, 'skill'),
          name: body.name,
          category: 'custom',
          origin: 'manual',
          scope: 'personal',
        } satisfies Schemas['SkillCreate'],
      }),
    ),
    new Map(),
  );

/* ─── Phiên bản kỹ năng · Duyệt & ngừng (UC-03-05, UC-03-06) ───────────── */

export type SkillVersionStatus =
  | 'draft'
  | 'pending_review'
  | 'changes_requested'
  | 'active'
  | 'deprecated';

/** GET /v1/skills/{id}/versions — newest first. */
export interface SkillVersion {
  id: string;
  version: number;
  /** PROPOSAL: what changed against the previous version, one line. */
  change_text: string;
  eval_passed: number;
  eval_total: number;
  status: SkillVersionStatus;
  /** PROPOSAL: "Chờ duyệt · Đỗ Hải Yến", "Đang dùng", "Đã ngừng 03/2026". */
  status_text: string;
}

/** skill_version.status in the screen's words: published is in use, retired stopped. */
const VERSION_STATUS: Record<string, SkillVersionStatus> = {
  draft: 'draft',
  testing: 'draft',
  pending_review: 'pending_review',
  needs_review: 'changes_requested',
  published: 'active',
  retired: 'deprecated',
};

const VERSION_TEXT: Record<SkillVersionStatus, string> = {
  draft: 'Nháp',
  pending_review: 'Chờ duyệt',
  changes_requested: 'Cần sửa',
  active: 'Đang dùng',
  deprecated: 'Đã ngừng',
};

/**
 * A2 has no GET /v1/skills/{id}/versions: the skill's detail carries its versions, newest first.
 * The eval counts are each version's eval run (completed ones; '–' before); the change note is
 * PROPOSAL.
 */
export const listSkillVersions = async (skillId: string): Promise<Page<SkillVersion>> => {
  const raw = await ok<Schemas['SkillDetail'] & { display_versions?: SkillVersion[] }>(
    api.GET('/v1/skills/{id}', { params: { path: { id: skillId } } }),
  );
  if (raw.display_versions) return { items: raw.display_versions, next_page_token: '' };
  const versions = [...(raw.versions ?? [])].sort((a, b) => b.version - a.version);
  const runs = await Promise.all(
    versions.map((v) =>
      v.eval_run_id
        ? ok<Schemas['EvalRunDetail']>(
            api.GET('/v1/eval-runs/{id}', { params: { path: { id: v.eval_run_id } } }),
          ).catch(() => null)
        : null,
    ),
  );
  const items = versions.map((v, i): SkillVersion => {
    const status = VERSION_STATUS[v.status] ?? 'draft';
    const run = runs[i]?.status === 'completed' ? runs[i] : null;
    return {
      id: v.id,
      version: v.version,
      change_text: '',
      eval_passed: run?.passed ?? 0,
      eval_total: run?.item_count ?? 0,
      status,
      status_text: VERSION_TEXT[status],
    };
  });
  return { items, next_page_token: '' };
};

/**
 * :retire — a published version stops serving after the 30-day transition (BR-97); the api
 * demands the reason, and the replacement is optional but must be another published skill.
 */
export const retireSkillVersion = async (
  versionId: string,
  body: { reason: string; replaced_by_skill_id?: string },
) =>
  ok<Schemas['VersionView']>(
    api.POST('/v1/skill-versions/{id}:retire', {
      params: { path: { id: versionId } },
      body: body satisfies Schemas['RetireRequest'],
    }),
  );

interface Option {
  value: string;
  label: string;
}

/**
 * What the reviewer needs to decide on a version waiting for review (UC-03-05). A2 has no review
 * resource: publishing opens a skill_publish proposal in the inbox (target_ref = the version), found
 * from the caller's open approve_proposal requests; the checks come from the version's eval run.
 */
export interface SkillVersionReview {
  version_id: string;
  version: number;
  /** The skill_publish proposal; null when the caller has none open for this version. */
  proposal_id: string | null;
  /** The version in use that the new one replaces; null for a first version. */
  current: { id: string; version: number } | null;
  checks: { text: string; ok: boolean }[];
  /** The scope the version is published to, as the proposal asks (personal, data_space, org). */
  scope: Option | null;
  can_approve: { allowed: boolean; reason: string | null };
}

const PUBLISH_SCOPE: Record<string, string> = {
  personal: 'Cá nhân',
  data_space: 'Data Space',
  org: 'Toàn tổ chức',
};

type Proposal = Schemas['ProposalDetail'];

/** The open skill_publish proposal of a version, among the caller's approve_proposal requests. */
async function publishProposal(versionId: string): Promise<Proposal | null> {
  const inbox = await ok<Page<Schemas['HitlView']>>(
    api.GET('/v1/inbox', {
      params: {
        query: {
          kind: 'approve_proposal',
          status: 'open',
          page_size: 500,
        },
      },
    }),
  );
  const refs = inbox.items.flatMap((h) =>
    h.kind === 'approve_proposal' && h.source_ref ? [h.source_ref] : [],
  );
  const proposals = await Promise.all(
    refs.map((id) =>
      ok<Proposal>(api.GET('/v1/proposals/{id}', { params: { path: { id } } })).catch(() => null),
    ),
  );
  return (
    proposals.find(
      (p): p is Proposal => p !== null && p.kind === 'skill_publish' && p.target_ref === versionId,
    ) ?? null
  );
}

function checksOf(run: Schemas['EvalRunDetail'] | null): SkillVersionReview['checks'] {
  if (!run) return [{ ok: false, text: 'Chưa có kết quả kiểm định' }];
  const checks = [{ ok: run.failed === 0, text: `Kiểm định ${run.passed}/${run.item_count} đạt` }];
  if (run.regressions > 0)
    checks.push({ ok: false, text: `${run.regressions} ca đổi kết quả so với bản trước` });
  return checks;
}

export const getSkillVersionReview = async (
  skillId: string,
  versionId: string,
): Promise<SkillVersionReview> => {
  const skill = await ok<Schemas['SkillDetail']>(
    api.GET('/v1/skills/{id}', { params: { path: { id: skillId } } }),
  );
  const versions = skill.versions ?? [];
  const version = versions.find((v) => v.id === versionId);
  const current = versions.find((v) => v.status === 'published') ?? null;
  const [run, proposal] = await Promise.all([
    version?.eval_run_id
      ? ok<Schemas['EvalRunDetail']>(
          api.GET('/v1/eval-runs/{id}', { params: { path: { id: version.eval_run_id } } }),
        ).catch(() => null)
      : null,
    publishProposal(versionId),
  ]);
  const diff = (proposal?.diff ?? {}) as { scope?: unknown };
  const scope = typeof diff.scope === 'string' ? diff.scope : null;
  return {
    version_id: versionId,
    version: version?.version ?? 0,
    proposal_id: proposal?.id ?? null,
    current: current ? { id: current.id, version: current.version } : null,
    checks: checksOf(run),
    scope: scope ? { value: scope, label: PUBLISH_SCOPE[scope] ?? scope } : null,
    can_approve: !proposal
      ? { allowed: false, reason: 'Đề xuất phát hành này không chờ bạn duyệt.' }
      : proposal.status !== 'pending_review'
        ? { allowed: false, reason: 'Đề xuất phát hành đã được xử lý.' }
        : { allowed: true, reason: null },
  };
};

/**
 * Approving is accepting the skill_publish proposal in the inbox (POST /v1/proposals/{id}:decide);
 * the version is published and the one in use retires after the transition (BR-97).
 */
export const approveSkillVersion = async (proposalId: string) =>
  ok<Proposal>(
    api.POST('/v1/proposals/{id}:decide', {
      params: { path: { id: proposalId } },
      body: {
        decision: 'accept',
        reviewed_regressions: true,
      } satisfies Schemas['ProposalDecision'],
    }),
  );

/** Asking for changes sends the version back to its author with the reviewer's note. */
export const requestSkillChanges = async (proposalId: string, note: string) =>
  ok<Proposal>(
    api.POST('/v1/proposals/{id}:decide', {
      params: { path: { id: proposalId } },
      body: {
        decision: 'request_changes',
        note,
        reviewed_regressions: true,
      } satisfies Schemas['ProposalDecision'],
    }),
  );

/* ─── Đề xuất từ agent & chia sẻ (UC-03-07) ───────────────────────────── */

/** PROPOSAL: GET /v1/skill-suggestions — step chains the agent saw repeated. */
export interface SkillSuggestion {
  id: string;
  title: string;
  /** "Lặp lại 14 lần trong 6 phiên của 3 người, 30 ngày qua". */
  repeat_text: string;
  /** Short form for a card: "14 lần · 3 người". */
  count_text: string;
  steps: string[];
  /** The sessions the chain was seen in; the first one seeds "Tạo kỹ năng". */
  session_ids: string[];
  occurrences: { at: string; where: string }[];
}

type SuggestionWire = Schemas['services__api__modules__skill__schemas__SuggestionView'] & {
  display?: SkillSuggestion;
};

/**
 * `pattern` is the generalised chain (BR-98): step kinds and parameter names, no values. Each
 * step reads as its name or kind; the steps may sit at the top or under `steps`.
 */
function stepsOf(pattern: unknown): string[] {
  const list = Array.isArray(pattern)
    ? pattern
    : typeof pattern === 'object' &&
        pattern !== null &&
        Array.isArray((pattern as { steps?: unknown }).steps)
      ? (pattern as { steps: unknown[] }).steps
      : [];
  return list.flatMap((s) => {
    if (typeof s === 'string') return [s];
    if (typeof s !== 'object' || s === null) return [];
    const { name, kind } = s as { name?: unknown; kind?: unknown };
    return typeof name === 'string' ? [name] : typeof kind === 'string' ? [kind] : [];
  });
}

function readSuggestion(raw: SuggestionWire): SkillSuggestion {
  if (raw.display) return raw.display;
  const steps = stepsOf(raw.pattern);
  const sessions = raw.session_ids.length;
  return {
    id: raw.id,
    title: steps.length ? steps.join(' → ') : 'Chuỗi bước lặp lại',
    repeat_text: `Lặp lại trong ${sessions} phiên của ${raw.user_count} người`,
    count_text: `${sessions} phiên · ${raw.user_count} người`,
    steps,
    session_ids: raw.session_ids,
    occurrences: [],
  };
}

/** How many of a suggestion's sessions are read to say where it repeated. */
const OCCURRENCES_SHOWN = 5;

/*
 * Where a chain repeated: the sessions in session_ids the viewer may open (GET /v1/workspaces/{id}
 * answers 404 for another person's private session, and that one is left out, unnamed).
 */
async function occurrencesOf(sessionIds: string[]): Promise<SkillSuggestion['occurrences']> {
  const read = await Promise.all(
    sessionIds
      .slice(0, OCCURRENCES_SHOWN)
      .map((id) =>
        ok(api.GET('/v1/workspaces/{id}', { params: { path: { id } } })).catch(() => null),
      ),
  );
  return read.flatMap((ws) => (ws ? [{ at: ws.updated_at, where: ws.title }] : []));
}

export const listSkillSuggestions = async () => {
  const page = await ok<Page<SuggestionWire>>(
    api.GET('/v1/skill-suggestions', { params: { query: { page_size: 500 } } }),
  );
  const items = await Promise.all(
    page.items.map(async (raw) => {
      const suggestion = readSuggestion(raw);
      return raw.display
        ? suggestion
        : { ...suggestion, occurrences: await occurrencesOf(raw.session_ids) };
    }),
  );
  return { ...page, items };
};

/** :accept — the suggested chain becomes a personal draft skill of the caller (BR-98). */
export const acceptSkillSuggestion = async (id: string) =>
  readSkill(
    await ok<Schemas['SkillView']>(
      api.POST('/v1/skill-suggestions/{id}:accept', { params: { path: { id } } }),
    ),
    new Map(),
  );

/** :dismiss — the agent does not suggest the same chain again for 90 days. */
export const dismissSkillSuggestion = async (id: string) =>
  okAs<void>(api.POST('/v1/skill-suggestions/{id}:dismiss', { params: { path: { id } } }));

/**
 * :share — a certified skill to its Data Space or the whole organisation (`data_space_id` null).
 * A2's ShareRequest names the scope, not another Data Space: sharing to a space is the skill's
 * own. The receiver runs it with its own data permissions; org-wide sharing waits for an
 * administrator, which the skill's scope not yet being org says.
 */
export const shareSkill = async (id: string, dataSpaceId: string | null) => {
  const scope = dataSpaceId === null ? 'org' : 'data_space';
  const shared = await ok<Schemas['SkillView']>(
    api.POST('/v1/skills/{id}:share', {
      params: { path: { id } },
      body: {
        scope,
      } satisfies Schemas['ShareRequest'],
    }),
  );
  return { status: shared.scope === scope ? ('shared' as const) : ('pending_admin' as const) };
};

/* ─── Công cụ (UC-13-02) ──────────────────────────────────────────────── */

export type ToolLevel = 'read' | 'write_derived' | 'external' | 'system';

/** GET /v1/tools — the actions an agent may call, by permission level. */
export interface Tool {
  /** agent.tool_def.code ("metric.query"). */
  name: string;
  level: ToolLevel;
  description: string;
  /** The service that runs it. */
  executed_by: string;
  /** The checkpoint the tool asks for by default; null when it runs without one. */
  default_checkpoint: string | null;
  /** Source the library groups by: "native" for every tool_def, "mcp:<server>" once wired. */
  provider: string;
  /** Agent kinds the tool is allowed for; empty means any. The builder picker filters on it. */
  restricted_agent_kinds: string[];
}

type ToolWire = Schemas['services__api__modules__skill__schemas__ToolView'];

const LEVEL: Record<ToolWire['level'], ToolLevel> = {
  read: 'read',
  write_derived: 'write_derived',
  external_send: 'external',
  system_action: 'system',
};

// An agent's config names the level its own way (send_external, not external_send).
const CONFIG_LEVEL: Record<string, ToolLevel> = { ...LEVEL, send_external: 'external' };

const readTool = (raw: ToolWire): Tool => ({
  name: raw.code,
  level: LEVEL[raw.level] ?? 'read',
  description: raw.description,
  executed_by: raw.executed_by,
  default_checkpoint: raw.default_checkpoint,
  provider: raw.provider,
  restricted_agent_kinds: raw.restricted_agent_kinds ?? [],
});

export const listTools = async () => {
  const page = await ok<Page<ToolWire>>(api.GET('/v1/tools'));
  return { ...page, items: page.items.map(readTool) };
};

/** One agent's use of a tool, from its current config's `tools[]`. */
interface ToolUse {
  agent_id: string;
  agent_name: string;
  permission_level: ToolLevel;
  requires_checkpoint: boolean;
  /** The targets are ids of other records; null means the tool is not limited to any. */
  allowed_target_count: number | null;
}

/** Agents whose detail is read at once. */
const DETAIL_BATCH = 6;

/**
 * The agents using each tool, by tool code. The agent list carries no config, so every agent's
 * detail is read, a batch at a time, over all the list's pages. An agent the viewer may not open
 * (403, 404) is left out; any other failure throws, so the panel never says "no agent" falsely.
 */
export const listToolUsage = async (): Promise<Map<string, ToolUse[]>> => {
  const agents: Schemas['AgentSummary'][] = [];
  let token = '';
  do {
    const page = await ok<Page<Schemas['AgentSummary']>>(
      api.GET('/v1/agents', {
        params: { query: { page_size: 100, page_token: token || undefined } },
      }),
    );
    agents.push(...page.items);
    token = page.next_page_token;
  } while (token);
  const usage = new Map<string, ToolUse[]>();
  for (let i = 0; i < agents.length; i += DETAIL_BATCH) {
    const details = await Promise.all(
      agents.slice(i, i + DETAIL_BATCH).map((a) =>
        ok<Schemas['AgentView']>(
          api.GET('/v1/agents/{id}', { params: { path: { id: a.id } } }),
        ).catch((error: unknown) => {
          if (error instanceof V1Error && (error.status === 403 || error.status === 404))
            return null;
          throw error;
        }),
      ),
    );
    for (const agent of details) {
      if (!agent) continue;
      for (const t of agent.current_config?.tools ?? []) {
        const uses = usage.get(t.tool) ?? [];
        uses.push({
          agent_id: agent.id,
          agent_name: agent.name,
          permission_level: CONFIG_LEVEL[t.permission_level] ?? 'read',
          requires_checkpoint: t.requires_checkpoint,
          allowed_target_count: t.allowed_targets?.length ?? null,
        });
        usage.set(t.tool, uses);
      }
    }
  }
  return usage;
};
