import { V1Error, v1Send, type Page, api, ok, okAs } from './client';
import { personNames } from './me';
import type { components } from './schema';
import type { SqlBrowseTable } from '../sqlText';
import { awaitQueryRun, getQueryRows, getQuerySql } from './explore';

/*
 * Data preparation (P06, UC-06-01…05): the SQL editor and its derived datasets, transformation
 * pipelines built by conversation with the Agent Chuẩn bị dữ liệu, their output table and
 * schedule, approved write-back to a source system, and lineage. A2 "Chuẩn bị dữ liệu" names the
 * resources (pipeline, derived table, write-back, lineage); fields and endpoints marked PROPOSAL
 * are what the screens need in a shape A3 does not fix yet. Data marts, data products and
 * quality rules (UC-06-06/07) live in dataProducts.ts.
 */

/* ─── SQL (v3.1 · Dữ liệu · SQL, UC-06-01 nhánh SQL) ──────────────────── */

export interface SqlColumn {
  name: string;
  type: string;
}

export interface SqlResult {
  id: string;
  columns: string[];
  /** Cells as the warehouse returns them; masked columns already carry the mask. */
  rows: (string | number | null)[][];
  row_count: number;
  /** The statement returned its whole limit: there may be more rows than row_count. */
  capped: boolean;
  duration_ms: number;
  /** PROPOSAL: "Rủi ro tín dụng" — the Data Space whose permissions applied; null on the api. */
  permission_scope: string | null;
  /** PROPOSAL: columns the policy masked for this caller ("cột customer_id đã che"). */
  masked_columns: string[];
  /** How many data policies the run applied (QueryRunView.policies_applied). */
  policies_applied: number;
  /** The statement after the policy rewrite (GET .../sql). Null when that read fails. */
  sql_executed: string | null;
}

/** A1.4's largest page; the api refuses a bigger page_size. */
const PAGE_SIZE = 500;
const MAX_PAGES = 20;

/**
 * Every page of a cursor list (A1.4). One read stops at 500 rows while the screens count and
 * search a list as if it were whole, so a list is read on until its token is empty — a page may
 * be empty and still carry one. A repeated token or MAX_PAGES (10,000 rows) ends the loop; the
 * token it stopped at is handed back, so a caller can tell the list was cut.
 */
export async function allPages<T>(
  read: (page: { page_size: number; page_token?: string }) => Promise<Page<T>>,
): Promise<Page<T>> {
  const items: T[] = [];
  let token = '';
  for (let page = 0; page < MAX_PAGES; page += 1) {
    const got = await read({ page_size: PAGE_SIZE, page_token: token || undefined });
    items.push(...got.items);
    if (!got.next_page_token || got.next_page_token === token)
      return { items, next_page_token: '' };
    token = got.next_page_token;
  }
  return { items, next_page_token: token };
}

const listDatasets = async (): Promise<DatasetRow[]> =>
  (
    await allPages((page) =>
      ok<Page<DatasetRow>>(api.GET('/v1/datasets', { params: { query: page } })),
    )
  ).items;

/** Tables the caller may query. Columns stay on the detail, loaded when a table is opened. */
export const getSqlCatalog = async (): Promise<{ tables: SqlBrowseTable[] }> => {
  const datasets = await listDatasets();
  const sourceNames = new Map<string, string>();
  await Promise.all(
    [...new Set(datasets.map((dataset) => dataset.source_id).filter(Boolean))].map(
      async (sourceId) => {
        const source = await ok<{ id: string; name: string }>(
          api.GET('/v1/sources/{id}', { params: { path: { id: sourceId! } } }),
        ).catch(() => null);
        if (source) sourceNames.set(source.id, source.name);
      },
    ),
  );
  return {
    tables: datasets.map((dataset) => ({
      id: dataset.id,
      schema: dataset.schema_name,
      name: dataset.table_name,
      qualified: tableName(dataset),
      description: dataset.description ?? null,
      sourceId: dataset.source_id,
      sourceName: dataset.source_id ? (sourceNames.get(dataset.source_id) ?? null) : null,
    })),
  };
};

/** Columns of one dataset, fetched when its row in the schema browser is opened. */
export const loadSqlColumns = async (id: string): Promise<SqlColumn[]> => {
  const detail = await ok<components['schemas']['DatasetDetail']>(
    api.GET('/v1/datasets/{id}', { params: { path: { id } } }),
  );
  return (detail.columns ?? []).map((column) => ({
    name: column.name,
    type: column.data_type,
  }));
};

/** Read-only SQL through the canonical query-run worker and policy path. */
export const runSql = async (sql: string, limit = 500): Promise<SqlResult> => {
  const run = await ok<components['schemas']['QueryRunView']>(
    api.POST('/v1/query-runs', {
      body: {
        sql,
        limit,
      },
    }),
  );
  const finished = await awaitQueryRun(run);
  const rows = await getQueryRows(finished.id, limit);
  const executed = await getQuerySql(finished.id).catch(() => null);
  const policy = finished as typeof finished & {
    permission_scope?: string;
    masked_columns?: string[];
  };
  return {
    id: finished.id,
    columns: rows.columns.map((column) => column.name),
    rows: rows.rows as SqlResult['rows'],
    row_count: finished.row_count ?? rows.rows.length,
    // row_count is what the run returned after the limit (query/executor.py), never more.
    capped: (finished.row_count ?? rows.rows.length) >= limit,
    duration_ms: finished.duration_ms ?? 0,
    // QueryRunView names neither the scope nor the masked columns, only the policies' ids.
    permission_scope: policy.permission_scope ?? null,
    masked_columns: policy.masked_columns ?? [],
    policies_applied: finished.policies_applied?.length ?? 0,
    sql_executed: executed?.sql_executed ?? null,
  };
};

