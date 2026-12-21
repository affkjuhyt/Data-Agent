import { listDataSpaces } from './api';
import { type Page, api, ok } from './client';
import { personNames } from './me';
import type { components } from './schema';

/*
 * The semantic layer screens of P07 (UC-07-02, UC-07-06, UC-07-09): the entity model and its
 * relationships, the business glossary with the questions the agent did not understand, and the
 * context-layer evaluation. A2: GET/POST /v1/entities, GET/PATCH /v1/entities/{key} and its
 * :submit, :retire and /parts, GET/POST /v1/terms,
 * GET /v1/unmapped-phrases, GET /v1/eval-sets and /v1/eval-sets/{id}, POST /v1/eval-sets/{id}/runs.
 * The screen-only fields (the diagram's layout, an entity's facts in words, a term's reading
 * fields) are not in the api's views: the mock sends them under `display` and the screens do
 * without them otherwise (docs/design/ui.md §6.2).
 */

/* ─── Mô hình thực thể ──────────────────────────────────────────────── */

export interface EntityNode {
  id: string;
  key: string;
  name: string;
  /** "Core · customers" */
  source_text: string;
  columns: string[];
  /** The primary table: what a new relationship joins on; null for an entity with none. */
  dataset_id: string | null;
  /** Not yet accepted: the compiler and the agent do not read it. */
  draft: boolean;
  /** A change of it waits for review. */
  pending: boolean;
  /** A mock frame may still send these. The diagram ignores them and lays nodes out from relationships. */
  x: number;
  y: number;
}

export interface EntityDetail {
  key: string;
  name: string;
  description: string;
  facts: { label: string; value: string }[];
  sources: { label: string; role: string; tone: 'success' | 'info' | 'neutral' }[];
  synonyms: string[];
  metrics: string[];
  more_metrics: number;
  dimensions: components['schemas']['EntityDimension'][];
  measures: components['schemas']['EntityMeasure'][];
  /** The joins of the entity's table, one row each: the diagram draws one line per pair of
   * entities, so roles of the same calendar (order, ship, due date) only part here. */
  relationships: EntityRelationshipRow[];
}

/** What the screen needs to change an entity, read from the api alone (never from `display`). */
export interface EntityReview {
  id: string;
  status: string;
  dataset_id: string | null;
  key_columns: string[];
  /** The description as stored: an edit compares with it. */
  stored_description: string | null;
  /** "tên, cột khoá" or "ngừng dùng": what waits for review; null when nothing does. */
  pending: string | null;
  /** Why the last key check failed; null when it passed or never ran, or (active) a change was
   * accepted since. */
  check_failed: string | null;
  /** Why table and key cannot change and the entity cannot be retired; null when nothing uses it. */
  in_use: string | null;
  /** The dimension and measure ops waiting for review; null when no such change waits. */
  pending_parts: PartOps | null;
}

/** One change of an entity's dimensions and measures (POST /v1/entities/{key}/parts). */
export type PartOps = {
  dimensions: components['schemas']['DimensionOp'][];
  measures: components['schemas']['MeasureOp'][];
};

export interface EntityRelationshipRow {
  id: string;
  text: string;
  status: string;
  /** Active: it can be retired (POST /v1/relationships/{id}:retire, a proposal). */
  active: boolean;
}

const RELATIONSHIP_STATUS: Record<string, string> = {
  active: 'Đang dùng',
  pending_review: 'Chờ duyệt',
  rejected: 'Đã gỡ',
};

/*
 * The model of one Data Space, nodes and relationships. A relationship waiting for review
 * (BR-100) is drawn but marked: the compiler does not join on it yet. Agent-inferred ones arrive
 * that way on their own; there is no "suggest now" verb.
 */
export interface EntityModel {
  title: string;
  entities: EntityNode[];
  relationships: { from: string; to: string; cardinality: string; pending: boolean }[];
  /** The entity shown on the right on first open. */
  focus: string;
}

export type EntityViewWire = components['schemas']['EntityView'] & {
  display?: Partial<EntityNode>;
};
export type EntityPageWire = Page<EntityViewWire> & {
  display?: Partial<Pick<EntityModel, 'title' | 'focus'>>;
};
export type EntityDetailWire = components['schemas']['EntityDetail'] & {
  display?: Partial<EntityDetail>;
};

/** relationship.cardinality: one_to_one, many_to_one, one_to_many — read from the left end. */
const CARDINALITY: Record<string, string> = {
  one_to_one: '1 — 1',
  many_to_one: 'n — 1',
  one_to_many: '1 — n',
};

