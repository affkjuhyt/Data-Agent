import { formatDate, formatNumber, formatTime } from '../formatVN';
import { listDataSpaces } from './api';
import { pathId, V1Error, v1Get, v1Send, v1Upload, type Page, api, ok, okAs } from './client';
import type { components } from './schema';
import { allPages } from './dataPrep';
import { awaitQueryRun, getQueryRows } from './explore';
import { cronText } from './reports';
import { readDataset, readSource, type DatasetWire, type Source, type SourceWire } from './types';

/*
 * Dữ liệu · Nguồn (P04) and Tài liệu (P05): sources, the connect flow, ingestion jobs, file
 * uploads, collections and their documents. Paths follow "Đặc tả API" (/v1/<plural>, `:verb`
 * actions, cursor pages). The spec has catalog.source and catalog.dataset; everything the
 * P04/P05 screens need beyond them is marked PROPOSAL, as in types.ts, and served by
 * mocks/sources.ts until the backend has it. The api serves the source list and writes, the
 * connection test and the datasets; without the PROPOSAL fields the rows derive what they can.
 */

type Uuid = string;
type Timestamp = string;

const ALL = { page_size: 500 };

/* ─── Nguồn: catalog.source as the P04 list draws it ──────────────────── */

export interface DataSpaceRef {
  id: Uuid;
  name: string;
}

/** PROPOSAL: the fields "P04 · Nguồn · Danh sách" shows beyond catalog.source. */
type SourceRowExtras = Omit<SourceRow, keyof Source>;

/** GET /v1/sources, with the fields "P04 · Nguồn · Danh sách" shows. */
export interface SourceRow extends Source {
  /** PROPOSAL: connector code (oracle, sqlserver, rest, kafka, folder…) and its display name. */
  connector: string;
  connector_label: string;
  /** PROPOSAL: where it lives, shown in mono under the name ("core-db.noibo"). */
  endpoint: string;
  /** PROPOSAL: how an ingest source refreshes ("CDC", "hằng ngày", "2 giờ", "liên tục", "tệp mới"). */
  refresh_text: string | null;
  /** PROPOSAL: the short status sentence ("Đang đồng bộ", "Cần sửa · đăng nhập lỗi"). */
  status_label: string;
  /** PROPOSAL: the source changed its structure and a person must look before loading goes on. */
  schema_drift: boolean;
  /** PROPOSAL: the open structure change awaiting review ("Lệch cấu trúc · Duyệt thay đổi"). */
  drift_id: string | null;
  /** PROPOSAL: replication lag of a syncing source, and records held back for review. */
  lag_seconds: number | null;
  held_records: number | null;
  /** Its load jobs that stop with it; undefined when the jobs could not be read. */
  running_jobs?: number;
  /** PROPOSAL: the Data Spaces that use its tables. */
  data_spaces: DataSpaceRef[];
  /** UC-04-01: the last connection test check by check (catalog.source.last_test). */
  last_test: SourceLastTest | null;
}

/** What worker-agent's source_tests.py wrote: each check, and the fix of a failed read-only one. */
export interface SourceLastTest {
  checks: { key: string; title: string; ok: boolean; detail: string; blocking?: boolean }[];
  fix: { reason: string; sql: string } | null;
  latency_ms: number | null;
  /** The schemas the account reads tables in; absent for a kind without them, or an older test. */
  schemas?: { name: string; tables: number }[];
}

/** A table of a source (catalog.dataset of that source). */
export interface SourceTable {
  id: Uuid;
  name: string;
  /** PROPOSAL: business description, row and column counts, last refresh. */
  description: string | null;
  /** BR-100: the description an agent wrote and no person has approved yet. */
  description_suggested?: boolean;
  row_count: number | null;
  column_count: number | null;
  refreshed_at: Timestamp | null;
  /** False when the table is scanned but not enabled: the agent does not read it (BR-102). */
  enabled: boolean;
}

/** A source's row plus its tables. */
export interface SourceDetail extends SourceRow {
  tables: SourceTable[];
}

export const CONNECTOR_LABEL: Record<string, string> = {
  postgresql: 'PostgreSQL',
  oracle: 'Oracle',
  sqlserver: 'SQL Server',
  mysql: 'MySQL',
  snowflake: 'Snowflake',
  bigquery: 'BigQuery',
  databricks: 'Databricks',
  clickhouse: 'ClickHouse',
  kafka_cdc: 'Kafka (CDC)',
  object_store: 'Kho đối tượng',
  file: 'Tệp',
  sftp: 'SFTP',
  sharepoint: 'SharePoint',
  rest_api: 'REST API',
  other: 'Khác',
};

const STATUS_LABEL: Record<Source['status'], string> = {
  draft: 'Nháp',
  testing: 'Đang kiểm tra',
  active: 'Đang hoạt động',
  needs_fix: 'Cần sửa',
  paused: 'Tạm dừng',
  archived: 'Đã lưu trữ',
};

/** The api's reason codes for a source sent back to draft; a test's reason is already a sentence. */
const REASON_LABEL: Record<string, string> = {
  credentials_changed: 'đổi tài khoản, cần kiểm tra lại',
  connection_changed: 'kết nối đã đổi, cần kiểm tra lại',
  tls_changed: 'đổi mã hoá TLS, cần kiểm tra lại',
  schemas_changed: 'đổi schema, cần kiểm tra lại',
  restored: 'vừa khôi phục, cần kiểm tra lại',
};

/** "core-db.noibo:1521/CORE"; empty for a source without a host (files, SharePoint). */
export const endpointOf = (raw: Pick<SourceWire, 'host' | 'port' | 'database_name'>) =>
  raw.host
    ? `${raw.host}${raw.port ? `:${raw.port}` : ''}${raw.database_name ? `/${raw.database_name}` : ''}`
    : (raw.database_name ?? '');

/**
 * What the api says about a source outside SourceView: its open structure change (GET
 * /v1/schema-drifts) and its ingestion jobs (GET /v1/jobs). Either list failing leaves it out.
 */
interface SourceLive {
  drift_id: string | null;
  refresh_text: string | null;
  last_refreshed_at: Timestamp | null;
  lag_seconds: number | null;
  held_records: number | null;
  running_jobs: number;
}

type JobOfSource = Pick<
  components['schemas']['IngestionJobSummary'],
  'source_id' | 'mode' | 'status' | 'lag_seconds' | 'dlq_pending' | 'last_run' | 'target_dataset_id'
>;

/** When a job last loaded successfully: its last run, if that one succeeded. */
const loadedAt = (job: JobOfSource) =>
  job.last_run?.status === 'succeeded'
    ? (job.last_run.finished_at ?? job.last_run.started_at)
    : null;

const REFRESH_TEXT: Record<string, string> = {
  cdc: 'CDC',
  incremental: 'tăng dần',
  full: 'theo lịch',
};

/** One source's jobs read as its refresh: how, the last successful load, its lag and held rows. */
function liveOf(
  sourceId: string,
  drifts: { id: string; source_id: string }[],
  jobs: JobOfSource[],
): SourceLive {
  const own = jobs.filter((job) => job.source_id === sourceId);
  const loaded = own
    .map(loadedAt)
    .filter((at): at is string => !!at)
    .sort()
    .at(-1);
  const lags = own.map((job) => job.lag_seconds).filter((lag): lag is number => lag != null);
  const held = own.reduce((total, job) => total + (job.dlq_pending ?? 0), 0);
  const modes = [...new Set(own.map((job) => REFRESH_TEXT[job.mode]).filter(Boolean))];
  return {
    drift_id: drifts.find((drift) => drift.source_id === sourceId)?.id ?? null,
    refresh_text: modes.length > 0 ? modes.join(', ') : null,
    last_refreshed_at: loaded ?? null,
    lag_seconds: lags.length > 0 ? Math.max(...lags) : null,
    held_records: held > 0 ? held : null,
    running_jobs: own.filter((job) => job.status !== 'paused' && job.status !== 'draft').length,
  };
}

/** The open drifts and the jobs, of one source or of all; a list that fails reads as empty. */
async function liveLists(sourceId?: string) {
  const query = sourceId ? { source_id: sourceId } : {};
  const [drifts, jobs] = await Promise.all([
    allPages((page) =>
      ok<Page<components['schemas']['SchemaDriftItem']>>(
        api.GET('/v1/schema-drifts', {
          params: { query: { ...page, ...query, resolution: 'open' } },
        }),
      ),
    ).catch(() => null),
    allPages((page) =>
      ok<Page<JobOfSource>>(api.GET('/v1/jobs', { params: { query: { ...page, ...query } } })),
    ).catch(() => null),
  ]);
  return {
    // Unresolved only, whatever the filter did: a resolved drift has nothing left to review.
    drifts: (drifts?.items ?? []).filter((drift) => !drift.resolution),
    jobs: jobs?.items ?? [],
  };
}

function readSourceRow(
  raw: SourceWire & Partial<SourceRowExtras>,
  spaces: DataSpaceRef[],
  live?: SourceLive,
): SourceRow {
  const source = readSource(raw);
  const space = spaces.find((d) => d.id === raw.data_space_id);
  const driftId = raw.drift_id ?? live?.drift_id ?? null;
  return {
    ...source,
    last_refreshed_at: source.last_refreshed_at ?? live?.last_refreshed_at ?? null,
    connector: raw.connector ?? raw.kind,
    connector_label: raw.connector_label ?? CONNECTOR_LABEL[raw.kind] ?? raw.kind,
    endpoint: raw.endpoint ?? endpointOf(raw),
    refresh_text: raw.refresh_text ?? live?.refresh_text ?? null,
    status_label:
      raw.status_label ??
      // Why a source is fine says nothing: the reason is kept for what needs a look.
      [
        STATUS_LABEL[source.status],
        source.status === 'active' || source.status === 'archived' || !source.status_reason
          ? null
          : (REASON_LABEL[source.status_reason] ?? source.status_reason),
      ]
        .filter(Boolean)
        .join(', '),
    schema_drift: raw.schema_drift ?? driftId !== null,
    drift_id: driftId,
    lag_seconds: raw.lag_seconds ?? live?.lag_seconds ?? null,
    held_records: raw.held_records ?? live?.held_records ?? null,
    running_jobs: live?.running_jobs,
    data_spaces: raw.data_spaces ?? (space ? [space] : []),
    last_test: (raw as { last_test?: SourceLastTest | null }).last_test ?? null,
  };
}

/** The Data Space names come from the spaces the viewer belongs to; a failure leaves them out. */
const spaceRefs = async (): Promise<DataSpaceRef[]> =>
  (await listDataSpaces().catch(() => null))?.items.map((d) => ({ id: d.id, name: d.name })) ?? [];

export const listSourceRows = async (): Promise<Page<SourceRow>> => {
  const [page, spaces, live] = await Promise.all([
    allPages((page) =>
      ok<Page<SourceWire & Partial<SourceRowExtras>>>(
        api.GET('/v1/sources', { params: { query: page } }),
      ),
    ),
    spaceRefs(),
    liveLists(),
  ]);
  return {
    ...page,
    items: page.items.map((raw) =>
      readSourceRow(raw, spaces, liveOf(raw.id, live.drifts, live.jobs)),
    ),
  };
};

/**
 * A table as GET /v1/datasets?source_id= gives it. DatasetView has no column count (PROPOSAL,
 * null); the last refresh is the last successful load of the job that writes the table.
 */
const readTable = (raw: DatasetWire & Partial<SourceTable>, jobs: JobOfSource[]): SourceTable => {
  const dataset = readDataset(raw);
  const loaded = jobs
    .filter((job) => job.target_dataset_id === dataset.id)
    .map(loadedAt)
    .filter((at): at is string => !!at)
    .sort()
    .at(-1);
  return {
    id: dataset.id,
    name: raw.name ?? `${dataset.schema_name}.${dataset.table_name}`,
    description: dataset.description,
    description_suggested:
      raw.description_suggested ??
      (raw as { description_status?: string | null }).description_status === 'suggested',
    row_count: raw.row_count ?? dataset.row_estimate,
    column_count: raw.column_count ?? null,
    refreshed_at: raw.refreshed_at ?? loaded ?? null,
    // A list row that omits the flag is treated as enabled; only an explicit false keeps the
    // agent off the table.
    enabled: raw.enabled !== false,
  };
};

