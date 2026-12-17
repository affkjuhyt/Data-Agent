import { type Page, api, ok } from './client';
import { getMe, personNames } from './me';
import { nameCode } from '../nameCode';
import type { components } from './schema';

/*
 * The knowledge layer of the context service (A2 "/v1/knowledge*", UC-07-10…12): compiled pages
 * about a metric, an entity, a source or a topic, each a chain of certified versions whose claims
 * cite sources and whose figures are filled by the system at read time under the reader's
 * permissions (never written by the model, BR-162). Fields marked PROPOSAL are what the screens
 * need in a form A3 does not fix yet. The api's shapes are read into the screens' below; without
 * the PROPOSAL fields the screens get what the api's rows say.
 */

type Schemas = components['schemas'];
export type KnowledgeKind = 'metric' | 'entity' | 'source' | 'topic';
export type KnowledgePageStatus =
  | 'draft'
  | 'pending_review'
  | 'approved'
  | 'certified'
  | 'decertified'
  | 'needs_review'
  | 'retired';

export interface KnowledgePageSummary {
  id: string;
  title: string;
  kind: KnowledgeKind;
  status: KnowledgePageStatus;
  /** The index line under the title. */
  index_summary: string;
  latest_version: number;
  updated_at: string;
}

/** One run of the rendered summary: plain text, or a figure the system filled from a query. */
export type SummarySegment =
  | { text: string }
  | { figure: string; query_run_id: string; source_title: string };

export interface KnowledgeClaim {
  text: string;
  source_title: string;
  source_detail: string;
  valid_text: string;
  status: 'valid' | 'expired';
}

/** GET /v1/knowledge-pages/{id} — RenderedKnowledgePage. */
export interface KnowledgePage extends KnowledgePageSummary {
  version: number;
  /** The served version's Markdown; empty while no version is served. */
  body: string;
  certified_at: string | null;
  /** PROPOSAL: the certifier's name for the line under the title. */
  certified_by_name: string | null;
  /** PROPOSAL: a page citing an external source carries the "Nguồn ngoài" badge. */
  external_source: boolean;
  summary: SummarySegment[];
  claims: KnowledgeClaim[];
  /** PROPOSAL: the page's access policy in words. */
  policy: { data_spaces_text: string; classification: string; viewer_rule: string };
  links: { direction: 'out' | 'in'; title: string; page_id: string | null }[];
  version_count: number;
}

export interface KnowledgePageVersion {
  id: string;
  version: number;
  /** reviewed: the owner accepted it in Cần bạn; certifying is a third person's step (BR-164). */
  status: 'draft' | 'pending_review' | 'reviewed' | 'certified' | 'superseded' | 'rejected';
  change_note: string | null;
  change_size: 'minor' | 'major';
  created_at: string;
}

const readSummary = (raw: Schemas['KnowledgePageView']): KnowledgePageSummary => ({
  id: raw.id,
  title: raw.title,
  kind: raw.kind as KnowledgeKind,
  status: raw.status as KnowledgePageStatus,
  index_summary: raw.index_summary,
  latest_version: raw.latest_version_no,
  updated_at: raw.updated_at,
});

/** Every page of the Data Space, page after page. */
export const listKnowledgePages = async () => {
  const items: KnowledgePageSummary[] = [];
  let page_token: string | undefined;
  do {
    const page = await ok<Page<Schemas['KnowledgePageView']>>(
      api.GET('/v1/knowledge-pages', { params: { query: { page_size: 500, page_token } } }),
    );
    items.push(...page.items.map(readSummary));
    page_token = page.next_page_token || undefined;
  } while (page_token);
  return { items, next_page_token: '' };
};

/** PROPOSAL: the page as the screen draws it, which the mock sends alongside the api's fields. */
export type RenderedWire = Schemas['RenderedKnowledgePage'] & {
  display?: Pick<KnowledgePage, 'summary' | 'claims' | 'policy' | 'links' | 'certified_by_name'>;
};

const CLASSIFICATION: Record<string, string> = {
  public: 'Công khai',
  internal: 'Nội bộ',
  confidential: 'Mật',
  restricted: 'Hạn chế',
};

/** "2026-10-07" → "07/10/2026" */
const day = (iso: string) => iso.slice(0, 10).split('-').reverse().join('/');