export function readEntityModel(raw: EntityPageWire): EntityModel {
  // A retired entity is gone from the model; a code is never reused, so its row stays.
  const entities = raw.items.filter((entity) => entity.status !== 'retired');
  const relationships = new Map<string, EntityModel['relationships'][number]>();
  entities.forEach((entity) =>
    (entity.relationships ?? []).forEach((relation) => {
      // The other end of a table no entity is declared on is not on the diagram.
      const from = relation.from_entity ?? relation.from_dataset_id;
      const to = relation.to_entity ?? relation.to_dataset_id;
      const key = `${from}>${to}`;
      if (!relationships.has(key))
        relationships.set(key, {
          from,
          to,
          cardinality: CARDINALITY[relation.cardinality] ?? relation.cardinality,
          pending: relation.status === 'pending_review',
        });
    }),
  );
  return {
    title: raw.display?.title ?? 'Mô hình thực thể',
    entities: entities.map((entity) => ({
      id: entity.id,
      key: entity.key,
      name: entity.name,
      source_text: entity.primary_dataset?.name ?? 'Chưa gắn bảng',
      columns: entity.key_columns,
      dataset_id: entity.primary_dataset?.id ?? null,
      draft: entity.status === 'draft',
      pending: Boolean(entity.pending_change),
      x: 0,
      y: 0,
      ...entity.display,
    })),
    relationships: [...relationships.values()],
    focus: raw.display?.focus ?? entities[0]?.key ?? '',
  };
}

const FIELD_NAMES: Record<string, string> = {
  name: 'tên',
  description: 'mô tả',
  primary_dataset_id: 'bảng',
  key_columns: 'cột khoá',
};

function pendingText(change: EntityDetailWire['pending_change']): string | null {
  if (!change) return null;
  if (change.action === 'create') return 'thực thể mới';
  if (change.action === 'retire') return 'ngừng dùng';
  if (change.action === 'parts') return 'chiều, measure';
  return Object.keys(change.fields)
    .map((field) => FIELD_NAMES[field] ?? field)
    .join(', ');
}

function inUseText(raw: EntityDetailWire): string | null {
  const [dimensions, measures, metrics] = [raw.dimensions, raw.measures, raw.metrics].map(
    (list) => list?.length ?? 0,
  );
  if (raw.status !== 'active' || dimensions + measures + metrics === 0) return null;
  return `Đang có ${dimensions} chiều, ${measures} measure và ${metrics} chỉ số dùng thực thể này; muốn đổi bảng hoặc khoá thì khai báo thực thể mới.`;
}

function readReview(raw: EntityDetailWire): EntityReview {
  const check = raw.check_result as
    | { passed?: unknown; reason?: unknown; checked_at?: unknown }
    | null
    | undefined;
  const checkedSince =
    raw.status === 'draft' ||
    (typeof check?.checked_at === 'string' &&
      Date.parse(check.checked_at) > Date.parse(raw.updated_at));
  return {
    id: raw.id,
    status: raw.status,
    dataset_id: raw.primary_dataset?.id ?? null,
    key_columns: raw.key_columns,
    stored_description: raw.description,
    pending: pendingText(raw.pending_change),
    check_failed:
      check?.passed === false && typeof check.reason === 'string' && checkedSince
        ? check.reason
        : null,
    in_use: inUseText(raw),
    pending_parts: partsOf(raw.pending_change),
  };
}

function partsOf(change: EntityDetailWire['pending_change']): PartOps | null {
  if (change?.action !== 'parts') return null;
  const fields = change.fields as Partial<PartOps>;
  return { dimensions: fields.dimensions ?? [], measures: fields.measures ?? [] };
}

/** Without `display`: the keys, the primary table and the metrics; the api has no synonyms here. */
export function readEntityDetail(raw: EntityDetailWire): EntityDetail & EntityReview {
  return {
    key: raw.key,
    name: raw.name,
    description: raw.description ?? '',
    facts: [{ label: 'Khoá', value: raw.key_columns.join(', ') || 'Chưa xác định' }],
    sources: raw.primary_dataset
      ? [{ label: raw.primary_dataset.name, role: 'Chính', tone: 'success' }]
      : [],
    synonyms: [],
    metrics: (raw.metrics ?? []).map((metric) => metric.display_name ?? metric.code),
    more_metrics: 0,
    dimensions: raw.dimensions ?? [],
    measures: raw.measures ?? [],
    relationships: (raw.relationships ?? []).map((r) => ({
      id: r.id,
      text: `${r.from_entity ?? 'bảng'}(${r.from_columns.join(', ')}) → ${r.to_entity ?? 'bảng'}(${r.to_columns.join(', ')})`,
      status: RELATIONSHIP_STATUS[r.status] ?? r.status,
      active: r.status === 'active',
    })),
    ...raw.display,
    ...readReview(raw),
  };
}