/** GET /v1/sources/{id} (A2 since 12/10/2026), with its tables: the datasets read from it. */
export const getSource = async (id: string): Promise<SourceDetail> => {
  const [raw, tables, spaces, live] = await Promise.all([
    ok<SourceWire & Partial<SourceRowExtras>>(
      api.GET('/v1/sources/{id}', { params: { path: { id } } }),
    ),
    allPages((page) =>
      ok<Page<DatasetWire>>(
        api.GET('/v1/datasets', { params: { query: { ...page, source_id: pathId(id) } } }),
      ),
    ),
    spaceRefs(),
    liveLists(pathId(id)),
  ]);
  return {
    ...readSourceRow(raw, spaces, liveOf(raw.id, live.drifts, live.jobs)),
    tables: tables.items.map((table) => readTable(table, live.jobs)),
  };
};

/* ─── Hồ sơ bảng: the profile of one table ────────────────────────────── */

export interface ColumnProfile {
  name: string;
  data_type: string;
  /** Share of empty values, 0..1; null when the column is not profiled (personal data). */
  null_ratio: number | null;
  /** Distinct values; `unique` = every row differs; null = not computed. */
  distinct: number | 'unique' | null;
  /** Histogram heights 0..1, left to right; null when the column has none. */
  histogram: number[] | null;
  /** "duy nhất", "che" — what stands in for a histogram. */
  histogram_note: string | null;
  note: string | null;
  /** The note is a warning (e.g. 62% empty). */
  warn: boolean;
}

/**
 * The A3 dataset detail already contains the current columns and their latest profiles. Keep
 * the UI's table-profile shape as a client-side projection instead of calling the old proposal
 * endpoint `/datasets/{id}/profile`, which is intentionally not part of V3.
 */
export interface TableProfile {
  id: Uuid;
  name: string;
  /** schema.table, as a profile scan names the table. */
  table_ref: string;
  source: { id: Uuid; name: string };
  /** The catalogue's row estimate; null when no scan counted the rows. */
  row_count: number | null;
  column_count: number;
  /** When the newest column profile was made. */
  refreshed_at: Timestamp | null;
  /** The source's profiling schedule in words ("Hằng ngày, 03:00"); null without one. */
  profiled_text: string | null;
  columns: ColumnProfile[];
  /** The Data Prep agent's remarks, each one sentence; null when it has none. */
  review: { agent_name: string; remarks: string[]; footnote: string } | null;
}

type DatasetDetailWire = components['schemas']['DatasetDetail'] & {
  profile_review?: TableProfile['review'];
};

const histogramFrom = (topValues: unknown): number[] | null => {
  if (!Array.isArray(topValues) || topValues.length === 0) return null;
  const counts = topValues.map((item) =>
    item && typeof item === 'object' && 'count' in item && typeof item.count === 'number'
      ? item.count
      : 0,
  );
  const max = Math.max(...counts);
  return max > 0 ? counts.map((count) => count / max) : null;
};

export const getTableProfile = async (id: string): Promise<TableProfile> => {
  const dataset = await ok<DatasetDetailWire>(
    api.GET('/v1/datasets/{id}', { params: { path: { id } } }),
  );
  const source = dataset.source_id
    ? await ok<SourceWire>(
        api.GET('/v1/sources/{id}', { params: { path: { id: dataset.source_id } } }),
      )
    : null;
  const columns = dataset.columns ?? [];
  const refreshedAt =
    columns
      .map((column) => column.profile?.created_at ?? null)
      .filter((value): value is string => value !== null)
      .sort()
      .at(-1) ?? null;

  return {
    id: dataset.id,
    name: dataset.display_name ?? dataset.table_name,
    table_ref: `${dataset.schema_name}.${dataset.table_name}`,
    source: { id: dataset.source_id ?? '', name: source?.name ?? 'Nguồn dữ liệu' },
    row_count: dataset.row_estimate ?? null,
    column_count: dataset.column_count ?? columns.length,
    refreshed_at: refreshedAt,
    // profile_cron is the schedule, not when the profile was made; it read as raw cron.
    profiled_text: source?.profile_cron ? cronText(source.profile_cron) : null,
    columns: columns.map((column) => {
      const profile = column.profile;
      return {
        name: column.name,
        data_type: column.data_type,
        null_ratio: profile?.null_ratio == null ? null : Number(profile.null_ratio),
        distinct: profile?.distinct_est ?? null,
        histogram: histogramFrom(profile?.top_values),
        histogram_note: column.pii_label ? 'che' : null,
        note: column.description,
        warn: profile?.null_ratio != null && Number(profile.null_ratio) >= 0.5,
      };
    }),
    review: dataset.profile_review ?? null,
  };
};

/** A column the scan labelled as personal data (catalog.column_meta.pii_label). */
export interface PersonalColumn {
  id: string;
  name: string;
  label: string;
  confirmed: boolean;
}

const PII_LABELS: Record<string, string> = {
  national_id: 'Số CCCD',
  phone: 'Số điện thoại',
  email: 'Email',
  account_no: 'Số tài khoản',
  name: 'Họ tên',
  address: 'Địa chỉ',
  other: 'Dữ liệu cá nhân',
};

/**
 * The tables the structure scan found, for "Chọn dữ liệu": A2's datasets of the source, each read
 * once for its personal-data columns (the list carries none), which must be confirmed as masked
 * before :activate enables the table (UC-04-04 step 3).
 */
export const listScannedTables = async (sourceId: string): Promise<ConnectionTest['tables']> => {
  const page = await ok<Page<DatasetWire>>(
    api.GET('/v1/datasets', { params: { query: { ...ALL, source_id: pathId(sourceId) } } }),
  );
  return Promise.all(
    page.items.map(async (dataset) => {
      const detail = await ok<DatasetDetailWire>(
        api.GET('/v1/datasets/{id}', { params: { path: { id: dataset.id } } }),
      );
      const personal = (detail.columns ?? [])
        .filter((column) => column.pii_label)
        .map((column) => ({
          id: column.id,
          name: column.name,
          label: PII_LABELS[column.pii_label ?? ''] ?? PII_LABELS.other,
          confirmed: column.pii_confirmed,
        }));
      return {
        name: `${dataset.schema_name}.${dataset.table_name}`,
        description: dataset.description,
        personal_data: personal.length
          ? `${[...new Set(personal.map((c) => c.label))].join(', ')} · che`
          : null,
        estimated_rows: dataset.row_estimate ?? 0,
        dataset_id: dataset.id,
        personal_columns: personal,
      };
    }),
  );
};

/** PATCH /v1/datasets/{id}: the admin confirms these personal-data columns are masked. */
export const confirmMasking = (datasetId: string, columnIds: string[]) =>
  ok(
    api.PATCH('/v1/datasets/{id}', {
      params: { path: { id: datasetId } },
      body: {
        columns: columnIds.map((id) => ({ id, pii_confirmed: true })),
      },
    }),
  );

/** A profile again now is a scan of the source: POST /v1/sources/{id}/scans {kind: profile}. */
export const reprofileTable = async (profile: Pick<TableProfile, 'source' | 'table_ref'>) =>
  ok<components['schemas']['services__api__modules__catalog__schemas__Accepted']>(
    api.POST('/v1/sources/{id}/scans', {
      params: { path: { id: profile.source.id } },
      body: { kind: 'profile', tables: [profile.table_ref] },
    }),
  );

/* ─── Kết nối nguồn: connectors and the five-step flow ────────────────── */

export type ConnectorCategory = 'database' | 'warehouse' | 'app' | 'file' | 'document';

export type ConnectorField = components['schemas']['ConnectorField'];

/** GET /v1/connectors — the catalogue on "Kết nối dữ liệu". */
export interface Connector {
  code: string;
  name: string;
  category: ConnectorCategory;
  /** A subtitle that replaces the category name ("Bằng SDK hoặc MCP"). */
  subtitle: string | null;
  connected_count: number;
  badge: 'new' | 'upload' | 'engineering' | null;
  /** The connection form's fields, as the driver registry declares them; null without a form. */
  form: ConnectorField[] | null;
  /** Whether a source of this kind chooses the schemas it reads. */
  schemas: boolean;
  /** What the DBA prepares, with {host} {port} {user} placeholders, and sample grants. */
  prep_notes: string[];
  sample_sql: string | null;
}

export const listConnectors = () => ok<Page<Connector>>(api.GET('/v1/connectors'));

/** A secret reference the connection can use (governance secrets; never the secret itself). */
export interface SecretRef {
  ref: string;
  label: string;
}

/**
 * GET /v1/secret-refs — references only, the value stays in OpenBao. The api lists the references
 * the Data Space's sources already use, whatever their kind (it has no `kind` filter, and a
 * SecretRefView does not say one), so the API and the database forms offer the same list.
 */
export const listSecretRefs = () => ok<Page<SecretRef>>(api.GET('/v1/secret-refs'));

export type SslMode = NonNullable<components['schemas']['SourceCreate']['sslmode']>;

export interface NewSource {
  name: string;
  connector: string;
  mode: 'federated' | 'ingest';
  /** An existing connection, in place of `config`. */
  connection_id?: string;
  /** Unset: the engine's default schema. */
  scan_schemas?: string[];
  config?: {
    host: string;
    port: number;
    database: string;
    username: string;
    password: string;
    /** Unset: the api keeps the driver's fail-closed default (verify-full). */
    sslmode?: SslMode;
  };
}

export const SSL_MODES = [
  'disable',
  'require',
  'verify-ca',
  'verify-full',
] as const satisfies SslMode[];

type SourceKind = components['schemas']['SourceCreate']['kind'];

/** The connector codes of the catalogue that are not catalog.source kinds already. */
const KIND: Record<string, SourceKind> = {
  rest: 'rest_api',
  kafka: 'kafka_cdc',
  folder: 'file',
  csv: 'file',
  email: 'other',
  recording: 'other',
  custom: 'other',
};

const kindOf = (connector: string): SourceKind => KIND[connector] ?? (connector as SourceKind);

/*
 * The form as SourceCreate: the database is database_name. The account is sent once; the API
 * writes it to OpenBao and stores only the path. An empty password is a source that has none.
 */
const sourceBody = (body: Partial<NewSource>) => ({
  name: body.name,
  ...(body.config
    ? {
        host: body.config.host || null,
        port: body.config.port || null,
        database_name: body.config.database || null,
        sslmode: body.config.sslmode,
        credentials: body.config.username
          ? { username: body.config.username, password: body.config.password ?? '' }
          : null,
      }
    : {}),
});

/** The api answers a taken name with a bare 409 `conflict`: the database's unique index. */
const nameTaken = async <T>(name: string | undefined, send: () => Promise<T>): Promise<T> => {
  try {
    return await send();
  } catch (error) {
    if (!(error instanceof V1Error && error.code === 'conflict')) throw error;
    throw new V1Error(
      409,
      'conflict',
      `Đã có nguồn tên "${name ?? ''}" trong Data Space này (có thể ở mục Đã lưu trữ). Hãy đặt tên khác.`,
    );
  }
};

/** An account or TLS that several sources share is not changed from one of them. */
const connectionShared = async <T>(send: () => Promise<T>): Promise<T> => {
  try {
    return await send();
  } catch (error) {
    if (!(error instanceof V1Error && error.status === 409 && error.field === 'connection_id'))
      throw error;
    throw new V1Error(
      409,
      error.code,
      'Kết nối của nguồn này đang dùng chung với nguồn khác, nên không đổi tài khoản hay TLS từ đây.',
    );
  }
};

/** POST /v1/sources creates the source as draft; nothing is read before :test passes. */
export const createSource = async (body: NewSource) =>
  readSourceRow(
    await nameTaken(body.name, () =>
      ok<SourceWire>(
        api.POST('/v1/sources', {
          body: {
            ...sourceBody(body),
            name: body.name,
            mode: body.mode,
            // The connection already says its kind; the api refuses both.
            ...(body.connection_id
              ? { connection_id: body.connection_id, scan_schemas: body.scan_schemas }
              : { kind: kindOf(body.connector) }),
          },
        }),
      ),
    ),
    [],
  );

type SourceView = components['schemas']['services__api__modules__catalog__schemas__SourceView'];
type SourcePatch = components['schemas']['SourcePatch'];

/** What the edit form shows: the fields SourcePatch takes, as the source has them now. */
type SourceSettings = Pick<
  SourceView,
  | 'name'
  | 'authority_level'
  | 'freshness_sla'
  | 'query_timeout_s'
  | 'max_concurrency'
  | 'status'
  | 'conn_options'
  | 'connection_id'
>;

export const getSourceSettings = async (id: string): Promise<SourceSettings> =>
  ok<SourceView>(api.GET('/v1/sources/{id}', { params: { path: { id } } }));