/**
 * A claim cites one of the page's sources (source_link_id) and holds from valid_from to
 * valid_to; past valid_to it is expired. Link titles come from the pages the viewer can list.
 */
function readRendered(
  raw: RenderedWire,
  titles: Map<string, string>,
  people: Map<string, string> = new Map(),
): KnowledgePage {
  const page = raw.page;
  const today = new Date().toISOString().slice(0, 10);
  const derived: NonNullable<RenderedWire['display']> = {
    summary: [{ text: raw.version?.summary || page.index_summary }],
    claims: (raw.claims ?? []).map((c) => {
      const source = (raw.sources ?? []).find((s) => s.id === c.source_link_id);
      return {
        text: c.statement,
        source_title: source?.source_label ?? '',
        source_detail: source?.source_kind ?? '',
        valid_text: c.valid_to
          ? `${day(c.valid_from)} – ${day(c.valid_to)}`
          : `Từ ${day(c.valid_from)}`,
        // valid_to is exclusive, as the server reads it (BR-161: valid_to > as_of).
        status: c.valid_to && c.valid_to <= today ? 'expired' : 'valid',
      };
    }),
    policy: {
      data_spaces_text: `${page.required_data_space_ids.length} Data Space`,
      classification: CLASSIFICATION[page.classification] ?? page.classification,
      viewer_rule: 'Cần quyền trên mọi nguồn của trang',
    },
    links: (raw.links ?? []).map((l) => ({
      direction: 'out' as const,
      title: titles.get(l.to_page_id) ?? 'Trang liên kết',
      page_id: l.to_page_id,
    })),
    // The version names its certifier by id; the name is known when the viewer can read it.
    certified_by_name: raw.version?.certified_by
      ? (people.get(raw.version.certified_by) ?? null)
      : null,
  };
  return {
    ...readSummary(page),
    ...(raw.display ?? derived),
    body: raw.version?.body ?? '',
    version: raw.version?.version ?? page.latest_version_no,
    certified_at: raw.version?.certified_at ?? null,
    external_source: page.has_external_source,
    version_count: page.latest_version_no,
  };
}

export const getKnowledgePage = async (id: string) => {
  const [raw, pages] = await Promise.all([
    ok<RenderedWire>(api.GET('/v1/knowledge-pages/{id}', { params: { path: { id } } })),
    listKnowledgePages().catch(() => null),
  ]);
  const people =
    raw.version?.certified_by && !raw.display
      ? await personNames([raw.version.certified_by])
      : new Map<string, string>();
  return readRendered(
    raw,
    new Map<string, string>(pages?.items.map((p) => [p.id, p.title]) ?? []),
    people,
  );
};

export const listKnowledgePageVersions = async (id: string) => {
  const page = await ok<Page<Schemas['KnowledgeVersionView']>>(
    api.GET('/v1/knowledge-pages/{id}/versions', { params: { path: { id } } }),
  );
  return {
    ...page,
    items: page.items.map(
      (v): KnowledgePageVersion => ({
        id: v.id,
        version: v.version,
        status: v.status as KnowledgePageVersion['status'],
        change_note: v.change_note,
        change_size: v.change_size === 'major' ? 'major' : 'minor',
        created_at: v.created_at,
      }),
    ),
  };
};

/* ─── Viết trang ─────────────────────────────────────────────────────── */

type SourceIn = Schemas['SourceIn'];
/** A source as the editor lists it: what the version sends, and whether a claim cites it. */
export type KnowledgeSource = SourceIn & { cited: boolean };

/** What a new version starts from: the latest version's text, sources, claims, figures, links. */
export interface KnowledgeDraftBase {
  body: string;
  summary: string;
  sources: KnowledgeSource[];
  rest: Pick<Schemas['KnowledgeVersionCreate'], 'claims' | 'figures' | 'links'>;
}

const SUBJECT: Record<KnowledgeKind, Schemas['KnowledgePageCreate']['subject_kind']> = {
  metric: 'metric',
  entity: 'organization',
  source: 'dataset',
  topic: 'topic',
};

/**
 * The newest version, whatever its state, so a second edit builds on the first draft. Its claims,
 * figures and links are carried as they are: each names its source by the link's id, kept as the
 * source_key, so they still cite the same sources in the new version.
 */