export const getEntityModel = async () =>
  readEntityModel(
    await ok<EntityPageWire>(api.GET('/v1/entities', { params: { query: { page_size: 500 } } })),
  );

type SynonymWire = components['schemas']['SynonymView'];

/** Approved synonyms (GET /v1/synonyms); a pending or rejected one does not steer the agent. */
const activeSynonyms = async (query: { target_kind?: string; target_id?: string } = {}) =>
  (
    await ok<Page<SynonymWire>>(
      api.GET('/v1/synonyms', { params: { query: { ...query, page_size: 500 } } }),
    ).catch(() => null)
  )?.items.filter((s) => s.status === 'active') ?? [];

export const getEntity = async (key: string) => {
  const raw = await ok<EntityDetailWire>(
    api.GET('/v1/entities/{key}', { params: { path: { key } } }),
  );
  const entity = readEntityDetail(raw);
  if (raw.display?.synonyms) return entity;
  const synonyms = await activeSynonyms({ target_kind: 'entity', target_id: raw.id });
  return { ...entity, synonyms: synonyms.map((s) => s.phrase) };
};

/** POST /v1/entities (steward): a draft whose key the worker checks before it is proposed. */
export const createEntity = async (body: components['schemas']['EntityCreate']) =>
  ok<components['schemas']['EntityView']>(api.POST('/v1/entities', { body }));

/** PATCH /v1/entities/{key} with only the changed fields. A draft is edited and checked again; an
 * active entity is left as it is until the proposal is accepted. If-Match comes from client.ts. */
export const updateEntity = async (key: string, patch: components['schemas']['EntityPatch']) =>
  ok<components['schemas']['EntityView']>(
    api.PATCH('/v1/entities/{key}', { params: { path: { key } }, body: patch }),
  );

/** A draft's parts are written at once (200); an active entity's wait for review (202). If-Match
 * is the entity's, from client.ts. */
export const updateEntityParts = async (key: string, parts: PartOps) =>
  ok<EntityDetailWire>(
    api.POST('/v1/entities/{key}/parts', { params: { path: { key } }, body: parts }),
  );

/** A draft whose key check failed, sent again once its data is fixed. */
export const submitEntity = async (key: string) =>
  ok<components['schemas']['EntityView']>(
    api.POST('/v1/entities/{key}:submit', { params: { path: { key } } }),
  );

/** Asks for an active entity to go (it stays active until someone else accepts the proposal);
 * a draft is retired at once. */
export const retireEntity = async (key: string, reason: string) =>
  ok<components['schemas']['EntityView']>(
    api.POST('/v1/entities/{key}:retire', { params: { path: { key } }, body: { reason } }),
  );

/** POST /v1/relationships (steward): the join is declared and waits for review (BR-100). */
export const createRelationship = async (body: components['schemas']['RelationshipCreate']) =>
  ok<components['schemas']['RelationshipView']>(api.POST('/v1/relationships', { body }));

/** GET /v1/entity-links: the links waiting for a decision (admin_data or steward). */
export const listPendingEntityLinks = async () =>
  ok<Page<components['schemas']['EntityLinkView']>>(
    api.GET('/v1/entity-links', { params: { query: { status: 'pending', page_size: 100 } } }),
  );

/** `confirmed` must point at the reference catalogue (BR-169): the route refuses it without one. */
export const decideEntityLink = async (
  id: string,
  status: 'confirmed' | 'rejected',
  referenceEntityId: string | null = null,
) =>
  ok<components['schemas']['EntityLinkView']>(
    api.POST('/v1/entity-links/{id}:decide', {
      params: { path: { id } },
      body: { status, reference_entity_id: referenceEntityId },
    }),
  );

/** The columns of a table, for the pickers of a new relationship. */
export const getDatasetColumns = async (id: string) =>
  (await ok(api.GET('/v1/datasets/{id}', { params: { path: { id } } }))).columns ?? [];

/** Asks for an active join to go: a proposal someone else decides in the inbox; it stays active
 * until then. */