/**
 * There is no format endpoint: sql-formatter (MIT) lays the statement out here, keywords upper
 * case, a clause per line, a subquery indented, strings and comments untouched. Loaded on first
 * use with its PostgreSQL dialect only, so the workbench's bundle does not carry it. A statement
 * it cannot read (another engine's syntax) is given back as written rather than failing.
 */
export const formatSql = async (sql: string): Promise<{ sql: string }> => {
  const { formatDialect, postgresql } = await import('sql-formatter');
  try {
    return {
      sql: formatDialect(sql.trim(), { dialect: postgresql, keywordCase: 'upper', tabWidth: 2 }),
    };
  } catch {
    return { sql: sql.trim() };
  }
};

/** Certified metrics, so a statement that names one can open that definition. */
export const listSqlMetrics = async () => {
  const page = await ok<Page<components['schemas']['MetricView']>>(
    api.GET('/v1/metrics', {
      params: {
        query: {
          certified: true,
          page_size: 100,
        },
      },
    }),
  );
  return page.items.map((metric) => ({
    id: metric.id,
    code: metric.code,
    version: metric.current_version,
  }));
};

/** A finished statement kept as a SQL tile of a session. */
export const saveSqlToSession = (workspaceId: string, runId: string, title: string) =>
  ok<components['schemas']['TileView']>(
    api.POST('/v1/workspaces/{id}/tiles', {
      params: { path: { id: workspaceId } },
      body: {
        kind: 'sql',
        title,
        spec: { query_run_id: runId },
      } as unknown as components['schemas']['TileCreate'],
    }),
  );

/* ─── Bảng dẫn xuất (UC-06-02) ────────────────────────────────────────── */

export type WriteMode = 'replace' | 'append' | 'merge';
export type DatasetRefresh = 'after_etl' | 'hourly' | 'manual';
export type DatasetAccess = 'inherit' | 'owner_only';

/** A2: catalog.dataset row written by SQL or a pipeline; versions kept 30 (BR). */
export interface DerivedTable {
  id: string;
  /** schema.table, e.g. "prep.loans_retail". */
  name: string;
  data_space_id: string;
  write_mode: WriteMode;
  refresh: DatasetRefresh;
  access: DatasetAccess;
  version: number;
}

/** "Hộp thoại · saveDataset": POST /v1/derived-tables from the SQL in the editor. */
export const createDerivedTable = (body: {
  name: string;
  data_space_id: string;
  refresh: DatasetRefresh;
  access: DatasetAccess;
  sql: string;
  write_mode?: WriteMode;
}) =>
  // The api requires write_mode; a table saved from the editor is a new one.
  ok<DerivedTable>(api.POST('/v1/derived-tables', { body: { write_mode: 'replace', ...body } }));

/* ─── Pipeline (UC-06-01, UC-06-03) ───────────────────────────────────── */

/**
 * The last run's outcome when the PROPOSAL run summary says it; otherwise the pipeline's own
 * state in A2 (draft, active, paused).
 */
export type PipelineStatus =
  | 'succeeded'
  | 'failed'
  | 'running'
  | 'waiting_input'
  | 'draft'
  | 'active'
  | 'paused';

/** GET /v1/pipelines — one row of "P06 · Pipeline · Danh sách". */
export interface Pipeline {
  id: string;
  name: string;
  /**
   * PROPOSAL: the person or agent that owns it, as shown ("Agent Chuẩn bị dữ liệu"). '' on the
   * api, which sends owner_id only and has no read of a user's name by id for every caller.
   */
  owner_name: string;
  step_count: number;
  /** "raw.ld_loans", "crm" — the inputs as written, in order. */
  inputs: string[];
  /** The derived table it writes; null while it is a draft. */
  output_table: string | null;
  /** PROPOSAL: the schedule in words ("Sau job ld_loans", "Hằng ngày 04:00"). */
  schedule_text: string;
  last_run: { started_at: string; duration_s: number } | null;
  status: PipelineStatus;
  /** The dataset its lineage starts from: the table it writes, or its first input while a draft
   *  writes none; null when it names neither. */
  lineage_id?: string | null;
}

type PipelineDisplayWire = Partial<Pipeline> & {
  input_table?: string;
  input_rows?: number;
  preview_sample?: number;
  steps?: PipelineStep[];
  messages?: PrepMessage[];
};
export type PipelineDetailWire = components['schemas']['PipelineDetail'] & {
  display?: PipelineDisplayWire;
  messages?: PrepMessage[];
};
type PipelineWire = components['schemas']['PipelineView'] & { display?: PipelineDisplayWire };
type DatasetRow = components['schemas']['services__api__modules__catalog__schemas__DatasetView'];

/** The schedule in words from cron, the job it follows, or the pipelines it waits for. */
const scheduleOf = (raw: components['schemas']['PipelineView']) =>
  raw.trigger_on_job_id
    ? 'Sau job nạp'
    : raw.depends_on_pipeline_ids.length
      ? `Sau ${raw.depends_on_pipeline_ids.length} pipeline`
      : raw.cron
        ? `Theo lịch ${raw.cron}`
        : 'Chạy tay';