export async function getKnowledgeDraftBase(pageId: string): Promise<KnowledgeDraftBase> {
  const versions = await ok<Page<Schemas['KnowledgeVersionView']>>(
    api.GET('/v1/knowledge-pages/{id}/versions', { params: { path: { id: pageId } } }),
  );
  const latest = [...versions.items].sort((a, b) => b.version - a.version)[0];
  if (!latest) return { body: '', summary: '', sources: [], rest: { claims: [] } };
  const raw = await ok<Schemas['RenderedKnowledgePage']>(
    api.GET('/v1/knowledge-page-versions/{id}', { params: { path: { id: latest.id } } }),
  );
  const cited = new Set([
    ...(raw.claims ?? []).map((c) => c.source_link_id),
    ...(raw.figures ?? []).map((f) => f.source_link_id),
  ]);
  return {
    body: raw.version?.body ?? '',
    summary: raw.version?.summary ?? '',
    sources: (raw.sources ?? []).map((s) => ({
      source_key: s.id,
      source_kind: s.source_kind as SourceIn['source_kind'],
      source_ref: s.source_ref,
      source_label: s.source_label,
      dataset_version_id: s.dataset_version_id,
      external: s.external,
      content_sha256: s.content_sha256,
      data_space_id: s.data_space_id,
      classification: s.classification as SourceIn['classification'],
      cited: cited.has(s.id),
    })),
    rest: {
      claims: (raw.claims ?? []).map((c) => ({
        anchor: c.anchor,
        statement: c.statement,
        subject_key: c.subject_key,
        attribute: c.attribute,
        period: c.period,
        source_key: c.source_link_id,
        valid_from: c.valid_from,
        valid_to: c.valid_to,
        figure_condition: c.figure_condition as Record<string, unknown> | null,
      })),
      figures: (raw.figures ?? []).map((f) => ({
        token: f.token,
        binding_kind: f.binding_kind as 'metric' | 'aggregate',
        metric_code: f.metric_code,
        aggregate_code: f.aggregate_code,
        dataset_id: f.dataset_id,
        params: (f.params ?? {}) as Record<string, unknown>,
        display_format: f.display_format as Schemas['FigureIn']['display_format'],
        source_key: f.source_link_id,
      })),
      links: (raw.links ?? []).map((l) => ({
        to_page_id: l.to_page_id,
        link_kind: l.link_kind as Schemas['LinkIn']['link_kind'],
      })),
    },
  };
}

interface KnowledgeVersionInput {
  body: string;
  summary: string;
  change_note: string;
  change_size: 'minor' | 'major';
  sources: KnowledgeSource[];
  rest: KnowledgeDraftBase['rest'];
}

const versionBody = (input: KnowledgeVersionInput): Schemas['KnowledgeVersionCreate'] => ({
  body: input.body,
  summary: input.summary || null,
  change_note: input.change_note || null,
  change_size: input.change_size,
  origin: 'manual',
  sources: input.sources.map(({ cited: _cited, ...source }) => source),
  ...input.rest,
});

/** POST /v1/knowledge-pages/{id}/versions: a draft; nothing is served until it is certified. */
export const createKnowledgeVersion = (pageId: string, input: KnowledgeVersionInput) =>
  ok<Schemas['KnowledgeVersionView']>(
    api.POST('/v1/knowledge-pages/{id}/versions', {
      params: { path: { id: pageId } },
      body: versionBody(input),
    }),
  );

/** A new page (draft, owned by the writer); answers its first version. */
export async function createKnowledgePage(
  page: { title: string; kind: KnowledgeKind; index_summary: string },
  first: KnowledgeVersionInput,
) {
  const me = await getMe();
  const created = await ok<Schemas['KnowledgePageView']>(
    api.POST('/v1/knowledge-pages', {
      body: {
        kind: page.kind,
        subject_kind: SUBJECT[page.kind],
        slug: nameCode(page.title, 'trang', { separator: '-' }),
        title: page.title,
        index_summary: page.index_summary || null,
        owner_id: me.id,
      },
    }),
  );
  return createKnowledgeVersion(created.id, first);
}

/** Sent for review: the page owner gets a knowledge_page proposal in Cần bạn. */
export const submitKnowledgeVersion = (id: string) =>
  ok<Schemas['KnowledgeVersionView']>(
    api.POST('/v1/knowledge-page-versions/{id}:submit', { params: { path: { id } } }),
  );