/** PATCH /v1/sources/{id}: settings, pause or resume, and archive (the delete of a source). */
export const patchSource = async (id: string, body: SourcePatch) =>
  connectionShared(() =>
    ok<SourceView>(api.PATCH('/v1/sources/{id}', { params: { path: { id } }, body })),
  );

export const renameSource = (id: string, name: string) =>
  nameTaken(name, () => patchSource(id, { name }));

/** DELETE /v1/sources/{id}: an archived source leaves for good; its tables and history stay. */
export const deleteSource = (id: string) =>
  ok<void>(api.DELETE('/v1/sources/{id}', { params: { path: { id } } }));

export interface ConnectionCheck {
  key: 'network' | 'login' | 'tls' | 'catalog' | 'select' | 'read_only' | 'version';
  title: string;
  ok: boolean;
  detail: string;
  /** false: a failed check that is shown, not held against the source (TLS the owner turned off). */
  blocking?: boolean;
}

export const checkFailed = (c: ConnectionCheck) => !c.ok && c.blocking !== false;

/** POST /v1/sources/{id}:test. PROPOSAL: the shape of the result. */
export interface ConnectionTest {
  checked_at: Timestamp;
  checks: ConnectionCheck[];
  /** Why it cannot go on and the statement that fixes it, when a check failed. */
  fix: { reason: string; sql: string } | null;
  /** Tables found, for "Chọn dữ liệu". */
  tables: {
    name: string;
    description: string | null;
    personal_data: string | null;
    estimated_rows: number;
    /** After the structure scan: the dataset the table became, and its personal-data columns. */
    dataset_id?: string;
    personal_columns?: PersonalColumn[];
  }[];
}

export const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * The api answers :test with 202 and writes the result back on the source (status,
 * status_reason, last_checked_at). The checks one by one, the fix and the tables found are
 * PROPOSAL: without them the result is the source's status as one check, titled as what the
 * api reports (the connection as a whole, not network, login and grants one by one), and its
 * tables appear after the first scan. Without a fix the "Vì sao" block stays hidden.
 */
const CHECK_KEYS: ConnectionCheck['key'][] = [
  'network',
  'login',
  'tls',
  'catalog',
  'select',
  'read_only',
  'version',
];

type Tested = Pick<SourceRow, 'last_checked_at' | 'status_reason'> & {
  last_test: SourceLastTest | null;
};

function readTest(row: Tested, ok: boolean): ConnectionTest {
  const tested = row.last_test?.checks ?? [];
  return {
    checked_at: row.last_checked_at ?? new Date().toISOString(),
    // The worker's checks one by one (UC-04-01); a source tested before them shows its status.
    checks:
      tested.length > 0
        ? tested.map((c) => ({
            key: CHECK_KEYS.includes(c.key as ConnectionCheck['key'])
              ? (c.key as ConnectionCheck['key'])
              : 'catalog',
            title: c.title,
            ok: c.ok,
            detail: c.detail,
            blocking: c.blocking,
          }))
        : [
            {
              key: 'login',
              title: 'Kết nối tới nguồn',
              ok,
              detail: row.status_reason ?? (ok ? 'Kết nối được.' : 'Không kết nối được.'),
            },
          ],
    fix: row.last_test?.fix ?? null,
    tables: [],
  };
}

export const testFromSource = (row: SourceRow) => readTest(row, row.status !== 'needs_fix');

export const testFromConnection = (row: Tested & { status: string }) =>
  readTest(row, row.status === 'ok');

export const testSource = async (id: string): Promise<ConnectionTest> => {
  const readRow = async () => (await listSourceRows()).items.find((r) => r.id === id);
  const before = await readRow();
  const accepted = await ok<
    ConnectionTest | components['schemas']['services__api__modules__catalog__schemas__Accepted']
  >(api.POST('/v1/sources/{id}:test', { params: { path: { id } } }));
  if ('checks' in accepted) return accepted;
  // Poll the list until the worker has written the result, for up to about half a minute.
  for (let attempt = 0; attempt < 15; attempt++) {
    await sleep(accepted.poll_after_ms ?? 2000);
    const row = await readRow();
    // A source in use keeps its status while it is tested: only a newer check is this one's.
    const done =
      accepted.status === 'active'
        ? row?.last_checked_at !== before?.last_checked_at
        : row?.status !== 'testing';
    if (row && done) return testFromSource(row);
  }
  throw new V1Error(504, 'timeout', 'Kiểm tra kết nối chưa có kết quả, hãy thử lại sau.');
};

type ScanRun = {
  id: string;
  source_id: string;
  kind: string;
  trigger: string;
  workflow_id: string | null;
  status: string;
  tables_total: number | null;
  tables_scanned: number;
  tables_skipped: unknown;
  resume_from: string | null;
  started_at: string;
  finished_at: string | null;
  created_at: string;
};

const startSourceScan = (id: string) =>
  ok<components['schemas']['services__api__modules__catalog__schemas__Accepted']>(
    api.POST('/v1/sources/{id}/scans', { params: { path: { id } }, body: { kind: 'schema' } }),
  );

const getScanRun = (id: string) =>
  ok<ScanRun>(api.GET('/v1/scan-runs/{id}', { params: { path: { id } } }));

/** Scans the source's structure and waits for it; the tables it could not read are named. */
export async function scanSource(id: string): Promise<string[]> {
  const attempts = 30;
  let run: ScanRun | null = null;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    if (run === null) {
      try {
        run = await getScanRun((await startSourceScan(id)).id);
      } catch (error) {
        // The first scan starts by itself once a source passes its test; one runs at a time.
        if (!(error instanceof V1Error && error.code === 'conflict')) throw error;
      }
    } else run = await getScanRun(run.id);
    if (run?.status === 'succeeded' || run?.status === 'partial')
      return ((run.tables_skipped ?? []) as { table: string }[]).map((skipped) => skipped.table);
    if (run && run.status !== 'running') break;
    await sleep(2000);
  }
  throw new V1Error(504, 'timeout', 'Quét cấu trúc nguồn chưa hoàn tất, hãy thử lại.');
}

export interface ActivateSource {
  tables: { name: string; data_space_id: string; owner_id: string }[];
  schema_scan: string;
  profiling: string;
}

/** POST /v1/sources/{id}:activate — rejected (409) while the read-only check fails. */
export const activateSource = async (id: string, body: ActivateSource) =>
  okAs<SourceRow>(api.POST('/v1/sources/{id}:activate', { params: { path: { id } }, body }));

/* ─── Job nạp ─────────────────────────────────────────────────────────── */

/** "stopped": the job's source is not in use, so nothing runs it. */
export type JobStatus = 'running' | 'on_time' | 'late' | 'error' | 'paused' | 'draft' | 'stopped';

/** GET /v1/jobs ("P04 · Job nạp · Giám sát"). */
export interface IngestionJob {
  id: Uuid;
  table_name: string;
  source_name: string;
  method: 'cdc' | 'schedule' | 'incremental' | 'continuous' | 'new_files';
  /**
   * Last 24 hours, oldest first: ok = a successful run, error = a failed one, none = no run.
   * null when the runs could not be read (GET /v1/job-runs): an hour is then not known.
   */
  hours: ('ok' | 'error' | 'none')[] | null;
  lag_seconds: number | null;
  /** Lag beyond the freshness SLA. */
  late: boolean;
  rows_today: number;
  status: JobStatus;
  /** ingest.ingestion_job.status as stored (active, paused, schema_drift, …). */
  job_status?: string;
  /** "cấu trúc đổi", "đăng nhập" — the short reason after the status. */
  status_reason: string | null;
  /** The failed last run's error as the worker wrote it. */
  error?: string | null;
}

interface IngestionJobWire {
  id: Uuid;
  name: string;
  source_id?: Uuid | null;
  source_name?: string;
  source_state?: components['schemas']['IngestionJobSummary']['source_state'];
  retry_at?: string | null;
  mode: string;
  source_object: string;
  status: string;
  paused_reason: string | null;
  dlq_retention_days?: number;
  dlq_pending?: number;
  /** Of those, the records whose replay is on its way. */
  dlq_queued?: number;
  lag_seconds?: number | null;
  /** ISO 8601 duration ("PT4H"), as pydantic writes a timedelta */
  freshness_sla?: string | number | null;
  last_run?: {
    status?: string | null;
    rows_written?: number | null;
    started_at?: string | null;
    error?: string | null;
    failure_kind?: string | null;
  } | null;
}

const jobMethod = (mode: string): IngestionJob['method'] =>
  mode === 'cdc' ? 'cdc' : mode === 'incremental' ? 'incremental' : 'schedule';

/** ingest.ingestion_job.status is draft | active | paused | failing | schema_drift; job_run.status
 *  is running | succeeded | failed | schema_drift | cancelled. Reading only "failed" showed a
 *  failing or drifted job as "Đúng hạn" with a green cell. */
const FAILED_RUN = new Set(['failed', 'schema_drift']);

const SOURCE_STOPS: Record<string, string> = {
  deleted: 'nguồn đã xoá',
  archived: 'nguồn đã lưu trữ',
  paused: 'nguồn đang tạm dừng',
  untested: 'nguồn chờ kiểm tra kết nối',
};

/** job_run.failure_kind (worker-ingest failure_kind): who must act. */
const FAILURE: Record<string, string> = {
  config: 'cấu hình cần sửa',
  transient: 'nguồn không phản hồi',
  system: 'lỗi nền tảng',
};

function jobStatus(row: IngestionJobWire): JobStatus {
  if (row.source_state && SOURCE_STOPS[row.source_state]) return 'stopped';
  if (row.status === 'paused') return 'paused';
  if (row.status === 'draft') return 'draft';
  if (row.status === 'failing' || row.status === 'schema_drift') return 'error';
  if (row.last_run?.status === 'running') return 'running';
  if (row.last_run?.status === 'failed') return 'error';
  return 'on_time';
}

function statusReason(row: IngestionJobWire, status: JobStatus): string | null {
  if (status === 'stopped') return SOURCE_STOPS[row.source_state!];
  if (row.paused_reason) return row.paused_reason;
  if (row.status === 'schema_drift') return 'cấu trúc nguồn thay đổi';
  if (status !== 'error') return null;
  const cause = FAILURE[row.last_run?.failure_kind ?? ''];
  const retry = row.retry_at && `thử lại lúc ${formatTime(row.retry_at)}`;
  return [cause, retry].filter(Boolean).join(', ') || null;
}