export const retireRelationship = async (id: string, reason: string) =>
  ok(
    api.POST('/v1/relationships/{id}:retire', {
      params: { path: { id } },
      body: { reason },
    }),
  );

/* ─── Chuẩn kiểu dữ liệu nghiệp vụ (DF-36) ──────────────────────────── */

export type DataElementWire = components['schemas']['DataElementView'];

export const listDataElements = async (query?: { status?: string }) =>
  ok<Page<DataElementWire>>(
    api.GET('/v1/data-elements', { params: { query: { page_size: 500, ...query } } }),
  );

export const createDataElement = async (body: components['schemas']['DataElementCreate']) =>
  ok<DataElementWire>(api.POST('/v1/data-elements', { body }));

export const updateDataElement = async (
  id: string,
  patch: components['schemas']['DataElementPatch'],
) =>
  ok<DataElementWire>(
    api.PATCH('/v1/data-elements/{id}', { params: { path: { id } }, body: patch }),
  );

export const retireDataElement = async (id: string) =>
  ok<DataElementWire>(api.POST('/v1/data-elements/{id}:retire', { params: { path: { id } } }));

/* ─── Hạn định nghiệp vụ (DF-28) ─────────────────────────────────────── */

export type BusinessConditionWire = components['schemas']['BusinessConditionView'];
type BusinessConditionDetailWire = components['schemas']['BusinessConditionDetail'];

export const listBusinessConditions = async (query?: { status?: string; q?: string }) =>
  ok<Page<BusinessConditionWire>>(
    api.GET('/v1/business-conditions', { params: { query: { page_size: 500, ...query } } }),
  );

export const getBusinessCondition = async (id: string) =>
  ok<BusinessConditionDetailWire>(
    api.GET('/v1/business-conditions/{id}', { params: { path: { id } } }),
  );

export const createBusinessCondition = async (
  body: components['schemas']['BusinessConditionCreate'],
) => ok<BusinessConditionDetailWire>(api.POST('/v1/business-conditions', { body }));

export const createBusinessConditionVersion = async (
  id: string,
  body: components['schemas']['BusinessConditionVersionCreate'],
) =>
  ok<components['schemas']['BusinessConditionVersionView']>(
    api.POST('/v1/business-conditions/{id}/versions', { params: { path: { id } }, body }),
  );

export const submitBusinessConditionVersion = async (id: string, version: number) =>
  ok<components['schemas']['BusinessConditionVersionView']>(
    api.POST('/v1/business-conditions/{id}/versions/{version}:submit', {
      params: { path: { id, version } },
    }),
  );

export const updateBusinessCondition = async (
  id: string,
  patch: components['schemas']['BusinessConditionPatch'],
) =>
  ok<BusinessConditionWire>(
    api.PATCH('/v1/business-conditions/{id}', { params: { path: { id } }, body: patch }),
  );

export const retireBusinessCondition = async (id: string) =>
  ok<void>(api.DELETE('/v1/business-conditions/{id}', { params: { path: { id } } }));

/* ─── Từ điển nghiệp vụ ─────────────────────────────────────────────── */

/** A2: GlossaryTerm; `view=glossary` asks for the reading shape (PROPOSAL). */
export interface GlossaryEntry {
  id: string;
  term: string;
  maps_to: string;
  synonyms: string;
  data_space_text: string;
  status: 'certified' | 'ambiguous' | 'draft';
  meanings: { label: string; expression: string; default: boolean }[];
  ambiguity_rule: string | null;
  owner_name: string;
  usage_text: string;
}

/** GET /v1/terms as the api sends it (TermView), with the PROPOSAL reading fields. */
export type GlossaryWire = components['schemas']['TermView'] &
  Partial<
    Pick<
      GlossaryEntry,
      'maps_to' | 'synonyms' | 'data_space_text' | 'ambiguity_rule' | 'owner_name' | 'usage_text'
    >
  >;

/** `meanings` is jsonb: the entries with a label are kept, `default_meaning` marks one. */
const readMeanings = (raw: GlossaryWire): GlossaryEntry['meanings'] =>
  (Array.isArray(raw.meanings) ? raw.meanings : []).flatMap((m: unknown, i: number) => {
    if (typeof m !== 'object' || m === null) return [];
    const { label, expression } = m as { label?: unknown; expression?: unknown };
    if (typeof label !== 'string') return [];
    return [
      {
        label,
        expression: typeof expression === 'string' ? expression : '',
        default: raw.default_meaning === i,
      },
    ];
  });