/*
 * PipelineView names its inputs by dataset id and says nothing of the last run: the inputs are
 * named from the datasets, the last run is read from the detail (listPipelines).
 */
function readPipeline(raw: PipelineWire, tables: Map<string, string>): Pipeline {
  const base: Pipeline = {
    id: raw.id,
    name: raw.name,
    owner_name: '',
    step_count: Array.isArray(raw.steps) ? raw.steps.length : 0,
    inputs: raw.input_dataset_ids.map((id) => tables.get(id) ?? id),
    output_table: raw.target_dataset_id ? (tables.get(raw.target_dataset_id) ?? null) : null,
    schedule_text: scheduleOf(raw),
    last_run: null,
    status: raw.status as PipelineStatus,
    lineage_id: raw.target_dataset_id ?? raw.input_dataset_ids[0] ?? null,
  };
  return raw.display ? { ...base, ...raw.display, id: raw.id, lineage_id: base.lineage_id } : base;
}

/** The rows after each step of the last run (worker-agent pipelines.py totals_check.step_rows)
 *  and the input it read; nothing writes counts into the pipeline's steps themselves. */
function measuredRows(run: PipelineDetailWire['last_run']): { input: number; after: number[] } {
  const check = run?.totals_check as { step_rows?: unknown } | null | undefined;
  const after = Array.isArray(check?.step_rows)
    ? check.step_rows.filter((n): n is number => typeof n === 'number')
    : [];
  // A run measured before step_rows were kept says nothing per step.
  return { input: after.length ? (run?.rows_in ?? after[0]) : 0, after };
}

const readPipelineSteps = (raw: PipelineDetailWire): PipelineStep[] => {
  const measured = measuredRows(raw.last_run ?? null);
  return (Array.isArray(raw.steps) ? raw.steps : []).flatMap((value, index) => {
    if (typeof value !== 'object' || value === null) return [];
    const step = value as Record<string, unknown>;
    const title = typeof step.description === 'string' ? step.description : `Bước ${index + 1}`;
    const sql = typeof step.code === 'string' ? step.code : '';
    const rowsIn =
      typeof step.rows_in === 'number'
        ? step.rows_in
        : index === 0
          ? measured.input
          : (measured.after[index - 1] ?? 0);
    const rowsOut =
      typeof step.rows_out === 'number' ? step.rows_out : (measured.after[index] ?? 0);
    return [
      {
        seq: index + 1,
        title,
        sql,
        rows_in: rowsIn,
        rows_out: rowsOut,
        is_new: step.is_new === true,
        kind_label:
          typeof step.kind_label === 'string'
            ? step.kind_label
            : typeof step.kind === 'string'
              ? step.kind
              : null,
      },
    ];
  });
};

/** Adapt A3's PipelineDetail to the richer presentation shape used by the pipeline screens. */
export function readPipelineDetail(
  raw: PipelineDetailWire,
  tables: Map<string, string>,
): PipelineDetail {
  // Unit/demo handlers already return the screen shape; keep them usable while the real API is
  // switched on, but adapt A3's PipelineDetail below when input_dataset_ids is present.
  if (!Array.isArray(raw.input_dataset_ids)) return raw as unknown as PipelineDetail;
  const display = raw.display;
  if (display) {
    return {
      ...readPipeline({ ...raw, ...display } as PipelineWire, tables),
      input_table: display.input_table ?? '',
      input_rows: display.input_rows ?? 0,
      preview_sample: display.preview_sample ?? 10_000,
      steps: display.steps ?? readPipelineSteps(raw),
      messages: display.messages ?? raw.messages ?? [],
    };
  }
  const base = readPipeline(raw, tables);
  const lastRun = raw.last_run ?? null;
  return {
    ...base,
    input_table: raw.input_dataset_ids.map((id) => tables.get(id) ?? id).join(', '),
    input_rows:
      lastRun && !(lastRun.mode === 'preview' && lastRun.sample_rows !== null)
        ? (lastRun.rows_in ?? null)
        : null,
    preview_sample: lastRun?.sample_rows ?? 10_000,
    steps: readPipelineSteps(raw),
    messages: raw.messages ?? [],
  };
}

const tableName = (d: DatasetRow) =>
  d.schema_name ? `${d.schema_name}.${d.table_name}` : d.table_name;

export const listPipelines = async (): Promise<Page<Pipeline>> => {
  const [page, datasets] = await Promise.all([
    ok<Page<PipelineWire>>(api.GET('/v1/pipelines', { params: { query: { page_size: 500 } } })),
    ok<Page<DatasetRow>>(api.GET('/v1/datasets', { params: { query: { page_size: 500 } } })).catch(
      () => null,
    ),
  ]);
  const tables = new Map<string, string>(datasets?.items.map((d) => [d.id, tableName(d)]) ?? []);
  // PipelineView says nothing of runs: the last one is on each pipeline's detail.
  const lastRuns = new Map(
    await Promise.all(
      page.items
        .filter((p) => !p.display)
        .map(async (p) => {
          const detail = await ok<PipelineDetailWire>(
            api.GET('/v1/pipelines/{id}', { params: { path: { id: p.id } } }),
          ).catch(() => null);
          return [p.id, runOf(detail?.last_run ?? null)] as const;
        }),
    ),
  );
  // Owners are ids; GET /v1/principals names them for any reader.
  const owners = await personNames(page.items.filter((p) => !p.display).map((p) => p.owner_id));
  return {
    ...page,
    items: page.items.map((p) => {
      const base = readPipeline(p, tables);
      const row = { ...base, owner_name: base.owner_name || owners.get(p.owner_id) || '' };
      return lastRuns.get(p.id) ? { ...row, last_run: lastRuns.get(p.id)! } : row;
    }),
  };
};