/** Seconds of an ISO 8601 duration (P1DT2H30M, PT45S), or of a number of seconds. */
export function durationSeconds(value: string | number | null | undefined): number | null {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null;
  const m = value
    ? /^P(?:(\d+(?:\.\d+)?)D)?(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?$/.exec(
        value,
      )
    : null;
  if (!m || value === 'P' || value === 'PT') return null;
  const [d, h, min, sec] = m.slice(1).map((v) => Number(v ?? 0));
  return d * 86_400 + h * 3_600 + min * 60 + sec;
}

const isToday = (iso: string | null | undefined) =>
  !!iso && new Date(iso).toDateString() === new Date().toDateString();

type JobRunWire = Pick<
  components['schemas']['JobRunView'],
  'job_id' | 'status' | 'started_at' | 'rows_written'
>;

const HOUR = 3_600_000;

/**
 * The 24 cells of the strip from the job's runs (GET /v1/job-runs since 24 hours ago), oldest
 * first: an hour with a failed run is an error, one with a successful run ok, else none.
 */
function hoursOf(runs: JobRunWire[], now: number): NonNullable<IngestionJob['hours']> {
  const start = now - 24 * HOUR;
  const cells: NonNullable<IngestionJob['hours']> = Array(24).fill('none');
  for (const run of runs) {
    const index = Math.floor((new Date(run.started_at).getTime() - start) / HOUR);
    if (index < 0 || index > 23) continue;
    if (FAILED_RUN.has(run.status)) cells[index] = 'error';
    else if (run.status === 'succeeded' && cells[index] === 'none') cells[index] = 'ok';
  }
  return cells;
}

function readJob(
  row: IngestionJobWire,
  sourceNames: Map<string, string>,
  runs: JobRunWire[] | null,
  now: number,
): IngestionJob {
  const lag = row.lag_seconds ?? null;
  const status = jobStatus(row);
  const run = row.last_run;
  const sla = durationSeconds(row.freshness_sla);
  const own = runs?.filter((r) => r.job_id === row.id) ?? null;
  return {
    id: row.id,
    table_name: row.source_object,
    // The source the job reads; the job's own name only when the source cannot be read.
    source_name: row.source_name ?? ((row.source_id && sourceNames.get(row.source_id)) || row.name),
    method: jobMethod(row.mode),
    hours: own ? hoursOf(own, now) : null,
    lag_seconds: lag,
    // Late: behind its freshness SLA; the api has no "late" status.
    late: status === 'error' || (status !== 'stopped' && sla !== null && lag !== null && lag > sla),
    // Every run of today when the runs are known; else the last run, if it started today.
    rows_today: own
      ? own
          .filter((r) => isToday(r.started_at))
          .reduce((total, r) => total + (r.rows_written ?? 0), 0)
      : isToday(run?.started_at)
        ? (run?.rows_written ?? 0)
        : 0,
    status,
    job_status: row.status,
    status_reason: statusReason(row, status),
    error: status === 'error' ? run?.error : null,
  };
}

export const listJobs = async () => {
  const now = Date.now();
  const [page, sources, runs] = await Promise.all([
    allPages((page) =>
      ok<Page<IngestionJobWire>>(api.GET('/v1/jobs', { params: { query: page } })),
    ),
    allPages((page) =>
      ok<Page<SourceWire>>(api.GET('/v1/sources', { params: { query: page } })),
    ).catch(() => null),
    // The last 24 hours hold both the strip and every run of today.
    allPages((page) =>
      ok<Page<JobRunWire>>(
        api.GET('/v1/job-runs', {
          params: { query: { ...page, from: new Date(now - 24 * HOUR).toISOString() } },
        }),
      ),
    ).catch(() => null),
  ]);
  const names = new Map((sources?.items ?? []).map((s) => [s.id, s.name]));
  return { ...page, items: page.items.map((row) => readJob(row, names, runs?.items ?? null, now)) };
};

/** Soft: the loaded table and the run history stay. */
export const deleteJob = (id: string) =>
  ok<void>(api.DELETE('/v1/jobs/{id}', { params: { path: { id } } }));

const today = () => new Date().toISOString().slice(0, 10);

/*
 * The row's verbs as A2's: pause needs a reason (BR-106), resume continues, and "Chạy lại ngay"
 * is a backfill of today (A2 has no run-now; :backfill reloads a date range from the source).
 */
export const controlJob = async (
  id: string,
  verb: 'run' | 'pause' | 'resume',
  reason?: string,
): Promise<void> => {
  if (verb === 'run')
    await ok(
      api.POST('/v1/jobs/{id}:backfill', {
        params: { path: { id } },
        body: { from: today(), to: today() },
      }),
    );
  else if (verb === 'pause')
    await ok(
      api.POST('/v1/jobs/{id}:pause', { params: { path: { id } }, body: { reason: reason ?? '' } }),
    );
  else await ok(api.POST('/v1/jobs/{id}:resume', { params: { path: { id } } }));
};

/* ─── Tải tệp ─────────────────────────────────────────────────────────── */

export type UploadColumnType = 'string' | 'number' | 'percent' | 'date' | 'boolean';

export type UploadColumn = {
  header: string;
  name: string;
  type: UploadColumnType;
  unit: string | null;
  example: string;
  personal: boolean;
  /** "3 dòng sai" — rows the agent read with a guess. */
  issue: string | null;
};

/** DA-06: what the first read found of a sheet laid out for reading, and what it applies. */
export interface UploadLayout {
  /** rows above the table (a title, units) */
  title_rows: number;
  /** a header on several rows, its names joined ("Doanh thu - T1") */
  joined_header: boolean;
  /** 1-based rows that are sums of the rows above them, checked by addition */
  totals: number[];
  /** label columns written once per group, filled down */
  fill_down: string[];
  /** period columns by what heads them ("" when nothing does): {"Doanh thu": ["T1", "T2"]} */
  periods: Record<string, string[]>;
  /** columns that are the sum of the periods, left out when the periods become rows */
  sum_columns: string[];
  /** the sheet's row the table's first line is on (1-based) */
  first_row: number;
  /** DA-14: the tables of a sheet holding several, and the one read */
  tables: { index: number; first_row: number; last_row: number; title: string }[];
  table: number | null;
  /** DA-13: a JSON/XML file, its tables the records and their nested lists */
  markup: boolean;
  apply: UploadLayoutChoice;
}

export interface UploadLayoutChoice {
  drop_totals: boolean;
  fill_down: boolean;
  unpivot: boolean;
  table?: number;
}

function uploadLayout(raw: unknown): UploadLayout | null {
  if (!raw || typeof raw !== 'object') return null;
  const value = raw as Record<string, unknown>;
  const list = (v: unknown) => (Array.isArray(v) ? v : []);
  const chosen = (value.apply ?? {}) as Partial<UploadLayoutChoice>;
  return {
    title_rows: typeof value.title_rows === 'number' ? value.title_rows : 0,
    joined_header: value.joined_header === true,
    totals: list(value.totals).filter((n): n is number => typeof n === 'number'),
    fill_down: list(value.fill_down).map(String),
    periods:
      value.periods && typeof value.periods === 'object'
        ? Object.fromEntries(
            Object.entries(value.periods as Record<string, unknown>).map(([k, v]) => [
              k,
              list(v).map(String),
            ]),
          )
        : {},
    sum_columns: list(value.sum_columns).map(String),
    first_row: typeof value.first_row === 'number' ? value.first_row : 1,
    tables: list(value.tables).flatMap((t) => {
      const row = (t ?? {}) as Record<string, unknown>;
      return typeof row.index === 'number'
        ? [
            {
              index: row.index,
              first_row: Number(row.first_row) || 1,
              last_row: Number(row.last_row) || 1,
              title: String(row.title ?? ''),
            },
          ]
        : [];
    }),
    table: typeof value.table === 'number' ? value.table : null,
    markup: value.markup === true,
    apply: {
      drop_totals: chosen.drop_totals !== false,
      fill_down: chosen.fill_down !== false,
      unpivot: chosen.unpivot !== false,
    },
  };
}

export interface UploadAnalysis {
  id: Uuid;
  file_name: string;
  /** DA-06: the sheet's layout as read; null for a plain table (row 1 its header). */
  layout?: UploadLayout | null;
  /** What the upload has not read yet (no sheet, no counted rows, no header) is null. */
  sheet: string | null;
  row_count: number | null;
  header_row: number | null;
  columns: UploadColumn[];
  /** The sentence under the table about the rows with issues. */
  issue_note: string | null;
  target: {
    table: string;
    is_new: boolean;
    /** null when the Data Space is not one the viewer can list. */
    data_space_name: string | null;
    /** null when the upload states no replace mode. */
    on_reupload: string | null;
    expires: string | null;
  };
}

/** An upload as its review opens it; a file just uploaded has no status yet. */
export type ReviewedUpload = UploadAnalysis & { status?: string | null };

export type RecentUpload = Pick<
  FileUploadWire,
  'id' | 'file_name' | 'size_bytes' | 'status' | 'created_at' | 'expires_at'
>;

interface UploadPreview {
  file_name: string;
  columns: string[];
  rows: unknown[][];
  truncated: boolean;
}

interface FileUploadWire {
  id: Uuid;
  file_name: string;
  size_bytes: number;
  sheet: string | null;
  header_row: number | null;
  column_map: unknown;
  validation: unknown;
  encoding: string | null;
  decimal_sep: string | null;
  error_ratio: number | string | null;
  target_dataset_id: Uuid | null;
  data_space_id?: Uuid;
  replace_mode?: string | null;
  expires_at: Timestamp;
  status: string;
  created_at: Timestamp;
  updated_at: Timestamp;
}

const REPLACE_MODE: Record<string, string> = {
  replace: 'Thay toàn bộ',
  append: 'Nối thêm',
  merge: 'Gộp theo khoá',
};

function uploadColumns(value: unknown): UploadColumn[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item): UploadColumn[] => {
    if (!item || typeof item !== 'object') return [];
    const row = item as Record<string, unknown>;
    const type = ['string', 'number', 'percent', 'date', 'boolean'].includes(String(row.type))
      ? (String(row.type) as UploadColumnType)
      : 'string';
    const header = String(row.header ?? row.source ?? row.name ?? 'Cột');
    return [
      {
        header,
        name: String(row.name ?? row.target ?? header)
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, '_'),
        type,
        unit: typeof row.unit === 'string' ? row.unit : null,
        example: String(row.example ?? ''),
        personal: Boolean(row.personal ?? row.is_personal),
        issue: typeof row.issue === 'string' ? row.issue : null,
      },
    ];
  });
}

/**
 * The upload as the screen reads it. The target table is named from its dataset and the Data
 * Space from the viewer's spaces; one that cannot be read keeps the table "Bảng mới"/its id out
 * and the Data Space null, rather than printing a UUID or a blank fact.
 */
async function readUpload(row: FileUploadWire): Promise<UploadAnalysis> {
  const ratio = row.error_ratio === null ? 0 : Number(row.error_ratio);
  const validation =
    row.validation && typeof row.validation === 'object'
      ? (row.validation as Record<string, unknown>)
      : {};
  const [dataset, spaces] = await Promise.all([
    row.target_dataset_id
      ? ok<DatasetWire>(
          api.GET('/v1/datasets/{id}', { params: { path: { id: row.target_dataset_id } } }),
        ).catch(() => null)
      : null,
    row.data_space_id ? spaceRefs() : [],
  ]);
  return {
    id: row.id,
    file_name: row.file_name,
    sheet: row.sheet || null,
    row_count: typeof validation.row_count === 'number' ? validation.row_count : null,
    header_row: row.header_row ?? null,
    layout: uploadLayout(validation.layout),
    columns: uploadColumns(row.column_map),
    issue_note: ratio > 0 ? `Tỷ lệ dòng cần kiểm tra: ${ratio * 100}%` : null,
    target: {
      table: row.target_dataset_id
        ? dataset
          ? (dataset.display_name ?? `${dataset.schema_name}.${dataset.table_name}`)
          : 'Bảng đã có'
        : 'Bảng mới',
      is_new: row.target_dataset_id === null,
      data_space_name: spaces.find((space) => space.id === row.data_space_id)?.name ?? null,
      on_reupload: row.replace_mode ? (REPLACE_MODE[row.replace_mode] ?? row.replace_mode) : null,
      expires: formatDate(row.expires_at),
    },
  };
}

export const createUpload = async (file: File) => {
  const form = new FormData();
  form.append('file', file);
  const row = await v1Upload<FileUploadWire>('/uploads', form, { fileName: file.name });
  const analysis =
    'columns' in row && 'target' in row
      ? (row as unknown as UploadAnalysis)
      : await readUpload(row);
  return { ...analysis, status: row.status } as ReviewedUpload;
};

/** GET /v1/uploads: the files uploaded to the active Data Space. */
export const listUploads = async (): Promise<Page<RecentUpload>> => {
  const page = await ok<Page<FileUploadWire>>(api.GET('/v1/uploads', { params: { query: ALL } }));
  return {
    ...page,
    items: page.items.map(({ id, file_name, size_bytes, status, created_at, expires_at }) => ({
      id,
      file_name,
      size_bytes,
      status,
      created_at,
      expires_at,
    })),
  };
};

/**
 * GET /v1/uploads/{id} as the column review reads it. The mock returns that review already; the
 * api returns the stored file, which is read the same way as a new upload.
 */
export const openUpload = async (id: string): Promise<ReviewedUpload> => {
  const row = await ok<FileUploadWire | (UploadAnalysis & { status?: string })>(
    api.GET('/v1/uploads/{id}', { params: { path: { id } } }),
  );
  if ('columns' in row && 'target' in row && Array.isArray(row.columns)) {
    return { ...row, status: typeof row.status === 'string' ? row.status : null };
  }
  const stored = row as FileUploadWire;
  return { ...(await readUpload(stored)), status: stored.status };
};

/** GET /v1/uploads/{id}/preview: the first rows of the stored file, as the load will write them. */
export const previewUpload = (id: string, limit = 25) =>
  ok<UploadPreview>(
    api.GET('/v1/uploads/{id}/preview', { params: { path: { id }, query: { limit } } }),
  );

/** PATCH /v1/uploads/{id} {layout}: the sheet read again with the layout operations chosen
 *  (DA-06); its columns come back as the new read gives them. */
export const setUploadLayout = async (id: string, choice: Partial<UploadLayoutChoice>) =>
  readUpload(
    await ok<FileUploadWire>(
      api.PATCH('/v1/uploads/{id}', { params: { path: { id } }, body: { layout: choice } }),
    ),
  );

/** DELETE /v1/uploads/{id}: removes the object and its upload record. */
export const deleteUpload = (id: string) =>
  ok<void>(api.DELETE('/v1/uploads/{id}', { params: { path: { id } } }));