/** An active term with more than one meaning is ambiguous; one not yet approved is a draft. */
function readGlossary(
  raw: GlossaryWire,
  spaces: Map<string, string>,
  synonyms: SynonymWire[] = [],
  /** Creators' names by id: whoever wrote the term down is named as its owner. */
  owners: ReadonlyMap<string, string> = new Map(),
): GlossaryEntry {
  const meanings = readMeanings(raw);
  return {
    id: raw.id,
    term: raw.term,
    maps_to: raw.maps_to ?? raw.definition,
    // The approved synonyms filed under this term (SynonymView.glossary_term_id).
    synonyms:
      raw.synonyms ||
      synonyms
        .filter((s) => s.glossary_term_id === raw.id)
        .map((s) => s.phrase)
        .join(', '),
    // TermView names its Data Space by id: its name is the viewer's space of that id.
    data_space_text: raw.data_space_text || (spaces.get(raw.data_space_id) ?? ''),
    status: raw.status !== 'active' ? 'draft' : meanings.length > 1 ? 'ambiguous' : 'certified',
    meanings,
    ambiguity_rule: raw.ambiguity_rule ?? null,
    owner_name: raw.owner_name ?? (raw.created_by ? owners.get(raw.created_by) : undefined) ?? '',
    usage_text: raw.usage_text ?? '',
  };
}

/** `view=glossary` (PROPOSAL) asks for the reading fields; the api sends TermView. */
export const listGlossary = async () => {
  const [page, spaces, synonyms] = await Promise.all([
    ok<Page<GlossaryWire>>(
      api.GET('/v1/terms', { params: { query: { view: 'glossary', page_size: 500 } } }),
    ),
    listDataSpaces().catch(() => null),
    activeSynonyms(),
  ]);
  const names = new Map((spaces?.items ?? []).map((d) => [d.id, d.name]));
  // A retired term is out of the glossary; it read as "draft" and was counted with the others.
  const kept = page.items.filter((t) => t.status !== 'retired');
  const owners = await personNames(kept.map((t) => t.created_by));
  return { ...page, items: kept.map((t) => readGlossary(t, names, synonyms, owners)) };
};

/** GET /v1/unmapped-phrases: what the agent did not understand, the most asked first (UC-07-09). */
export interface UnknownPhrase {
  id: string;
  phrase: string;
  count: number;
  suggestion: string;
  /** What "Thêm" sends to POST /v1/terms. */
  draft: { term: string; definition: string };
}

/** PROPOSAL: the suggestion in words and the draft "Thêm" sends; the mock sends them. */
export type UnknownPhraseWire = components['schemas']['UnmappedPhraseView'] &
  Partial<Pick<UnknownPhrase, 'suggestion' | 'draft'>>;

/** suggested_target is jsonb: a sentence, or the target's label or code. */
const suggestionOf = (target: unknown): string => {
  if (typeof target === 'string') return target;
  if (typeof target !== 'object' || target === null) return '';
  const { label, code } = target as { label?: unknown; code?: unknown };
  const text = typeof label === 'string' ? label : typeof code === 'string' ? code : '';
  return text ? `Đề xuất: ${text}` : '';
};

const readUnknown = (raw: UnknownPhraseWire): UnknownPhrase => ({
  id: raw.id,
  phrase: raw.phrase_norm,
  count: raw.ask_count,
  suggestion: raw.suggestion ?? suggestionOf(raw.suggested_target),
  draft: raw.draft ?? { term: raw.phrase_norm, definition: '' },
});

export const listUnknownPhrases = async () => {
  const page = await ok<Page<UnknownPhraseWire>>(
    api.GET('/v1/unmapped-phrases', { params: { query: { page_size: 500 } } }),
  );
  return { ...page, items: page.items.map(readUnknown) };
};

/** A2: POST /v1/terms — a new term waits for review (pending_review). */
export const createTerm = async (body: { term: string; definition: string }) =>
  readGlossary(await ok<GlossaryWire>(api.POST('/v1/terms', { body })), new Map());

/* ─── Đánh giá lớp ngữ cảnh ─────────────────────────────────────────── */

/** A2: GET /v1/eval-sets/{id} — the context-layer set with its runs and the latest run's misses. */
export interface ContextEval {
  id: string;
  /** The set's name; a context set is named after its Data Space. */
  data_space_name: string;
  kpis: { label: string; value: string; note: string; tone: 'success' | 'error' | 'neutral' }[];
  runs: {
    id: string;
    label: string;
    change: string;
    correct: number;
    total: number;
    /** "97,5%", or "—" while the run has no pass rate. */
    rate: string;
    delta: number;
    result: 'published' | 'released' | 'blocked' | 'running' | 'failed';
  }[];
  latest_run_label: string;
  misses: { id: string; question: string; expected: string; understood: string; cause: string }[];
}