/** A run's start and length; one still going has no length yet and is not a last run. */
function runOf(run: PipelineDetailWire['last_run'] | null): Pipeline['last_run'] {
  if (!run?.started_at || !run.finished_at) return null;
  const seconds = (Date.parse(run.finished_at) - Date.parse(run.started_at)) / 1000;
  return { started_at: run.started_at, duration_s: Math.max(0, seconds) };
}

/**
 * A2: POST /v1/pipelines (PipelineCreate) — a draft on its input datasets; the conversation starts
 * empty. The screen names the input table ("raw.ld_loans"), so it is found among the datasets
 * first; 422 when no dataset has that name.
 */
export const createPipeline = async (body: { name: string; input_table: string }) => {
  const wanted = body.input_table.trim();
  const found = await ok<Page<DatasetRow>>(
    api.GET('/v1/datasets', {
      params: {
        query: {
          q: wanted.split('.').pop(),
          page_size: 50,
        },
      },
    }),
  );
  const dataset = found.items.find((d) => tableName(d) === wanted || d.table_name === wanted);
  if (!dataset) throw new V1Error(422, 'validation_failed', `Không tìm thấy bảng ${wanted}.`);
  return createPipelineFrom(
    { name: body.name, input_dataset_ids: [dataset.id] },
    new Map([[dataset.id, tableName(dataset)]]),
  );
};

type PipelineCreate = components['schemas']['PipelineCreate'];

/** POST /v1/pipelines with what the form holds; `names` reads the inputs back by name. */
export const createPipelineFrom = async (
  body: Pick<PipelineCreate, 'name' | 'input_dataset_ids' | 'instruction' | 'scope'>,
  names: Map<string, string>,
) => readPipeline(await v1Send<PipelineWire>('POST', '/pipelines', body), names);

/** PATCH /v1/pipelines/{id}: turn on, pause, or back to draft. */
export const setPipelineStatus = async (id: string, status: 'draft' | 'active' | 'paused') =>
  ok(api.PATCH('/v1/pipelines/{id}', { params: { path: { id } }, body: { status } }));

/** A2: POST /v1/pipelines/{id}/runs (202); 409 while a run is going (no overlapping runs). */
export const runPipeline = async (id: string) =>
  ok<{ id: string }>(api.POST('/v1/pipelines/{id}/runs', { params: { path: { id } } }));

/* ─── Làm sạch bằng hội thoại (UC-06-01) ──────────────────────────────── */

export interface PipelineStep {
  seq: number;
  title: string;
  /** Every step is readable SQL (BR: no hidden logic). */
  sql: string;
  rows_in: number;
  rows_out: number;
  /** PROPOSAL: added by the last agent turn and not yet test-run. */
  is_new: boolean;
  /** PROPOSAL: the kind of change in one word ("lọc"), when it is not a row delta. */
  kind_label: string | null;
}

export interface PrepMessage {
  id: string;
  author: 'user' | 'agent';
  text: string;
}

/** GET /v1/pipelines/{id} — with its steps and the conversation that built them. */
export interface PipelineDetail extends Pipeline {
  input_table: string;
  /** The input's rows as the last run that read all of it counted them; null after a sampled
   *  preview, whose rows_in is the sample's size, or before any run. */
  input_rows: number | null;
  /** PROPOSAL: previews run on this many rows ("xem trước trên 1.000 dòng"). */
  preview_sample: number;
  steps: PipelineStep[];
  /** PROPOSAL: the conversation with the Agent Chuẩn bị dữ liệu (A2 keeps it on the pipeline). */
  messages: PrepMessage[];
}

/** PROPOSAL: GET /v1/pipelines/{id}/steps/{seq}/preview — one column before and after a step. */
/** One step run on its source: the rows a filter or dedupe drops, any other step's output. */
export interface StepPreview {
  seq: number;
  kind: string;
  shows: 'dropped' | 'output';
  columns: string[];
  rows: unknown[][];
  truncated: boolean;
}

/** The pipeline the api answers, its datasets named by table (unnamed if the list fails). */
async function readNamed(request: Promise<{ data?: unknown }>): Promise<PipelineDetail> {
  const [raw, datasets] = await Promise.all([
    ok(request) as Promise<PipelineDetailWire>,
    ok<Page<DatasetRow>>(api.GET('/v1/datasets', { params: { query: { page_size: 500 } } })).catch(
      () => null,
    ),
  ]);
  const tables = new Map<string, string>(datasets?.items.map((d) => [d.id, tableName(d)]) ?? []);
  return readPipelineDetail(raw, tables);
}

export const getPipeline = async (id: string): Promise<PipelineDetail> =>
  readNamed(api.GET('/v1/pipelines/{id}', { params: { path: { id } } }));

/**
 * A2: GET /v1/pipelines/{id}/steps/{seq}/preview names the query run previewing the step (queued
 * when the steps changed); its rows are read like any run's, under the caller's policy.
 */