/** POST /v1/uploads/{id}:commit creates the table with the columns as edited. */
export const commitUpload = async (id: string, columns: UploadColumn[]) => {
  const row = await ok<{ table_name?: string | null; display_name?: string | null }>(
    api.POST('/v1/uploads/{id}:commit', {
      params: { path: { id } },
      body: { column_map: columns },
    }),
  );
  return { table: row.table_name ?? row.display_name ?? 'bảng mới' };
};

/* ─── Tài liệu: collections and documents (P05) ───────────────────────── */

export type Tone = 'success' | 'warning' | 'error' | 'info' | 'idle';

/** GET /v1/collections ("v3.1 · Phi cấu trúc · Bộ sưu tập"), as the card draws it. */
export interface Collection {
  id: Uuid;
  name: string;
  icon: 'file' | 'mail' | 'phone';
  /** "PDF scan, ảnh · 18.400 tệp" */
  content_text: string;
  /** "14 trường · 96% đã trích · liên kết khoản vay" */
  extraction_text: string;
  /** null when archived. */
  status: { tone: Tone; text: string } | null;
  archived: boolean;
}

export interface CollectionDetail extends Collection {
  document_count: number;
  /** PROPOSAL: "đồng bộ từ SharePoint “Pháp chế/Tín dụng” mỗi giờ"; null without it. */
  sync_text: string | null;
  data_space_name: string | null;
  /** Pages of its documents with an open quality issue. */
  pages_pending_review: number;
}

export type StepState = 'done' | 'warn' | 'error' | 'todo';

/** One document of a collection, with its eight pre-processing steps (UC-05-02). */
export interface CollectionDocument {
  id: Uuid;
  title: string;
  /** "PDF · 48 trang" */
  type_text: string;
  steps: StepState[];
  validity: { text: string; warn: boolean } | null;
  status: { tone: Tone; text: string };
}

export interface DocumentDetail extends CollectionDocument {
  /** "Nạp tự động từ cổng văn bản · 08:12 hôm nay" */
  origin_text: string;
  processing: {
    state: 'done' | 'running' | 'pendingApproval' | 'error' | 'waiting';
    title: string;
    detail: string;
    duration: string | null;
  }[];
  excerpt: { label: string; text: string } | null;
  effective_text: string | null;
  impact_text: string | null;
}

type CollectionWire = components['schemas']['CollectionView'] & { display?: Collection };

const MEDIA_LABEL: Record<string, string> = {
  pdf: 'PDF',
  image: 'ảnh',
  docx: 'Word',
  xlsx: 'Excel',
  text: 'văn bản',
  email: 'thư điện tử',
  audio: 'ghi âm',
  html: 'trang web',
};

/** A collection of mail or recordings gets their icon; files otherwise. */
function readCollection(raw: CollectionWire): Collection {
  if (raw.display) return raw.display;
  const kinds = raw.media_kinds;
  return {
    id: raw.id,
    name: raw.name,
    icon:
      kinds.length === 1 && kinds[0] === 'email'
        ? 'mail'
        : kinds.length === 1 && kinds[0] === 'audio'
          ? 'phone'
          : 'file',
    content_text: kinds.length ? kinds.map((k) => MEDIA_LABEL[k] ?? k).join(', ') : 'mọi loại tệp',
    extraction_text: raw.extraction_schema_id ? 'Có lược đồ trích' : 'Chưa có lược đồ trích',
    status:
      raw.status === 'archived'
        ? null
        : raw.status === 'reindexing'
          ? { tone: 'info', text: 'Đang lập lại chỉ mục' }
          : { tone: 'success', text: 'Đang hoạt động' },
    archived: raw.status === 'archived',
  };
}

export const listCollections = async (): Promise<Page<Collection>> => {
  const page = await ok<Page<CollectionWire>>(
    api.GET('/v1/collections', { params: { query: ALL } }),
  );
  return { ...page, items: page.items.map(readCollection) };
};

type DocumentRowWire = components['schemas']['DocumentListItem'] & {
  display?: CollectionDocument;
};
type IssueWire = components['schemas']['QualityIssueView'];

/**
 * "đồng bộ từ SharePoint “Pháp chế/Tín dụng” · Hằng ngày, 03:00", from the collection's
 * document sources (GET /v1/document-sources); null when it has none.
 */
function syncText(feeds: components['schemas']['DocumentSourceView'][] | undefined) {
  const feed = feeds?.find((f) => f.status !== 'archived') ?? feeds?.[0];
  if (!feed) return null;
  const kind = CONNECTOR_LABEL[feed.kind] ?? feed.kind;
  const more = feeds!.length > 1 ? ` và ${feeds!.length - 1} nguồn khác` : '';
  return `đồng bộ từ ${kind} “${feed.location}” · ${cronText(feed.sync_cron)}${more}`;
}

/** A collection's row of the list, its documents counted, Data Space named, pages awaiting review. */
export const getCollection = async (id: string): Promise<CollectionDetail> => {
  const [page, docs, issues, spaces, feeds] = await Promise.all([
    ok<Page<CollectionWire>>(api.GET('/v1/collections', { params: { query: ALL } })),
    ok<Page<DocumentRowWire>>(
      api.GET('/v1/documents', { params: { query: { ...ALL, collection_id: id } } }),
    ),
    ok<Page<IssueWire>>(
      api.GET('/v1/quality-issues', { params: { query: { ...ALL, status: 'open' } } }),
    ).catch(() => null),
    spaceRefs(),
    ok<Page<components['schemas']['DocumentSourceView']>>(
      api.GET('/v1/document-sources', { params: { query: { ...ALL, collection_id: id } } }),
    ).catch(() => null),
  ]);
  const raw = page.items.find((c) => c.id === id);
  if (!raw) throw new V1Error(404, 'not_found', 'Không tìm thấy bộ sưu tập.');
  const ids = new Set(docs.items.map((d) => d.id));
  const pages = new Set(
    (issues?.items ?? [])
      .filter((i) => ids.has(i.document_id))
      .map((i) => `${i.document_id}|${i.page_no ?? 0}`),
  );
  const shown = readCollection(raw);
  // The list row's display carries the screen's sync line and counts when the API has no
  // collection-detail resource. Otherwise count the documents just loaded.
  const proposed = raw.display as (Collection & Partial<CollectionDetail>) | undefined;
  return {
    ...shown,
    document_count: proposed?.document_count ?? docs.items.length,
    sync_text: proposed?.sync_text ?? syncText(feeds?.items.filter((f) => f.collection_id === id)),
    data_space_name:
      proposed?.data_space_name ?? spaces.find((d) => d.id === raw.data_space_id)?.name ?? null,
    pages_pending_review: proposed?.pages_pending_review ?? pages.size,
  };
};

/** GET /v1/documents?collection_id= (A2 since 12/10/2026), each row with its eight steps. */
export const listDocuments = async (collectionId: string): Promise<Page<CollectionDocument>> => {
  const page = await ok<Page<DocumentRowWire>>(
    api.GET('/v1/documents', {
      params: {
        query: {
          ...ALL,
          collection_id: collectionId,
        },
      },
    }),
  );
  return {
    ...page,
    items: page.items.map((raw) => raw.display ?? readCollectionDocument(raw)),
  };
};
/** What the collection page reads of a document: the list row's fields (DocumentListItem). */
type DocumentApi = Pick<
  components['schemas']['DocumentListItem'],
  | 'id'
  | 'title'
  | 'file_name'
  | 'media'
  | 'page_count'
  | 'status'
  | 'progress'
  | 'effective_from'
  | 'effective_to'
  | 'created_at'
>;

/** document.status in words, with the tone of its dot. */
export const DOCUMENT_STATUS: Record<string, { tone: Tone; text: string }> = {
  received: { tone: 'idle', text: 'Đã nhận' },
  processing: { tone: 'info', text: 'Đang xử lý' },
  waiting_review: { tone: 'warning', text: 'Chờ người xem' },
  ready: { tone: 'success', text: 'Sẵn sàng' },
  failed: { tone: 'error', text: 'Lỗi' },
  removed: { tone: 'idle', text: 'Đã gỡ' },
};

/*
 * The eight pre-processing steps (UC-05-02) said from the document's status and progress: all
 * done when ready, the review step waiting while a person must look, the first one in error
 * when it failed, and as far as the pages and chunks read while it runs.
 */
function stepsOf(raw: DocumentApi): StepState[] {
  const all = (s: StepState) => Array<StepState>(8).fill(s);
  if (raw.status === 'ready') return all('done');
  if (raw.status === 'received') return all('todo');
  // Only what the progress shows: the steps run in order, so pages read means identification
  // and extraction ran, and chunks made means every step up to "chia đoạn" ran. Metadata and
  // the check are not reported apart, so they stay todo until the document is ready.
  const p = raw.progress;
  const done = p.chunks > 0 ? 6 : p.pages_read > 0 ? 2 : 1;
  return Array.from({ length: 8 }, (_, i): StepState => {
    if (i < done) return 'done';
    if (raw.status === 'failed' && i === done) return 'error';
    // A person must look: the check step waits on them.
    if (raw.status === 'waiting_review' && i === 7) return 'warn';
    return 'todo';
  });
}

/** What the Document agent did, from the progress the api reports (no step timings). */
function processingOf(
  raw: DocumentApi & { error?: string | null; open_quality_issues?: number },
): DocumentDetail['processing'] {
  const p = raw.progress;
  const ready = raw.status === 'ready';
  const failed = raw.status === 'failed';
  // An unfinished step failed with the document, waits with it on a person, or still runs.
  const running = (finished: boolean): DocumentDetail['processing'][number]['state'] =>
    finished ? 'done' : failed ? 'error' : raw.status === 'waiting_review' ? 'waiting' : 'running';
  if (raw.status === 'received') return [];
  const steps: DocumentDetail['processing'] = [
    {
      state: running(ready || (p.pages_total !== null && p.pages_read >= p.pages_total)),
      title: 'Đọc trang',
      detail: `${formatNumber(p.pages_read)}${p.pages_total !== null ? `/${formatNumber(p.pages_total)}` : ''} trang, ${formatNumber(p.pages_usable)} trang dùng được`,
      duration: null,
    },
  ];
  if (p.chunks > 0 || ready)
    steps.push({
      state: running(ready || (p.chunks > 0 && p.chunks_indexed >= p.chunks)),
      title: 'Chia đoạn và lập chỉ mục',
      detail: `${formatNumber(p.chunks_indexed)}/${formatNumber(p.chunks)} đoạn đã lập chỉ mục`,
      duration: null,
    });
  if ((raw.open_quality_issues ?? 0) > 0)
    steps.push({
      state: 'pendingApproval',
      title: 'Chờ người xem',
      detail: `${formatNumber(raw.open_quality_issues!)} vấn đề chất lượng đang mở`,
      duration: null,
    });
  if (failed && raw.error)
    steps.push({ state: 'error', title: 'Lỗi', detail: raw.error, duration: null });
  return steps;
}

const day = (iso: string) => iso.slice(0, 10).split('-').reverse().join('/');

/** GET /v1/documents/{id} as the collection page reads it (shared with the P05 viewer). */
export function readCollectionDocument(
  raw: DocumentApi & { error?: string | null; open_quality_issues?: number },
): DocumentDetail {
  const ended =
    raw.effective_to !== null && raw.effective_to < new Date().toISOString().slice(0, 10);
  return {
    id: raw.id,
    title: raw.title ?? raw.file_name,
    type_text: [MEDIA_LABEL[raw.media] ?? raw.media, raw.page_count && `${raw.page_count} trang`]
      .filter(Boolean)
      .join(' · '),
    steps: stepsOf(raw),
    validity: raw.effective_to
      ? { text: `${ended ? 'Hết hiệu lực' : 'Hiệu lực tới'} ${day(raw.effective_to)}`, warn: ended }
      : raw.effective_from
        ? { text: `Từ ${day(raw.effective_from)}`, warn: false }
        : null,
    status: DOCUMENT_STATUS[raw.status] ?? { tone: 'idle', text: raw.status },
    origin_text: `Nạp ${day(raw.created_at)}`,
    processing: processingOf(raw),
    excerpt: null,
    effective_text: raw.effective_from ? `Hiệu lực từ ${day(raw.effective_from)}` : null,
    impact_text: null,
  };
}

/* ─── Lệch cấu trúc · Duyệt thay đổi (UC-04-03) ───────────────────────── */