export type EvalSetWire = components['schemas']['EvalSetDetail'] & {
  display?: Partial<ContextEval>;
};
export type EvalSetRowWire = components['schemas']['EvalSetView'];

/** What an item's input, expectation or answer says: its `question` or `text`, else the json. */
export const textFrom = (value: unknown): string => {
  if (typeof value === 'string') return value;
  if (typeof value === 'object' && value !== null) {
    // An item's input is {question}, its expectation and the run's answer often {text}.
    const { question, text } = value as { question?: unknown; text?: unknown };
    if (typeof question === 'string') return question;
    if (typeof text === 'string') return text;
  }
  return value === null || value === undefined ? '—' : JSON.stringify(value);
};

const rate = (v: number | string | null | undefined) =>
  v === null || v === undefined ? null : `${Math.round(Number(v) * 1000) / 10}`.replace('.', ',');

/*
 * Adapt A3's eval-set detail. A run that adds regressions against its baseline is blocked from
 * publishing; one without is released. The change a run tried is its subject_version.
 */
export function readContextEval(raw: EvalSetWire): ContextEval {
  const runs = raw.runs ?? [];
  const latest = raw.latest_run ?? runs[0] ?? null;
  const passed = latest?.passed ?? 0;
  const failed = latest?.failed ?? 0;
  const total = latest?.item_count ?? passed + failed;
  const pct = rate(latest?.pass_rate);
  return {
    id: raw.id,
    data_space_name: raw.name,
    kpis: [
      {
        label: 'Bộ câu hỏi chuẩn',
        value: `${raw.item_count ?? total} câu`,
        note: `tối thiểu ${raw.min_items} câu`,
        tone: 'neutral',
      },
      {
        label: 'Trả lời đúng',
        value: `${passed} / ${total}`,
        note: pct === null ? '—' : `tỷ lệ ${pct}%`,
        tone: 'success',
      },
      {
        label: 'Trả lời sai',
        value: `${failed}`,
        note: 'theo lượt gần nhất',
        tone: failed ? 'error' : 'neutral',
      },
      {
        label: 'Từ chối đúng',
        value: `${latest?.correct_refusals ?? 0}`,
        note: 'thiếu quyền hoặc thiếu dữ liệu',
        tone: 'neutral',
      },
    ],
    runs: runs.map((run) => ({
      id: run.id,
      label: `#${run.id.slice(0, 8)} · ${run.started_at.slice(8, 10)}/${run.started_at.slice(5, 7)}`,
      change: run.subject_version,
      correct: run.passed,
      total: run.item_count,
      rate: rate(run.pass_rate) === null ? '—' : `${rate(run.pass_rate)}%`,
      delta: -run.regressions,
      result:
        run.status === 'running' || run.status === 'failed'
          ? run.status
          : run.regressions > 0
            ? 'blocked'
            : run.id === latest?.id
              ? 'published'
              : 'released',
    })),
    latest_run_label: latest ? `#${latest.id.slice(0, 8)}` : '—',
    misses: (raw.failures ?? []).map((failure) => ({
      id: failure.item.id,
      question: textFrom(failure.item.input),
      expected: textFrom(failure.item.expected),
      understood: textFrom(failure.result.actual),
      cause: failure.result.cause ?? '—',
    })),
    ...raw.display,
  };
}

export const getContextEval = async (id: string) =>
  readContextEval(
    await ok<EvalSetWire>(api.GET('/v1/eval-sets/{id}', { params: { path: { id } } })),
  );

/** A2: GET /v1/eval-sets?subject_type=context — the sets of the current Data Space. */
export const listEvalSets = async () => {
  const page = await ok<Page<EvalSetRowWire>>(
    api.GET('/v1/eval-sets', {
      params: {
        query: {
          subject_type: 'context',
          page_size: 500,
        },
      },
    }),
  );
  return {
    ...page,
    items: page.items.map((item) => ({
      id: item.id,
      data_space_name: item.name,
      status: item.status,
    })),
  };
};

/** A2: POST /v1/eval-sets/{id}/runs (202) */
export const runContextEval = async (id: string) =>
  ok<{ id: string; status: string }>(
    api.POST('/v1/eval-sets/{id}/runs', { params: { path: { id } }, body: {} }),
  );