export const getStepPreview = async (id: string, seq: number): Promise<StepPreview> => {
  const step = await ok<components['schemas']['StepPreview']>(
    api.GET('/v1/pipelines/{id}/steps/{seq}/preview', { params: { path: { id, seq } } }),
  );
  await awaitQueryRun({ id: step.query_run_id, status: step.status } as Parameters<
    typeof awaitQueryRun
  >[0]);
  const rows = await getQueryRows(step.query_run_id, 50);
  return {
    seq: step.seq,
    kind: step.kind,
    shows: step.shows,
    columns: rows.columns.map((c) => c.name),
    rows: rows.rows,
    truncated: rows.truncated,
  };
};

/**
 * A2: POST /v1/pipelines/{id}/messages — the agent answers, adds or edits steps, and asks back
 * instead of guessing on ambiguous data. Answers the pipeline as it now is (PipelineDetail), read
 * like getPipeline's so the header and the steps keep their names until the next poll.
 */
export const sendPrepMessage = async (id: string, text: string) =>
  readNamed(api.POST('/v1/pipelines/{id}/messages', { params: { path: { id } }, body: { text } }));

/** A2: POST /v1/pipelines/{id}:preview with no sample — every step on the full input, nothing written. */
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export const testRunPipeline = async (id: string) => {
  // sample_rows null: every step on the whole input, nothing written.
  const queued = await ok(
    api.POST('/v1/pipelines/{id}:preview', {
      params: { path: { id } },
      body: { sample_rows: null },
    }),
  );
  // The worker runs it: follow the pipeline's last run until this one has finished.
  let run = queued;
  const deadline = Date.now() + 120_000;
  while (run.status === 'running') {
    if (Date.now() > deadline)
      throw new V1Error(504, 'timeout', 'Chạy thử quá lâu; xem lại sau trong danh sách pipeline.');
    await sleep(1000);
    const raw = await ok<PipelineDetailWire>(
      api.GET('/v1/pipelines/{id}', { params: { path: { id } } }),
    );
    if (raw.last_run && raw.last_run.id === queued.id) run = raw.last_run;
  }
  if (run.status !== 'succeeded')
    throw new V1Error(422, 'run_failed', run.error ?? 'Chạy thử không thành công.');
  const started = new Date(run.started_at).getTime();
  const finished = run.finished_at ? new Date(run.finished_at).getTime() : started;
  // rows_dropped is one entry per dropping step: {step, kind, rows, condition}.
  const dropped = (Array.isArray(run.rows_dropped) ? run.rows_dropped : []).reduce<number>(
    (sum, d) =>
      sum + (typeof (d as { rows?: unknown }).rows === 'number' ? (d as { rows: number }).rows : 0),
    0,
  );
  return {
    rows_out: run.rows_out ?? 0,
    excluded_rows: dropped,
    duration_s: Math.max(0, finished - started) / 1000,
  };
};

/* ─── Lưu thành bảng & lịch chạy (UC-06-02, UC-06-03) ─────────────────── */

export type ScheduleMode = 'after_source' | 'cron' | 'manual';

export interface Option {
  value: string;
  label: string;
}

/** PROPOSAL: GET /v1/pipelines/{id}/output-draft — what saving the pipeline would create. */
export interface OutputDraft {
  table_name: string;
  data_space_id: string;
  write_mode: WriteMode;
  /** from_step 0: the column is one of the inputs'. */
  columns: { name: string; type: string; from_step: number; is_new: boolean }[];
  columns_status?: 'ready' | 'pending' | 'failed';
  /** PROPOSAL: who reads the table now or will ("Pipeline “Mart rủi ro tín dụng” sẽ đọc…"). */
  consumers_text: string | null;
  /** The ingestion jobs the pipeline can run after. */
  input_jobs: Option[];
  /** People and channels that can be told about a failure. */
  notify_options: Option[];
}

/*
 * What saving sends: :materialize takes the table's name only (it lands in the pipeline's Data
 * Space, replaced on every run), the schedule what ScheduleRequest takes.
 */
interface PublishPipeline {
  table_name: string;
  schedule: {
    mode: ScheduleMode;
    after_job_id: string | null;
    cron: string | null;
    retries: number;
  };
}

/**
 * A2: GET /v1/pipelines/{id}/output-draft. Its columns are read from the steps previewed on the
 * source; while those runs are going (`columns_status` pending) the draft is read again.
 */
export const getOutputDraft = async (id: string) => {
  const deadline = Date.now() + 60_000;
  for (;;) {
    const draft = await okAs<OutputDraft>(
      api.GET('/v1/pipelines/{id}/output-draft', { params: { path: { id } } }),
    );
    if (draft.columns_status !== 'pending' || Date.now() > deadline) return draft;
    await sleep(1000);
  }
};

/**
 * A2 saves in two calls: POST :materialize (the table, in the pipeline's own Data Space, always
 * replaced by the worker) and PUT /schedule. The run is followed on GET /v1/pipelines/{id}
 * (last_run) until it has written the table; a failed run's reason is the error shown.
 */