/*
 * A structure change found on a connected source. It is the A2 SchemaDrift resource (P14 reads
 * the same path for crawled sources, lib/v1/crawl.ts). A2 keeps what changed in `signals`; the
 * column changes are read from signals.changes when the scan wrote them, and the impact, the
 * agent's proposal and the reviewers are PROPOSAL (empty without them).
 */
export type ColumnChangeKind = 'add_column' | 'widen_type' | 'change_type' | 'drop_column';

export interface ColumnChange {
  column: string;
  /** The type before and after; null when the column did not exist / no longer exists. */
  before: string | null;
  after: string | null;
  kind: ColumnChangeKind;
  /** What the change means beyond its kind ("an toàn", "2 chỉ số dùng cột này"). */
  note: string | null;
}

export interface SourceDrift {
  id: Uuid;
  source_id: Uuid;
  source_name: string;
  /** The job the change paused, and its table. */
  job_id: Uuid | null;
  table_name: string;
  /** "Thẻ tín dụng đổi cấu trúc" */
  title: string;
  status: 'pending' | 'accepted' | 'rejected';
  /** "08:00 hôm nay khi quét" */
  detected_text: string;
  job_paused: boolean;
  held_records: number;
  changes: ColumnChange[];
  /** Who assessed the impact and when ("Agent Chất lượng dữ liệu", "08:02"). */
  impact_by: { name: string; at_text: string } | null;
  impact: { object: string; kind_label: string; effect: string }[];
  /** The agent's recommendation, one paragraph. */
  proposal: string | null;
  /** Who must approve, as a sentence. */
  reviewers_text: string;
  /** What happens on rejection, as a sentence. */
  if_rejected_text: string;
  /** A change breaking a metric needs a second approver (the metric's owner). */
  approvals_required: number;
  approvals: { name: string; at: Timestamp }[];
}

type DriftWire = components['schemas']['SchemaDriftItem'] & { display?: SourceDrift };

const DRIFT_STATUS: Record<string, SourceDrift['status']> = {
  approved_new: 'accepted',
  manual_fix: 'accepted',
  reverted: 'rejected',
  false_alarm: 'rejected',
};

const CHANGE_KINDS = new Set<ColumnChangeKind>([
  'add_column',
  'widen_type',
  'change_type',
  'drop_column',
]);

/** signals.changes as the scan writes them: column, before, after, kind. */
function changesOf(signals: unknown): ColumnChange[] {
  const list = (signals as { changes?: unknown } | null)?.changes;
  if (!Array.isArray(list)) return [];
  return list.flatMap((item): ColumnChange[] => {
    const c = item as Record<string, unknown>;
    if (typeof c?.column !== 'string' || !CHANGE_KINDS.has(c.kind as ColumnChangeKind)) return [];
    return [
      {
        column: c.column,
        before: typeof c.before === 'string' ? c.before : null,
        after: typeof c.after === 'string' ? c.after : null,
        kind: c.kind as ColumnChangeKind,
        note: typeof c.note === 'string' ? c.note : null,
      },
    ];
  });
}

function readSourceDrift(raw: DriftWire, sourceName: string): SourceDrift {
  if (raw.display) return raw.display;
  const signals = (raw.signals ?? {}) as { table?: unknown };
  const table = typeof signals.table === 'string' ? signals.table : '';
  const at = new Date(raw.created_at);
  return {
    id: raw.id,
    source_id: raw.source_id,
    source_name: sourceName,
    job_id: null,
    table_name: table,
    title: `${sourceName || 'Nguồn'} đổi cấu trúc`,
    status: raw.resolution ? (DRIFT_STATUS[raw.resolution] ?? 'pending') : 'pending',
    detected_text: `${String(at.getHours()).padStart(2, '0')}:${String(at.getMinutes()).padStart(2, '0')} ${at.toLocaleDateString('vi-VN')}`,
    job_paused: raw.action === 'pause' || raw.action === 'quarantine',
    held_records: 0,
    changes: changesOf(raw.signals),
    impact_by: null,
    impact: [],
    proposal: null,
    reviewers_text: '',
    if_rejected_text: '',
    approvals_required: 1,
    approvals: [],
  };
}

/*
 * The drifts of the connected sources: GET /v1/schema-drifts?source_id= for each source (the
 * same list also holds the crawled sources' drifts, which P14 shows).
 */
async function connectedDrifts(open: boolean): Promise<SourceDrift[]> {
  const sources = await ok<Page<SourceWire>>(api.GET('/v1/sources', { params: { query: ALL } }));
  const pages = await Promise.all(
    sources.items.map(async (source) => {
      const page = await ok<Page<DriftWire>>(
        api.GET('/v1/schema-drifts', {
          params: {
            query: {
              ...ALL,
              source_id: source.id,
              ...(open ? { resolution: 'open' } : {}),
            },
          },
        }),
      );
      return page.items
        .filter((raw) => raw.source_id === source.id)
        .map((raw) => readSourceDrift(raw, source.name));
    }),
  );
  return pages.flat();
}

/** Open drifts of connected sources, the newest first as the api orders them. */
export const listSourceDrifts = async (): Promise<Page<SourceDrift>> => ({
  items: await connectedDrifts(true),
  next_page_token: '',
});

/** A2 has no GET /v1/schema-drifts/{id}: the drift is found among the sources' drifts. */
export const getSourceDrift = async (id: string): Promise<SourceDrift> => {
  const drift = (await connectedDrifts(false)).find((d) => d.id === id);
  if (!drift) throw new V1Error(404, 'not_found', 'Không tìm thấy thay đổi cấu trúc.');
  return drift;
};

/**
 * A2 :resolve: accepting is approved_new (load on with the new structure), rejecting is reverted
 * (keep the old one). PROPOSAL: a change breaking a metric needs a second approver; the api
 * answers 409 to the first one's second approval.
 */
export const resolveSourceDrift = async (
  id: string,
  body: { resolution: 'accept' | 'reject'; note?: string },
) =>
  readSourceDrift(
    await ok<DriftWire>(
      api.POST('/v1/schema-drifts/{id}:resolve', {
        params: { path: { id } },
        body: {
          resolution: body.resolution === 'accept' ? 'approved_new' : 'reverted',
          note: body.note ?? null,
        } satisfies components['schemas']['DriftResolve'],
      }),
    ),
    '',
  );

/* ─── Job nạp · Thiết lập (UC-04-06) ──────────────────────────────────── */

export type JobMethod = IngestionJob['method'];

/** A table that can get an ingestion job, with what the agent suggests for it. */
export interface JobCandidate {
  dataset_id: Uuid;
  /** Set when the candidate is read from A2 (its job is created on the source); null on the PROPOSAL. */
  source_id: Uuid | null;
  /** The table as the source names it, JobCreate.source_object: "dbo.card_transactions". */
  source_object: string;
  table_name: string;
  source_name: string;
  /** Columns that can serve as the incremental cursor, the suggested one first. */
  cursor_columns: { name: string; data_type: string; hint: string | null }[];
  /** The cursor's value now (the next run reads past it). */
  cursor_value: string | null;
  suggested_method: JobMethod;
  /** "raw.card_transactions · ghi thêm theo phân vùng ngày" */
  target_text: string;
  /** PROPOSAL: the agent's estimate of a run; null without it. */
  estimate: { rows_per_run: string; duration: string; source_load: string } | null;
}

/*
 * From A2: the tables of the sources in ingest mode that no job reads yet (a job names its table
 * in source_object) and that the source's login can read (DatasetDetail.can_select, DF-13), each
 * with the columns the catalogue ranks as cursors (cursor_candidates, with why). The cursor's
 * current value and the estimate are PROPOSAL and absent here.
 */
async function servedJobCandidates(): Promise<Page<JobCandidate>> {
  const [sources, jobs] = await Promise.all([
    ok<Page<SourceWire>>(api.GET('/v1/sources', { params: { query: ALL } })),
    ok<Page<components['schemas']['IngestionJobSummary']>>(
      api.GET('/v1/jobs', { params: { query: ALL } }),
    ),
  ]);
  const sourceItems = sources.items ?? [];
  const ingest = new Map(sourceItems.filter((s) => s.mode === 'ingest').map((s) => [s.id, s]));
  const datasetPages = await Promise.all(
    [...ingest.keys()].map((sourceId) =>
      ok<Page<DatasetWire>>(
        api.GET('/v1/datasets', { params: { query: { ...ALL, source_id: sourceId } } }),
      ),
    ),
  );
  const datasets = [
    ...new Map(datasetPages.flatMap((page) => page?.items ?? []).map((d) => [d.id, d])).values(),
  ];
  const read = new Set((jobs.items ?? []).map((j) => `${j.source_id}|${j.source_object}`));
  const free = datasets.filter((d) => {
    if (!d.source_id || !ingest.has(d.source_id)) return false;
    const qualified = d.schema_name ? `${d.schema_name}.${d.table_name}` : d.table_name;
    return !read.has(`${d.source_id}|${qualified}`) && !read.has(`${d.source_id}|${d.table_name}`);
  });
  const details = await Promise.all(
    free.map((d) =>
      ok<components['schemas']['DatasetDetail']>(
        api.GET('/v1/datasets/{id}', { params: { path: { id: d.id } } }),
      ),
    ),
  );
  // A table the login cannot read would fail its job's first run: it is not offered. Unknown
  // (null: the engine does not say) is offered.
  const readable = free.filter((_, i) => details[i]?.can_select !== false);
  const items = await Promise.all(
    readable.map(async (d): Promise<JobCandidate> => {
      const detail = details[free.indexOf(d)];
      const cursor_columns = (detail?.cursor_candidates ?? []).map((c) => ({
        name: c.name,
        data_type: c.data_type,
        hint: c.hint,
      }));
      const qualified = d.schema_name ? `${d.schema_name}.${d.table_name}` : d.table_name;
      return {
        dataset_id: d.id,
        source_id: d.source_id ?? null,
        source_object: qualified,
        table_name: d.table_name,
        source_name: ingest.get(d.source_id ?? '')?.name ?? '',
        cursor_columns,
        cursor_value: null,
        suggested_method: cursor_columns.length ? 'incremental' : 'schedule',
        target_text: qualified,
        estimate: null,
      };
    }),
  );
  items.sort(
    (a, b) =>
      Number(b.suggested_method === 'incremental') - Number(a.suggested_method === 'incremental'),
  );
  return { items, next_page_token: '' };
}

/**
 * Compatibility helper over GET /v1/sources and GET /v1/jobs — tables of ingest sources without a job, with the
 * agent's suggestion. Where it is not served (404) the candidates are read from A2.
 */
export const listJobCandidates = (): Promise<Page<JobCandidate>> => servedJobCandidates();

export interface NewJob {
  dataset_id: Uuid;
  method: JobMethod;
  cursor_column: string | null;
  schedule: 'every_2h_daytime' | 'hourly' | 'daily_night';
  /** Lag beyond which the owner is warned. */
  freshness_sla_hours: number;
  retry: 'backoff_3' | 'once' | 'none';
  /** Always true: a run never starts while the previous one is still running. */
  no_overlap: true;
  on_schema_change: 'accept_new_columns' | 'pause_and_ask' | 'continue_and_notify';
  on_invalid_record: 'quarantine_30d' | 'skip_and_log' | 'stop';
}

export interface DryRunResult {
  rows_read: number;
  checks: { title: string; result: string; ok: boolean }[];
}

/**
 * Dry-run asks worker-ingest for up to 1,000 source rows (202 + poll GET /v1/job-samples/{id}).
 */