/** A reviewed version becomes the served one; the certifier is neither author nor reviewer. */
export const certifyKnowledgeVersion = (id: string, note?: string) =>
  ok<Schemas['KnowledgeVersionView']>(
    api.POST('/v1/knowledge-page-versions/{id}:certify', {
      params: { path: { id } },
      body: note ? { note } : {},
    }),
  );

/** Pages are never deleted: a retired one leaves the index, its versions stay citable. */
export const retireKnowledgePage = (id: string, reason: string) =>
  ok<Schemas['KnowledgePageView']>(
    api.POST('/v1/knowledge-pages/{id}:retire', { params: { path: { id } }, body: { reason } }),
  );

/* ─── Rà soát tri thức (UC-07-11) ─────────────────────────────────────── */

/** The latest lint run, in the screen's terms; what the api's run cannot say is null (PROPOSAL). */
export interface KnowledgeLintRun {
  id: string;
  finished_at: string | null;
  page_count: number;
  open_findings: number;
  stale_pages: number | null;
  skipped_source_pct: number;
  duration_minutes: number | null;
  /** "tối đa 30 phút, 50 thẻ Cần bạn" */
  limits_text: string;
  /** "lượt dùng mô hình chạy chủ nhật 02:00" */
  schedule_text: string;
}

export type FindingKind =
  | 'contradiction'
  | 'expired_claim'
  | 'decertified_source'
  | 'orphan'
  | 'metric_without_page'
  | 'undefined_term'
  | 'stale_condition'
  | 'policy_drift'
  | 'retired_metric';

/** The api's finding kinds (knowledge_lint_finding.kind) by the screen's names. */
const KIND: Record<string, FindingKind> = {
  orphan_page: 'orphan',
  source_decertified: 'decertified_source',
};

export type FindingAction =
  | 'propose_edit'
  | 'mark_stale'
  | 'retire_page'
  | 'create_page'
  | 'dismiss'
  | 'reassign';

/** GET /v1/knowledge-findings — KnowledgeLintFinding. */
export interface KnowledgeFinding {
  id: string;
  severity: 'high' | 'medium' | 'low';
  kind: FindingKind;
  /** PROPOSAL: the page (or pages, term, metric) it is about, in words. */
  subject_text: string;
  detail: string;
  status: 'open' | 'resolved' | 'dismissed';
  /** PROPOSAL: the two sides of a contradiction, or other evidence lines. */
  evidence: { label: string; value: string }[];
  /** PROPOSAL: the agent's suggested action, in a sentence. */
  suggestion: string | null;
}

export type LintRunWire = Schemas['KnowledgeRunView'] & Partial<KnowledgeLintRun>;

/** Skipped sources are the ones whose hash did not change since the last run. */
function readLintRun(raw: LintRunWire): KnowledgeLintRun {
  const minutes =
    raw.started_at && raw.finished_at
      ? Math.round((Date.parse(raw.finished_at) - Date.parse(raw.started_at)) / 60_000)
      : null;
  return {
    id: raw.id,
    finished_at: raw.finished_at,
    page_count: raw.page_count ?? raw.pages_analyzed,
    open_findings: raw.open_findings ?? raw.findings_count,
    stale_pages: raw.stale_pages ?? null,
    skipped_source_pct:
      raw.skipped_source_pct ??
      (raw.sources_seen > 0
        ? Math.round((raw.sources_skipped_unchanged / raw.sources_seen) * 100)
        : 0),
    duration_minutes: raw.duration_minutes ?? minutes,
    limits_text: raw.limits_text ?? `tối đa ${raw.page_limit} trang`,
    schedule_text: raw.schedule_text ?? '',
  };
}

/** A2: GET /v1/knowledge-runs ?kind ?status — the newest finished lint run first. */
export const getLatestLintRun = async () => {
  const page = await ok<Page<LintRunWire>>(
    api.GET('/v1/knowledge-runs', {
      params: {
        query: {
          kind: 'lint',
          status: 'succeeded',
        },
      },
    }),
  );
  return { ...page, items: page.items.map(readLintRun) };
};