export const publishPipeline = async (id: string, body: PublishPipeline) => {
  // The table lands in the work schema: the api takes a plain name, not schema.table.
  const tableName = body.table_name.split('.').at(-1)?.trim() ?? '';
  const run = await ok<
    components['schemas']['services__api__modules__pipeline__schemas__Accepted']
  >(
    api.POST('/v1/pipelines/{id}:materialize', {
      params: { path: { id } },
      body: { table_name: tableName },
    }),
  );
  const cron = body.schedule.mode === 'cron' ? body.schedule.cron : null;
  await ok(
    api.PUT('/v1/pipelines/{id}/schedule', {
      params: { path: { id } },
      body: {
        cron,
        work_calendar_id: null,
        trigger_on_job_id:
          body.schedule.mode === 'after_source' ? (body.schedule.after_job_id ?? null) : null,
        depends_on_pipeline_ids: [],
        no_overlap: true,
        on_failure: body.schedule.retries > 0 ? 'retry_then_notify' : 'notify',
      },
    }),
  );
  const deadline = Date.now() + 120_000;
  for (;;) {
    const raw = await ok<PipelineDetailWire>(
      api.GET('/v1/pipelines/{id}', { params: { path: { id } } }),
    );
    const last = raw.last_run;
    if (last && last.id === run.id && last.status !== 'running') {
      if (last.status !== 'succeeded' || !raw.target_dataset_id)
        throw new V1Error(422, 'run_failed', last.error ?? 'Pipeline chạy không thành công.');
      return {
        table: {
          id: raw.target_dataset_id,
          name: tableName,
          data_space_id: raw.data_space_id,
          write_mode: 'replace' as WriteMode,
          refresh: 'manual' as DatasetRefresh,
          access: 'inherit' as DatasetAccess,
          version: 1,
        } satisfies DerivedTable,
        schedule_text:
          body.schedule.mode === 'manual'
            ? 'chạy thủ công'
            : body.schedule.mode === 'cron'
              ? `chạy theo lịch ${cron}`
              : 'chạy sau job nạp dữ liệu',
      };
    }
    if (Date.now() > deadline)
      throw new V1Error(504, 'timeout', 'Pipeline chạy quá lâu; xem lại trong danh sách pipeline.');
    await sleep(1000);
  }
};

/* ─── Hộp thoại · Lịch chạy (UC-06-03) ────────────────────────────────── */

export type ScheduleKind = 'daily' | 'after_source' | 'business_hours' | 'cron';

/** PUT /v1/pipelines/{id}/schedule; GET remains a frontend compatibility projection. */
export interface PipelineSchedule {
  kind: ScheduleKind;
  cron: string | null;
  /** Skipping days off is running on a work calendar: the scheduler skips its days off. */
  skip_holidays: boolean;
  /** The work calendar the pipeline runs on (ScheduleRequest.work_calendar_id). */
  work_calendar_id?: string | null;
  no_overlap: boolean;
  retry_and_notify: boolean;
  /** "sau job nạp Core banking" — what "Khi nguồn có dữ liệu mới" waits for. */
  after_source_label: string;
  /** "Kỹ sư dữ liệu" — who is told after the retries fail. */
  notify_label: string;
  /** Preserved API id for an existing source-triggered schedule. */
  after_source_job_id?: string | null;
}

const cronForSchedule = (schedule: PipelineSchedule) =>
  schedule.kind === 'daily'
    ? '30 6 * * *'
    : schedule.kind === 'business_hours'
      ? '0 8-17 * * 1-5'
      : schedule.kind === 'cron'
        ? schedule.cron
        : null;

export const getPipelineSchedule = async (id: string) =>
  ok<components['schemas']['ScheduleRequest'] & Partial<PipelineSchedule>>(
    api.GET('/v1/pipelines/{id}/schedule', { params: { path: { id } } }),
  ).then((schedule) => {
    const kind =
      schedule.kind ??
      (schedule.cron ? 'cron' : schedule.trigger_on_job_id ? 'after_source' : 'daily');
    return {
      kind: kind as ScheduleKind,
      cron: schedule.cron ?? null,
      skip_holidays: !!schedule.work_calendar_id,
      work_calendar_id: schedule.work_calendar_id ?? null,
      no_overlap: schedule.no_overlap ?? true,
      retry_and_notify:
        schedule.on_failure === 'retry_then_notify' || schedule.retry_and_notify === true,
      after_source_label:
        schedule.after_source_label ?? schedule.trigger_on_job_id ?? 'job nạp dữ liệu',
      notify_label:
        schedule.notify_label ??
        (schedule.on_failure === 'skip' ? 'Không thông báo' : 'Người phụ trách pipeline'),
      after_source_job_id: schedule.trigger_on_job_id ?? null,
    };
  });

/** The body of PUT /schedule and of :preview: what decides when the pipeline runs. */
const scheduleBody = (schedule: PipelineSchedule) => ({
  cron: cronForSchedule(schedule),
  trigger_on_job_id:
    schedule.kind === 'after_source' ? (schedule.after_source_job_id ?? null) : null,
  no_overlap: schedule.no_overlap,
  on_failure: schedule.retry_and_notify ? ('retry_then_notify' as const) : ('notify' as const),
  work_calendar_id: schedule.skip_holidays ? (schedule.work_calendar_id ?? null) : null,
});

/**
 * The organisation's work calendar (GET /v1/calendars, the default one, else the only one):
 * what "skip days off" runs a pipeline on. null when there is none or it cannot be read.
 */
export const getWorkCalendar = async (): Promise<{ id: string; name: string } | null> => {
  const page = await ok(api.GET('/v1/calendars', { params: { query: { page_size: 50 } } })).catch(
    () => null,
  );
  const items = page?.items ?? [];
  const calendar = items.find((c) => c.is_default) ?? (items.length === 1 ? items[0] : null);
  return calendar ? { id: calendar.id, name: calendar.name } : null;
};

/** The schedule in words, by the api: the next runs of the cron, the job it follows. */
export const previewSchedule = async (id: string, schedule: PipelineSchedule) =>
  ok(
    api.POST('/v1/pipelines/{id}/schedule:preview', {
      params: { path: { id } },
      body: scheduleBody(schedule),
    }),
  );