export const dryRunJob = async (body: NewJob, candidate: JobCandidate): Promise<DryRunResult> => {
  if (!candidate.source_id)
    throw new V1Error(422, 'source_required', 'Cần chọn bảng thuộc một nguồn dữ liệu.');
  const accepted = await okAs<{ id: string; status: string; poll_after_ms?: number }>(
    api.POST('/v1/sources/{id}/jobs', {
      params: { path: { id: candidate.source_id }, query: { dry_run: true } },
      body: {
        name: candidate.table_name,
        mode: JOB_MODE[body.method] ?? 'full',
        source_object: candidate.source_object,
        target_dataset_id: body.dataset_id,
        cursor_column:
          body.method === 'incremental' || body.method === 'cdc' ? body.cursor_column : null,
        schedule_cron: body.method === 'cdc' ? '*/1 * * * *' : SCHEDULE_CRON[body.schedule],
        freshness_sla: `PT${body.freshness_sla_hours}H`,
        retry_policy: body.retry,
        on_schema_change: body.on_schema_change,
        on_invalid_record: body.on_invalid_record,
        ...(body.on_invalid_record === 'quarantine_30d' ? { dlq_retention_days: 30 } : {}),
      },
    }),
  );
  let raw: {
    status: string;
    sample?: Record<string, unknown>[];
    errors?: unknown[];
    note?: string | null;
  } = { status: accepted.status };
  for (let attempt = 0; attempt < 30; attempt++) {
    await sleep(accepted.poll_after_ms ?? 2000);
    raw = await v1Get(`/job-samples/${pathId(accepted.id)}`);
    if (raw.status !== 'running') break;
  }
  if (raw.status === 'running')
    throw new V1Error(504, 'timeout', 'Chạy thử chưa có kết quả, hãy thử lại sau.');
  if (raw.status === 'failed')
    throw new V1Error(422, 'sample_failed', raw.note ?? 'Không đọc được mẫu từ nguồn.');
  return {
    rows_read: (raw.sample ?? []).length,
    checks: [
      {
        title:
          body.method === 'incremental' || body.method === 'cdc'
            ? 'Đọc được theo con trỏ'
            : 'Đọc được từ nguồn',
        result: raw.note ?? `${(raw.sample ?? []).length} dòng mẫu`,
        ok: true,
      },
      ...(raw.errors?.length
        ? [
            {
              title: 'Dòng thiếu trường bắt buộc',
              result: `${raw.errors?.length} · sẽ vào hàng bản ghi lỗi`,
              ok: false,
            },
          ]
        : []),
    ],
  };
};

const SCHEDULE_CRON: Record<NewJob['schedule'], string> = {
  every_2h_daytime: '0 8-18/2 * * *',
  hourly: '0 * * * *',
  daily_night: '0 1 * * *',
};
/** Poll-CDC: dense Temporal tick (UTC), same cursor window as incremental — not log CDC. */
const CDC_SCHEDULE_CRON = '*/1 * * * *';
const JOB_MODE: Partial<Record<JobMethod, 'full' | 'incremental' | 'cdc'>> = {
  incremental: 'incremental',
  cdc: 'cdc',
};

const cursorModes = (method: JobMethod) => method === 'incremental' || method === 'cdc';

/**
 * A candidate gets its job with POST /v1/sources/{id}/jobs (JobCreate), including run policies,
 * in `dataSpaceId` (default: the current one): for a table of another Data Space's source, one
 * the table was assigned to.
 */
export const createJob = (
  body: NewJob,
  candidate: Pick<JobCandidate, 'source_id' | 'source_object' | 'table_name'>,
  dataSpaceId?: string,
) => {
  if (!candidate.source_id)
    throw new V1Error(422, 'source_required', 'Cần chọn bảng thuộc một nguồn dữ liệu.');
  const mode = JOB_MODE[body.method] ?? 'full';
  return okAs<components['schemas']['IngestionJobSummary']>(
    api.POST('/v1/sources/{id}/jobs', {
      ...(dataSpaceId ? { headers: { 'X-Data-Space': dataSpaceId } } : {}),
      params: { path: { id: candidate.source_id } },
      body: {
        name: candidate.table_name,
        mode,
        source_object: candidate.source_object,
        cursor_column: cursorModes(body.method) ? body.cursor_column : null,
        schedule_cron: mode === 'cdc' ? CDC_SCHEDULE_CRON : SCHEDULE_CRON[body.schedule],
        freshness_sla: `PT${body.freshness_sla_hours}H`,
        retry_policy: body.retry,
        on_schema_change: body.on_schema_change,
        on_invalid_record: body.on_invalid_record,
        ...(body.on_invalid_record === 'quarantine_30d' ? { dlq_retention_days: 30 } : {}),
      },
    }),
  );
};

/** "Nạp dữ liệu" at connect step 5: how every chosen table of an ingest source is loaded. */
export interface LoadPlan {
  method: 'incremental' | 'full';
  schedule: NewJob['schedule'];
  freshness_sla_hours: number;
  on_schema_change: 'pause_and_ask' | 'continue_and_notify';
  /** A table's own choice: a cursor column, or null for the whole table; absent → `method`'s. */
  cursors: Record<string, string | null>;
}

export const DEFAULT_LOAD_PLAN: LoadPlan = {
  method: 'incremental',
  schedule: 'every_2h_daytime',
  freshness_sla_hours: 4,
  on_schema_change: 'pause_and_ask',
  cursors: {},
};

/** The columns each scanned table offers as its incremental cursor, best first (DF-13). */
export const listCursorColumns = async (datasetIds: string[]) =>
  Object.fromEntries(
    await Promise.all(
      datasetIds.map(async (id) => {
        const detail = await ok<components['schemas']['DatasetDetail']>(
          api.GET('/v1/datasets/{id}', { params: { path: { id } } }),
        );
        return [id, (detail.cursor_candidates ?? []).map((c) => c.name)] as const;
      }),
    ),
  ) as Record<string, string[]>;

interface LoadTarget {
  /** "shop.orders", as the source names it. */
  table: string;
  dataset_id: string;
  data_space_id: string;
  cursor_column: string | null;
}

/**
 * One load job per (table, Data Space); worker-ingest runs a job's first load when it is made.
 * A table that already has its job there is skipped: a flow resumed after a reload mid-save
 * makes no second one.
 */
export async function startLoadJobs(sourceId: string, targets: LoadTarget[], plan: LoadPlan) {
  const spaces = [...new Set(targets.map((t) => t.data_space_id))];
  const existing = new Set(
    (
      await Promise.all(
        spaces.map(async (space) => {
          const jobs = await ok<Page<components['schemas']['IngestionJobSummary']>>(
            api.GET('/v1/jobs', {
              headers: { 'X-Data-Space': space },
              params: { query: { ...ALL, source_id: sourceId } },
            }),
          );
          return (jobs.items ?? []).map((j) => `${space}|${j.source_object}`);
        }),
      )
    ).flat(),
  );
  let created = 0;
  const failed: { table: string; data_space_id: string; message: string }[] = [];
  for (const t of targets) {
    if (existing.has(`${t.data_space_id}|${t.table}`)) continue;
    try {
      await createJob(
        {
          dataset_id: t.dataset_id,
          method: t.cursor_column ? 'incremental' : 'schedule',
          cursor_column: t.cursor_column,
          schedule: plan.schedule,
          freshness_sla_hours: plan.freshness_sla_hours,
          retry: 'backoff_3',
          no_overlap: true,
          on_schema_change: plan.on_schema_change,
          on_invalid_record: 'quarantine_30d',
        },
        {
          source_id: sourceId,
          source_object: t.table,
          table_name: t.table.split('.').pop() ?? t.table,
        },
        t.data_space_id,
      );
      created += 1;
    } catch (e) {
      failed.push({ ...t, message: e instanceof Error ? e.message : String(e) });
    }
  }
  return { created, failed };
}

/** Backfill a closed date range; the job cursor is not advanced. */
export const backfillJob = (id: string, from: string, to: string) =>
  ok(
    api.POST('/v1/jobs/{id}:backfill', {
      params: { path: { id } },
      body: { from, to },
    }),
  );

export const resolveJobDrift = (id: string, action: 'rebuild_full' | 'accept_additive' | 'pause') =>
  okAs<components['schemas']['IngestionJobSummary']>(
    v1Send('POST', `/jobs/${pathId(id)}:resolve-drift`, { action }),
  );

/* ─── Bản ghi lỗi (UC-04-07) ──────────────────────────────────────────── */

/**
 * Records a job could not load (A2 GET /v1/jobs/{id}/dlq), grouped here by job and error kind
 * as the screen draws them. Only what DlqRecordView carries: the api keeps a reference to the
 * payload (payload_ref) and serves no read of it, no suggested fix and no link to a structure
 * change, so the screen draws none of them.
 */
export interface ErrorRecordGroup {
  /** job id and error kind. */
  id: string;
  cause: string;
  job_id: Uuid;
  table_name: string;
  count: number;
  /** How long the records stay in the dead-letter queue (DLQ). */
  retention_days: number;
  /** When the oldest record of the group failed. */
  batch_at: Timestamp;
  /** The table the job loads, as the source names it. */
  target_table: string;
  /** The ingest.dlq_record rows of the group, none already queued; reload and discard send them. */
  record_ids?: Uuid[];
}

type DlqRecordWire = components['schemas']['DlqRecordView'];

/** A job's pending records still to decide: those whose replay is not already on its way. */
const toDecide = (job: IngestionJobWire) => (job.dlq_pending ?? 0) - (job.dlq_queued ?? 0);

/*
 * The jobs that hold records in the DLQ to decide on, each one's pending records not already
 * queued for reload, grouped by error kind. `pending` is the jobs' own count of those: the
 * records read back may be fewer (allPages stops at 10,000), and the totals must not shrink to
 * what was read. `queued` is the records on their way, which the list leaves out.
 */
export const listErrorGroups = async (): Promise<
  Page<ErrorRecordGroup> & { pending: number; queued: number }
> => {
  const jobs = await allPages((page) =>
    ok<Page<IngestionJobWire>>(api.GET('/v1/jobs', { params: { query: page } })),
  );
  const holding = jobs.items.filter((job) => toDecide(job) > 0);
  const groups = await Promise.all(
    holding.map(async (job) => {
      const dlq = await allPages((page) =>
        ok<Page<DlqRecordWire>>(
          api.GET('/v1/jobs/{id}/dlq', {
            // A record whose replay is on its way stays pending until worker-ingest loads it;
            // offered again, a click would do nothing.
            params: {
              path: { id: job.id },
              query: { ...page, status: 'pending', replay_queued: false },
            },
          }),
        ),
      );
      const byKind = new Map<string, DlqRecordWire[]>();
      for (const record of dlq.items)
        byKind.set(record.error_kind, [...(byKind.get(record.error_kind) ?? []), record]);
      return [...byKind].map(([kind, records]): ErrorRecordGroup => {
        const oldest = [...records].sort((a, b) => a.created_at.localeCompare(b.created_at))[0];
        return {
          id: `${job.id}|${kind}`,
          // The kind is a code; the oldest record's own message says the cause in words.
          cause: oldest.error || kind,
          job_id: job.id,
          table_name: job.source_object,
          count: records.length,
          retention_days: job.dlq_retention_days ?? 30,
          batch_at: oldest.created_at,
          target_table: job.source_object,
          record_ids: records.map((r) => r.id),
        };
      });
    }),
  );
  return {
    next_page_token: '',
    items: groups.flat(),
    pending: holding.reduce((n, job) => n + toDecide(job), 0),
    queued: jobs.items.reduce((n, job) => n + (job.dlq_queued ?? 0), 0),
  };
};

/** Records one bulk call takes (DLQ_BULK_MAX, api ingest/schemas.py). */
const BULK_MAX = 10_000;

/** Records the api left alone for one reason: the code a single record's route would answer. */
interface BulkRefusal {
  code: string;
  detail: string;
  count: number;
}

/** What a bulk reload or discard did, summed over the jobs it touched. */
export interface BulkOutcome {
  /** Queued for reload, or discarded. */
  done: number;
  /** Needed nothing: already on its way or reloaded (reload), already discarded (discard). */
  skipped: number;
  /** Refused, by reason. */
  refused: BulkRefusal[];
}

type BulkAnswer = { skipped: number; refused: components['schemas']['DlqRefusal'][] };

/*
 * One POST per job (per BULK_MAX records of it): the api decides each record as its own route
 * would, under the records' locks, and answers what it did, so a double click or a second tab
 * queues nothing twice. A job whose call fails counts its records refused with that error, so
 * what the other jobs did still shows; every call failing rejects with the first error.
 */
async function eachJob(
  groups: ErrorRecordGroup[],
  post: (job: string, ids: string[]) => Promise<BulkAnswer & { done: number }>,
): Promise<BulkOutcome> {
  const byJob = new Map<string, string[]>();
  for (const g of groups)
    byJob.set(g.job_id, [...(byJob.get(g.job_id) ?? []), ...(g.record_ids ?? [])]);
  const calls = [...byJob].flatMap(([job, ids]) =>
    Array.from({ length: Math.ceil(ids.length / BULK_MAX) }, (_, i) => ({
      job,
      ids: ids.slice(i * BULK_MAX, (i + 1) * BULK_MAX),
    })),
  );
  const settled = await Promise.allSettled(calls.map(({ job, ids }) => post(job, ids)));
  const failed = settled.find((s): s is PromiseRejectedResult => s.status === 'rejected');
  if (failed && settled.every((s) => s.status === 'rejected')) throw failed.reason;
  const outcome: BulkOutcome = { done: 0, skipped: 0, refused: [] };
  const refuse = (code: string, detail: string, count: number) => {
    const same = outcome.refused.find((r) => r.code === code && r.detail === detail);
    if (same) same.count += count;
    else outcome.refused.push({ code, detail, count });
  };
  settled.forEach((s, i) => {
    if (s.status === 'fulfilled') {
      outcome.done += s.value.done;
      outcome.skipped += s.value.skipped;
      for (const r of s.value.refused) refuse(r.code, r.detail, r.record_ids.length);
    } else {
      const error = s.reason;
      refuse(
        error instanceof V1Error ? error.code : 'error',
        error instanceof Error ? error.message : String(error),
        calls[i].ids.length,
      );
    }
  });
  return outcome;
}