export type FindingWire = Schemas['FindingView'] &
  Partial<Pick<KnowledgeFinding, 'subject_text' | 'evidence' | 'suggestion'>>;

/** `detail` is jsonb: a sentence, or an object whose text or message says it. */
const detailText = (detail: unknown): string => {
  if (typeof detail === 'string') return detail;
  if (typeof detail === 'object' && detail !== null) {
    const { text, message } = detail as { text?: unknown; message?: unknown };
    if (typeof text === 'string') return text;
    if (typeof message === 'string') return message;
  }
  return '';
};

const readFinding = (raw: FindingWire, titles: Map<string, string>): KnowledgeFinding => ({
  id: raw.id,
  severity: raw.severity as KnowledgeFinding['severity'],
  kind: KIND[raw.kind] ?? (raw.kind as FindingKind),
  subject_text:
    raw.subject_text ??
    [raw.page_id, raw.related_page_id]
      .map((id) => (id ? titles.get(id) : undefined))
      .filter(Boolean)
      .join(' ↔ '),
  detail: detailText(raw.detail),
  status: raw.status as KnowledgeFinding['status'],
  evidence: raw.evidence ?? [],
  suggestion: raw.suggestion ?? null,
});

/** The pages' titles name what each finding is about. */
export const listOpenFindings = async () => {
  const [page, pages] = await Promise.all([
    ok<Page<FindingWire>>(
      api.GET('/v1/knowledge-findings', { params: { query: { status: 'open', page_size: 500 } } }),
    ),
    listKnowledgePages().catch(() => null),
  ]);
  const titles = new Map<string, string>(pages?.items.map((p) => [p.id, p.title]) ?? []);
  return { ...page, items: page.items.map((f) => readFinding(f, titles)) };
};

/** A2: one of six fixed actions; dismiss needs a reason (BR-166, hidden 90 days). */
export const resolveFinding = async (
  id: string,
  body: { action: FindingAction; reason?: string; assignee_id?: string },
) =>
  readFinding(
    await ok<FindingWire>(
      api.POST('/v1/knowledge-findings/{id}:resolve', { params: { path: { id } }, body }),
    ),
    new Map<string, string>(),
  );

/* ─── Lưu câu trả lời thành tri thức (UC-07-12) ───────────────────────── */

/**
 * What saving an answer starts from: the answer (A2: GET /v1/answers/{id}) and the page of the
 * knowledge index it fits best (A2: GET /v1/knowledge/index?q=). The paragraph and its figure
 * placeholders bound to the query (BR-162) are built by the server when it saves, so the dialog
 * shows the answer, not a preview of the paragraph.
 */
interface KnowledgeDraft {
  answer_text: string;
  target_page: { id: string; title: string } | null;
}

export async function getKnowledgeDraft(answerId: string): Promise<KnowledgeDraft> {
  const answer = await ok<Schemas['AnswerView']>(
    api.GET('/v1/answers/{id}', { params: { path: { id: answerId } } }),
  );
  // The index is only a suggestion: without it the user picks the page.
  const index = await ok<Page<Schemas['KnowledgeIndexEntry']>>(
    api.GET('/v1/knowledge/index', {
      params: {
        query: {
          q: answer.text.slice(0, 200),
          limit: 1,
        },
      },
    }),
  ).catch(() => null);
  const top = index?.items[0];
  return { answer_text: answer.text, target_page: top ? { id: top.id, title: top.title } : null };
}

/**
 * A2: POST /v1/knowledge-pages:from-answer (202) — the answer becomes a version of the target
 * page, sent for review at once, its numbers placeholders bound to their query; 422
 * business_rule_violated with every reason when it cannot be (a number not traced, personal data,
 * a forecast, BR-167). A paragraph goes to an existing page; a page is a new one. A target the
 * caller may not write is answered with a new page of their Data Space (target_refused).
 */
export const saveAnswerToKnowledge = (body: {
  answer_id: string;
  mode: 'paragraph' | 'page';
  target_page_id?: string;
  title?: string;
  note?: string;
}) =>
  ok<Schemas['SavebackAccepted']>(
    api.POST('/v1/knowledge-pages:from-answer', {
      body: {
        ...body,
        mode: body.mode === 'paragraph' ? 'append' : 'new_page',
      } satisfies Schemas['FromAnswer'],
    }),
  );