/** Saves the schedule and says it back as the preview does, so the list shows what was saved. */
export const savePipelineSchedule = async (id: string, schedule: PipelineSchedule) => {
  await ok(
    api.PUT('/v1/pipelines/{id}/schedule', {
      params: { path: { id } },
      body: { ...scheduleBody(schedule), depends_on_pipeline_ids: [] },
    }),
  );
  const { text } = await previewSchedule(id, schedule);
  return { schedule_text: text };
};

/* ─── Ghi ngược có duyệt (UC-06-04) ───────────────────────────────────── */

export type WritebackStatus =
  | 'pending_approval'
  | 'changes_requested'
  | 'rejected'
  | 'approved'
  | 'written';

export interface Writeback {
  id: string;
  /** "WB-0042" */
  code: string;
  title: string;
  status: WritebackStatus;
  /** PROPOSAL: who proposed what, and where it goes, in one line. */
  summary_text: string;
  /** Always a staging table; Data Agent never writes the business table (BR). */
  target_table: string;
  row_count: number;
  /** A sample of the change, masked as the viewer may see it. */
  changes: { subject: string; before: string | null; after: string; reason: string }[];
  /** The dry run on the staging table. */
  checks: { ok: boolean; text: string }[];
  /** Always two, in order. */
  approvers: {
    name: string;
    role_label: string;
    state: 'pending' | 'waiting_previous' | 'approved' | 'rejected';
  }[];
  /** PROPOSAL: whether the caller is the approver whose turn it is. */
  can_decide: boolean;
  after_approval_text: string;
  rollback_text: string;
  proposal_id?: string | null;
}

export type WritebackWire = components['schemas']['WritebackView'];

const objectOf = (value: unknown): Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};

const textOf = (value: unknown, fallback = '') => (typeof value === 'string' ? value : fallback);

const numberOf = (value: unknown, fallback = 0) =>
  typeof value === 'number' && Number.isFinite(value) ? value : fallback;

const changesOf = (value: unknown): Writeback['changes'] => {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    const row = objectOf(item);
    if (typeof row.subject !== 'string' || typeof row.after !== 'string') return [];
    return [
      {
        subject: row.subject,
        before: typeof row.before === 'string' ? row.before : null,
        after: row.after,
        reason: textOf(row.reason),
      },
    ];
  });
};

const checksOf = (value: unknown): Writeback['checks'] => {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    const row = objectOf(item);
    if (typeof row.ok !== 'boolean' || typeof row.text !== 'string') return [];
    return [{ ok: row.ok, text: row.text }];
  });
};

/** Adapt A3's auditable writeback request to the richer approval screen shape. */
export function readWriteback(raw: WritebackWire): Writeback {
  // Unit/demo handlers already return the screen shape; keep them usable while the API is enabled.
  if ('code' in raw || 'title' in raw) return raw as unknown as Writeback;

  const summary = objectOf(raw.diff_summary);
  const checks = checksOf(summary.checks);
  const totals = objectOf(raw.totals_check);
  if (typeof totals.ok === 'boolean' && typeof totals.text === 'string') {
    checks.push({ ok: totals.ok, text: totals.text });
  }
  const rowCount = numberOf(summary.row_count, numberOf(summary.rows, 0));
  const rawStatus = String(raw.status);
  const status = rawStatus as WritebackStatus;
  const pending = rawStatus === 'submitted' || rawStatus === 'pending_approval';
  return {
    id: raw.id,
    code: raw.id,
    title: `Ghi ngược vào ${raw.target_table}`,
    status: ['pending_approval', 'changes_requested', 'rejected', 'approved', 'written'].includes(
      status,
    )
      ? rawStatus === 'submitted'
        ? 'pending_approval'
        : status
      : 'pending_approval',
    summary_text: `Yêu cầu ghi ngược ${rowCount.toLocaleString('vi-VN')} dòng vào ${raw.target_table}.`,
    target_table: raw.target_table,
    row_count: rowCount,
    changes: changesOf(summary.changes ?? summary.sample),
    checks,
    // WritebackView names no approver and no step: the screen says who decides in words.
    approvers: [],
    // decideWriteback decides the writeback through this proposal; without it every decision fails.
    proposal_id: raw.proposal_id ?? null,
    can_decide: pending && Boolean(raw.proposal_id),
    after_approval_text: 'Yêu cầu sẽ được xử lý theo quy trình phê duyệt của tổ chức.',
    rollback_text: raw.snapshot_ref
      ? `Có thể khôi phục từ snapshot ${raw.snapshot_ref}.`
      : 'Snapshot khôi phục chưa được cung cấp.',
  };
}

export const listOpenWritebacks = () =>
  ok<Page<WritebackWire>>(
    api.GET('/v1/writebacks', { params: { query: { status: 'submitted', page_size: 50 } } }),
  ).then((page) => ({
    ...page,
    items: page.items.map(readWriteback),
  }));

export const getWriteback = async (id: string) => {
  const raw = await ok<WritebackWire>(api.GET('/v1/writebacks/{id}', { params: { path: { id } } }));
  return readWriteback(raw);
};

/** A2: :approve — the caller's step; the second approval writes to the staging table. */
export const approveWriteback = async (id: string) => decideWriteback(id, { decision: 'accept' });

export const rejectWriteback = async (id: string, reason: string) =>
  decideWriteback(id, { decision: 'reject', note: reason });

export const requestWritebackChanges = async (id: string, note: string) =>
  decideWriteback(id, { decision: 'request_changes', note });