/*
 * POST /v1/jobs/{id}/dlq:replay with the job's records; the job loads them in time order. The
 * api answers 202 and the records stay pending until worker-ingest loads them, so `done` is
 * what was queued; the list leaves queued records out (replay_queued=false).
 */
export const reloadErrorGroups = (groups: ErrorRecordGroup[]) =>
  eachJob(groups, async (id, ids) => {
    const answer = await ok(
      api.POST('/v1/jobs/{id}/dlq:replay', { params: { path: { id } }, body: { record_ids: ids } }),
    );
    return { ...answer, done: answer.queued };
  });

/** POST /v1/jobs/{id}/dlq:discard {record_ids, reason}; the reason goes to the audit log. */
export const discardErrorGroups = (groups: ErrorRecordGroup[], reason: string) =>
  eachJob(groups, async (id, ids) => {
    const answer = await ok(
      api.POST('/v1/jobs/{id}/dlq:discard', {
        params: { path: { id } },
        body: { record_ids: ids, reason },
      }),
    );
    return { ...answer, done: answer.discarded };
  });

/* ─── Khám phá bảng (UC-04-02, UC-06-02) ──────────────────────────────── */

export type FilterOp = 'eq' | 'gte' | 'lte';

export type ExploreFilter = {
  column: string;
  op: FilterOp;
  value: string;
};

export type CellValue = string | number | null;

const PREVIEW_ROWS = 50;

/** Preview rows; the catalog action is kept as a compatibility path over query-runs. */
export interface TablePreview {
  id: Uuid;
  name: string;
  source_name: string;
  row_count: number;
  matched_rows: number;
  /** The run read PREVIEW_ROWS rows and stopped: a count from it is "at least", not the total. */
  row_count_capped: boolean;
  matched_capped: boolean;
  /** "snapshot 30/09 v3" */
  snapshot_text: string;
  columns: { name: string; type_label: string; numeric: boolean; masked: boolean }[];
  rows: CellValue[][];
  /** Indexes of rows identical to an earlier row. */
  duplicate_rows: number[];
  /** The Data Quality agent's remark on these rows, if any. */
  quality: { agent_name: string; text: string } | null;
}

/** The table's rows under the filters, through the query-run path (the caller's policy applies). */
export const previewTable = async (id: string, filters: ExploreFilter[]): Promise<TablePreview> => {
  const dataset = await ok<DatasetDetailWire>(
    api.GET('/v1/datasets/{id}', { params: { path: { id } } }),
  );
  const [source, run] = await Promise.all([
    dataset.source_id
      ? ok<SourceWire>(api.GET('/v1/sources/{id}', { params: { path: { id: dataset.source_id } } }))
      : null,
    ok<components['schemas']['QueryRunView']>(
      api.POST('/v1/query-runs', {
        body: {
          dataset_id: id,
          filters,
          limit: PREVIEW_ROWS,
        },
      }),
    ),
  ]);
  const finished = await awaitQueryRun(run);
  const result = await getQueryRows(finished.id, PREVIEW_ROWS);
  const rows = result.rows as CellValue[][];
  // row_count of a run is the rows it returned after its limit (query/executor.py).
  const read = finished.row_count ?? rows.length;
  const seen = new Map<string, number>();
  const duplicates: number[] = [];
  let pair: [number, number] | null = null;
  rows.forEach((row, i) => {
    const key = JSON.stringify(row);
    const earlier = seen.get(key);
    if (earlier === undefined) seen.set(key, i);
    else {
      duplicates.push(i);
      pair ??= [earlier, i];
    }
  });
  // The rows come in the result's column order: headers follow it, with the catalog's type and
  // PII label matched by name.
  const meta = new Map((dataset.columns ?? []).map((column) => [column.name, column]));
  const columns = result.columns.map((column) => {
    const known = meta.get(column.name);
    const type = known?.normalized_type || known?.data_type || column.type || 'unknown';
    return {
      name: column.name,
      type_label: type,
      numeric: ['integer', 'decimal', 'number', 'float', 'numeric'].includes(type),
      masked: Boolean(known?.pii_label),
    };
  });

  return {
    id: dataset.id,
    name: dataset.display_name ?? dataset.table_name,
    source_name: source?.name ?? 'Nguồn dữ liệu',
    row_count: dataset.row_estimate ?? finished.row_count ?? result.rows.length,
    row_count_capped: dataset.row_estimate == null && read >= PREVIEW_ROWS,
    // Without a filter every row matches; with one, the run counts what it read, which stops at
    // PREVIEW_ROWS: "50 dòng khớp" for a filter matching 12,000 rows is "at least 50".
    matched_rows: filters.length === 0 ? (dataset.row_estimate ?? read) : read,
    matched_capped: (filters.length > 0 || dataset.row_estimate == null) && read >= PREVIEW_ROWS,
    snapshot_text: 'Kết quả truy vấn mới nhất',
    columns,
    rows,
    duplicate_rows: duplicates,
    // A row identical to an earlier one in what was read: counted here, not guessed.
    quality: pair
      ? {
          agent_name: 'Kiểm tra dòng trùng',
          text: `dòng ${pair[1] + 1} trùng hoàn toàn với dòng ${pair[0] + 1} (${duplicates.length} bản ghi trùng trong bộ lọc này).`,
        }
      : null,
  };
};

/** Column statistics; falls back to the latest masked catalog profile. */
export interface ColumnStats {
  name: string;
  /** "số nguyên" */
  type_label: string;
  null_ratio: number;
  distinct: number;
  min: string;
  max: string;
  median: string;
  /** Bars 0..1, left to right; `flagged` buckets are drawn in a second colour. */
  histogram: { height: number; flagged: boolean }[];
  /** "0 · 30 · 60 · 90 · 120 · 180+ ngày" */
  buckets_text: string;
}

export const getColumnStats = async (id: string, column: string): Promise<ColumnStats> => {
  try {
    return await okAs<ColumnStats>(
      api.GET('/v1/datasets/{id}/columns/{column}', { params: { path: { id, column } } }),
    );
  } catch (error) {
    if (!(error instanceof V1Error) || error.status !== 404) throw error;
    const dataset = await ok<DatasetDetailWire>(
      api.GET('/v1/datasets/{id}', { params: { path: { id } } }),
    );
    const found = dataset.columns?.find((candidate) => candidate.name === column);
    if (!found) throw new V1Error(404, 'not_found', 'Không tìm thấy cột.');
    if (found.pii_label) {
      throw new V1Error(
        403,
        'masked_column',
        'Cột dữ liệu cá nhân không lập hồ sơ, chỉ hiện “đã che”.',
      );
    }
    const profile = found.profile;
    if (!profile) throw new V1Error(404, 'not_found', 'Cột chưa có hồ sơ dữ liệu.');
    const histogram =
      histogramFrom(profile.top_values)?.map((height) => ({
        height,
        flagged: false,
      })) ?? [];
    return {
      name: found.name,
      type_label: found.normalized_type || found.data_type,
      null_ratio: Number(profile.null_ratio ?? 0),
      distinct: profile.distinct_est ?? 0,
      min: profile.min_value ?? '—',
      max: profile.max_value ?? '—',
      median: '—',
      histogram,
      buckets_text:
        histogram.length > 0 ? 'Phân bố theo giá trị phổ biến' : 'Chưa đủ dữ liệu để lập biểu đồ',
    };
  }
};

/** A2: POST /v1/datasets/{id}:derive registers a derived table from filters; worker-agent builds it. */
export const deriveTable = async (
  id: string,
  body: { filters: ExploreFilter[]; drop_duplicates: boolean },
) =>
  okAs<{ id: Uuid; name: string; row_count: number | null }>(
    api.POST('/v1/datasets/{id}:derive', { params: { path: { id } }, body }),
  );

/* ─── Kết nối API (UC-04-01, REST connector) ──────────────────────────── */

export type ApiAuth = 'oauth2_client' | 'api_key' | 'bearer';

/** The request a REST source makes; the secret is a reference, never the value. */
export type ApiRequest = {
  url: string;
  query: string;
  headers: { name: string; value: string }[];
  auth: ApiAuth;
  secret_ref: string;
  pagination: 'page' | 'cursor' | 'none';
  max_pages: number;
  schedule: 'hourly' | 'every_2h' | 'daily';
  rate_limit_per_second: number;
  retries: number;
};

export type ApiFieldMapping = {
  /** JSONPath-like, "data[].card_id". */
  path: string;
  column: string;
  type: 'text' | 'number' | 'date' | 'boolean';
  note: string | null;
};

/** GET /v1/sources/{id}/api-config — an existing REST source and its health. */
export interface ApiSourceConfig {
  source_id: Uuid;
  name: string;
  request: ApiRequest;
  mapping: ApiFieldMapping[];
  health: {
    last_run_text: string;
    latency_ms: number;
    errors_7d_text: string;
    /** A gap in the data, with the dates a backfill covers. */
    gap: { text: string; from: string; to: string; label: string } | null;
  } | null;
}

export const getApiConfig = async (sourceId: string) =>
  okAs<ApiSourceConfig>(
    api.GET('/v1/sources/{id}/api-config', { params: { path: { id: sourceId } } }),
  );

interface ApiTryResult {
  status: number;
  duration_ms: number;
  /** The response body, pretty-printed, personal data masked. */
  body: string;
  /** Fields found in the response, with the agent's suggested column. */
  mapping: ApiFieldMapping[];
}

/**
 * POST /v1/connectors/rest:try — one real GET by the connector worker, answered in the same call
 * (the key from OpenBao, public https only, no redirect). A refusal (422) or an unreachable API
 * (503) comes back as an error whose message says why.
 */
export const tryApiRequest = (request: ApiRequest) =>
  okAs<ApiTryResult>(api.POST('/v1/connectors/rest:try', { body: { request } }));

/** POST /v1/sources followed by PUT /v1/sources/{id}/api-config. */
export const createApiSource = async (body: {
  name: string;
  request: ApiRequest;
  mapping: ApiFieldMapping[];
}) => {
  // Untyped for `api`: the mock builds the REST source from it, the A3 backend ignores this extra
  // field and the config is persisted explicitly through PUT /sources/{id}/api-config below.
  const source = await v1Send<SourceWire>('POST', '/sources', {
    name: body.name,
    kind: 'rest_api',
    mode: 'ingest',
    api: { request: body.request, mapping: body.mapping },
  });
  await saveApiConfig(source.id, { request: body.request, mapping: body.mapping });
  return readSourceRow(source, []);
};

/** PUT /v1/sources/{id}/api-config. */
export const saveApiConfig = async (
  sourceId: string,
  body: { request: ApiRequest; mapping: ApiFieldMapping[] },
) =>
  okAs<ApiSourceConfig>(
    api.PUT('/v1/sources/{id}/api-config', { params: { path: { id: sourceId } }, body }),
  );

/**
 * Backfill belongs to an ingestion job in A3, not to the source itself. Resolve the source's
 * first job, then use the job backfill endpoint; the source verb remains a compatibility fallback
 * for the older adapter while it has no source_id on its job rows.
 */
export const backfillSource = async (sourceId: string, range: { from: string; to: string }) => {
  const jobs = await ok<Page<components['schemas']['IngestionJobSummary']>>(
    api.GET('/v1/jobs', {
      params: {
        query: {
          source_id: sourceId,
          page_size: 50,
        },
      },
    }),
  ).catch(() => null);
  const job = jobs?.items.find((item) => item.source_id === sourceId);
  if (job)
    return ok<{ id: string; status: string; poll_after_ms: number }>(
      api.POST('/v1/jobs/{id}:backfill', { params: { path: { id: job.id } }, body: range }),
    );
  // A backfill is a job's (POST /v1/jobs/{id}:backfill): a source without one has nothing to load.
  throw new V1Error(
    409,
    'no_job',
    'Nguồn này chưa có job nạp dữ liệu; hãy tạo job trước khi nạp lại.',
  );
};