type WritebackDecision =
  | { decision: 'accept' }
  | { decision: 'reject'; note: string }
  | { decision: 'request_changes'; note: string };

async function decideWriteback(id: string, body: WritebackDecision): Promise<Writeback> {
  const current = await getWriteback(id);
  if (!current.proposal_id)
    throw new Error('Lệnh ghi ngược chưa có proposal phê duyệt từ hệ thống.');
  await ok(
    api.POST('/v1/proposals/{id}:decide', { params: { path: { id: current.proposal_id } }, body }),
  );
  return getWriteback(id);
}

/* ─── Dòng dữ liệu (UC-06-05) ─────────────────────────────────────────── */

export type LineageKind =
  | 'source'
  | 'raw_table'
  | 'pipeline_table'
  | 'mart'
  | 'metric'
  | 'report'
  | 'agent';

export interface LineageNode {
  id: string;
  label: string;
  kind: LineageKind;
  /** "nguồn · Oracle", "bảng thô · 10:41", "chỉ số · chứng nhận". */
  detail_text: string;
  /** Stale against its freshness SLA; edges leaving it are drawn as a warning. */
  late: boolean;
  /** PROPOSAL: what the detail panel lists when the node is selected. */
  facts: { label: string; text: string }[];
}

/**
 * GET /v1/lineage — the target, everything it is built from, and what
 * uses it one step down. Only objects the caller may see are returned (BR).
 */
export interface LineageGraph {
  /** The focus node's key, as the nodes and edges name it ("dataset:<id>"). */
  focus_id: string;
  /** The focus object's own id, as GET /v1/lineage and the picker take it. */
  target_id: string;
  /** "NPL_RATIO" — the heading: "<title> đi từ đâu". */
  title: string;
  nodes: LineageNode[];
  /** from → to, data flowing towards the consumer. */
  edges: { from: string; to: string }[];
}

/** GET /v1/lineage as the api sends it (pipeline/schemas.py LineageGraph). */
interface LineageWire {
  root: LineageNodeWire;
  nodes: LineageNodeWire[];
  edges: { source: string; target: string; via: string | null; via_ref: string | null }[];
  grouped: boolean;
  groups: { kind: string; count: number }[];
}
interface LineageNodeWire {
  key: string;
  kind: string;
  id: string | null;
  name: string | null;
  hidden: boolean;
}

const LINEAGE_KIND: Record<string, LineageKind> = {
  source: 'source',
  dataset: 'raw_table',
  column: 'raw_table',
  data_product: 'mart',
  metric: 'metric',
  tile: 'report',
  report: 'report',
  skill: 'agent',
  agent: 'agent',
};
const KIND_TEXT: Record<string, string> = {
  source: 'nguồn',
  dataset: 'bảng',
  column: 'cột',
  data_product: 'sản phẩm dữ liệu',
  metric: 'chỉ số',
  tile: 'ô phiên',
  report: 'báo cáo',
  skill: 'kỹ năng',
  agent: 'agent',
};
const VIA_TEXT: Record<string, string> = {
  catalog: 'đọc từ nguồn',
  pipeline: 'pipeline',
  semantic: 'lớp ngữ nghĩa',
  query: 'truy vấn',
};

function readLineage(raw: LineageWire): LineageGraph {
  const into = new Map<string, string[]>();
  for (const e of raw.edges) {
    if (e.via) into.set(e.target, [...(into.get(e.target) ?? []), VIA_TEXT[e.via] ?? e.via]);
  }
  return {
    focus_id: raw.root.key,
    target_id: raw.root.id ?? '',
    title: raw.root.name ?? 'Đối tượng',
    nodes: raw.nodes.map((n) => ({
      id: n.key,
      label: n.name ?? KIND_TEXT[n.kind] ?? n.kind,
      kind: LINEAGE_KIND[n.kind] ?? 'raw_table',
      detail_text: KIND_TEXT[n.kind] ?? n.kind,
      // No freshness is tracked per node yet: nothing is drawn as late rather than guessed.
      late: false,
      facts: [
        { label: 'Loại', text: KIND_TEXT[n.kind] ?? n.kind },
        ...(into.get(n.key)?.length
          ? [{ label: 'Tạo ra qua', text: [...new Set(into.get(n.key))].join(', ') }]
          : []),
      ],
    })),
    edges: raw.edges.map((e) => ({ from: e.source, to: e.target })),
  };
}

export type LineageTarget = components['schemas']['LineageTarget'];

/**
 * One page of the objects a lineage graph can start from (datasets of the Data Space), by label;
 * `q` searches their names on the api, `page_token` continues a page.
 */
export const listLineageTargets = (query: { q?: string; page_token?: string } = {}) =>
  ok<Page<LineageTarget>>(
    api.GET('/v1/lineage/targets', {
      params: { query: { q: query.q || undefined, page_token: query.page_token || undefined } },
    }),
  );

/**
 * The graph of `id` (a dataset id), both ways: what it is built from and what uses it. There is
 * no default: the first dataset of the Data Space is a table unrelated to wherever the reader
 * came from, so the screen asks for one instead.
 */
export const getLineage = async (id: string): Promise<LineageGraph> => {
  const raw = await okAs<LineageWire>(
    api.GET('/v1/lineage', {
      params: {
        query: {
          object_kind: 'dataset',
          object_id: id,
          direction: 'both',
        },
      },
    }),
  );
  return readLineage(raw);
};
