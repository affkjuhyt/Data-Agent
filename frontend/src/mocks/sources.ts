import { http, HttpResponse } from 'msw';
import { documentApi } from './documents';
import { recordQueryRun } from './explore';
import type {
  ActivateSource,
  ApiFieldMapping,
  ApiRequest,
  ApiSourceConfig,
  CellValue,
  ColumnStats,
  ErrorRecordGroup,
  ExploreFilter,
  JobCandidate,
  NewJob,
  SourceDrift,
  TablePreview,
  Collection,
  CollectionDetail,
  CollectionDocument,
  ColumnProfile,
  ConnectionTest,
  Connector,
  DocumentDetail,
  IngestionJob,
  NewSource,
  SecretRef,
  SourceRow,
  SourceTable,
  StepState,
  TableProfile,
  UploadAnalysis,
  UploadColumn,
} from '../lib/v1/sources';

/*
 * MSW handlers for lib/v1/sources.ts (Dữ liệu · Nguồn, Job nạp, Tải tệp, Tài liệu), with the
 * data of the P04/P05 frames. State lives in memory for the page's lifetime: a source created
 * in the connect flow appears in the list; its first connection test fails the read-only check
 * (the "lỗi quyền ghi" frame) and the next one passes, as if the DBA had revoked the grant.
 * This file serves GET /v1/sources too, with the richer rows; it must come before the base
 * handlers (mocks/handlers.ts) for that path.
 */
const page = <T>(items: T[]) => HttpResponse.json({ items, next_page_token: '' });

const problem = (status: number, code: string, detail: string) =>
  HttpResponse.json(
    {
      type: `https://docs.dataagent/errors/${code}`,
      title: code,
      status,
      code,
      detail,
      trace_id: 'mock',
    },
    { status, headers: { 'Content-Type': 'application/problem+json' } },
  );

const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
/** Today at hh:mm, or yesterday when that is still ahead, so a fixture time reads as in Figma. */
const at = (hh: number, mm: number) => {
  const d = new Date();
  d.setHours(hh, mm, 0, 0);
  if (d.getTime() > Date.now()) d.setDate(d.getDate() - 1);
  return d.toISOString();
};

const RISK = { id: 'ds-rui-ro-tin-dung', name: 'Rủi ro tín dụng' };
const RETAIL = { id: 'ds-kinh-doanh-ban-le', name: 'Kinh doanh bán lẻ' };
const FINANCE = { id: 'ds-tai-chinh', name: 'Tài chính' };
const OPERATIONS = { id: 'ds-van-hanh', name: 'Vận hành' };

function row(
  partial: Partial<SourceRow> &
    Pick<SourceRow, 'id' | 'name' | 'connector' | 'connector_label' | 'endpoint'>,
): SourceRow {
  return {
    // The catalog.source columns the list does not draw.
    data_space_id: 'ds-rui-ro-tin-dung',
    has_credentials: true,
    has_writeback_credentials: false,
    authority_level: 'level_1',
    conn_options: {},
    connector_icon: null,
    database_name: null,
    db_version: null,
    freshness_sla: null,
    host: null,
    port: null,
    max_concurrency: 4,
    query_timeout_s: 60,
    profile_cron: null,
    scan_cron: null,
    scan_schemas: [],
    scan_window: null,
    work_calendar_id: null,
    created_at: minutesAgo(30 * 24 * 60),
    updated_at: minutesAgo(60),
    kind: partial.connector,
    mode: 'ingest',
    status: 'active',
    status_reason: null,
    last_checked_at: minutesAgo(3),
    last_refreshed_at: null,
    late_by_minutes: null,
    refresh_text: null,
    status_label: 'Đúng lịch',
    schema_drift: false,
    drift_id: null,
    lag_seconds: null,
    held_records: null,
    data_spaces: [],
    last_test: null,
    ...partial,
  };
}

export function sourceRowsFixture(): SourceRow[] {
  return [
    row({
      id: 'src-core',
      name: 'Core banking',
      connector: 'oracle',
      connector_label: 'Oracle',
      endpoint: 'core-db.noibo',
      refresh_text: 'CDC',
      status_label: 'Đang đồng bộ',
      last_refreshed_at: at(10, 41),
      lag_seconds: 12,
      data_spaces: [RISK, RETAIL, FINANCE],
    }),
    row({
      id: 'src-dwh-retail',
      name: 'DWH bán lẻ',
      connector: 'sqlserver',
      connector_label: 'SQL Server',
      endpoint: 'dwh-retail',
      mode: 'federated',
      status: 'needs_fix',
      status_reason:
        'Không đăng nhập được từ 02:10. Thường do mật khẩu tài khoản kỹ thuật đã hết hạn.',
      status_label: 'Cần sửa · đăng nhập lỗi',
      last_refreshed_at: at(2, 10),
      late_by_minutes: 8 * 60,
      data_spaces: [RETAIL],
    }),
    row({
      id: 'src-gl',
      name: 'Sổ cái GL',
      connector: 'oracle',
      connector_label: 'Oracle',
      endpoint: 'gl-db',
      refresh_text: 'hằng ngày',
      last_refreshed_at: at(5, 30),
      data_spaces: [FINANCE],
    }),
    row({
      id: 'src-card',
      name: 'Thẻ tín dụng',
      connector: 'rest',
      connector_label: 'API',
      endpoint: 'card-api',
      refresh_text: '2 giờ',
      status_label: 'Đổi cấu trúc · chờ duyệt',
      schema_drift: true,
      drift_id: 'drift-card-0810',
      status_reason: 'Nguồn thêm trường mới; 1.402 bản ghi đang chờ bạn xem trước khi nạp.',
      last_refreshed_at: at(8, 0),
      held_records: 1402,
      data_spaces: [RISK],
    }),
    row({
      id: 'src-edw',
      name: 'Kho dữ liệu doanh nghiệp',
      connector: 'postgresql',
      connector_label: 'PostgreSQL',
      endpoint: 'edw',
      mode: 'federated',
      data_spaces: [RISK, RETAIL, FINANCE, OPERATIONS],
    }),
    row({
      id: 'src-txn-events',
      name: 'Sự kiện giao dịch',
      connector: 'kafka',
      connector_label: 'Kafka',
      endpoint: 'txn-events',
      refresh_text: 'liên tục',
      status_label: 'Đang đồng bộ',
      last_refreshed_at: at(10, 42),
      lag_seconds: 3,
      data_spaces: [OPERATIONS],
    }),
    row({
      id: 'src-credit-files',
      name: 'Hồ sơ tín dụng',
      connector: 'folder',
      connector_label: 'Tệp',
      endpoint: 'thư mục quét',
      refresh_text: 'tệp mới',
      status: 'testing',
      status_reason: '312 tệp đang đọc',
      status_label: 'Đang đọc 312 tệp',
      last_refreshed_at: at(10, 40),
      data_spaces: [RISK],
    }),
    row({
      id: 'src-callcenter',
      name: 'Tổng đài',
      connector: 'recording',
      connector_label: 'Ghi âm',
      endpoint: 'pbx-archive',
      refresh_text: 'hằng ngày',
      last_refreshed_at: at(6, 0),
      data_spaces: [OPERATIONS],
    }),
    row({
      id: 'src-mailbox',
      name: 'Hộp thư nghiệp vụ',
      connector: 'email',
      connector_label: 'Email',
      endpoint: 'nghiepvu@noibo',
      refresh_text: 'liên tục',
      status_label: 'Đang đồng bộ',
      last_refreshed_at: minutesAgo(2),
      lag_seconds: 40,
      data_spaces: [RETAIL],
    }),
    row({
      id: 'src-fx',
      name: 'Tỷ giá NHNN',
      connector: 'rest',
      connector_label: 'API',
      endpoint: 'sbv-fx',
      refresh_text: 'hằng ngày',
      last_refreshed_at: at(8, 30),
      data_spaces: [FINANCE],
    }),
    row({
      id: 'src-branches',
      name: 'Danh mục chi nhánh',
      connector: 'postgresql',
      connector_label: 'PostgreSQL',
      endpoint: 'branch-db',
      mode: 'federated',
      data_spaces: [RETAIL, OPERATIONS],
    }),
    row({
      id: 'src-crm',
      name: 'CRM',
      connector: 'sqlserver',
      connector_label: 'SQL Server',
      endpoint: 'crm-db',
      refresh_text: 'hằng ngày',
      last_refreshed_at: at(4, 15),
      data_spaces: [RETAIL],
    }),
  ];
}

function tablesFixture(): Record<string, SourceTable[]> {
  const t = (
    id: string,
    name: string,
    description: string,
    rows: number,
    cols: number,
  ): SourceTable => ({
    id,
    name,
    description,
    row_count: rows,
    column_count: cols,
    refreshed_at: at(10, 41),
    enabled: true,
  });
  return {
    'src-core': [
      t('tbl-ld-loans', 'LD_LOANS', 'Khoản vay', 1_284_562, 24),
      // An agent wrote this description; no person has approved it yet (BR-100).
      { ...t('tbl-cif', 'CIF_CUSTOMERS', 'Khách hàng', 612_408, 41), description_suggested: true },
      t('tbl-collateral', 'COLLATERAL', 'Tài sản bảo đảm', 402_115, 18),
    ],
    'src-gl': [t('tbl-gl-balances', 'GL_BALANCES', 'Số dư sổ cái theo ngày', 412_000, 12)],
    'src-card': [
      t('tbl-card-transactions', 'card_transactions', 'Giao dịch thẻ', 180_000, 18),
      t('tbl-card-statements', 'card_statements', 'Sao kê thẻ', 2_000_000, 22),
    ],
  };
}

const LD_LOANS_COLUMNS: ColumnProfile[] = [
  {
    name: 'loan_id',
    data_type: 'VARCHAR2(20)',
    null_ratio: 0,
    distinct: 'unique',
    histogram: null,
    histogram_note: 'duy nhất',
    note: 'Khoá chính',
    warn: false,
  },
  {
    name: 'customer_id',
    data_type: 'VARCHAR2(16)',
    null_ratio: 0,
    distinct: 612_408,
    histogram: null,
    histogram_note: 'duy nhất',
    note: 'Nối Khách hàng',
    warn: false,
  },
  {
    name: 'outstanding_amt',
    data_type: 'NUMBER(18,2)',
    null_ratio: 0,
    distinct: null,
    histogram: [0.17, 0.44, 0.78, 1, 0.67, 0.39, 0.22, 0.11, 0.06, 0.06],
    histogram_note: null,
    note: '0 – 48,2 tỷ · trung vị 412 triệu',
    warn: false,
  },
  {
    name: 'debt_group',
    data_type: 'NUMBER(1)',
    null_ratio: 0.002,
    distinct: 5,
    histogram: [0.89, 0.17, 0.11, 0.06, 0.06],
    histogram_note: null,
    note: 'Nhóm 1: 93% · nhóm 3–5: 2,1%',
    warn: false,
  },
  {
    name: 'due_date',
    data_type: 'DATE',
    null_ratio: 0,
    distinct: 3612,
    histogram: [0.17, 0.44, 0.78, 1, 0.67, 0.39, 0.22, 0.11, 0.06, 0.06],
    histogram_note: null,
    note: '2019 – 2041',
    warn: false,
  },
  {
    name: 'branch_code',
    data_type: 'VARCHAR2(6)',
    null_ratio: 0,
    distinct: 184,
    histogram: [0.89, 0.17, 0.11, 0.06, 0.06],
    histogram_note: null,
    note: '184 chi nhánh',
    warn: false,
  },
  {
    name: 'id_number',
    data_type: 'VARCHAR2(12)',
    null_ratio: 0.014,
    distinct: null,
    histogram: null,
    histogram_note: 'che',
    note: 'CCCD · đã che, không lập hồ sơ',
    warn: false,
  },
  {
    name: 'restructure_flag',
    data_type: 'CHAR(1)',
    null_ratio: 0.62,
    distinct: 2,
    histogram: null,
    histogram_note: null,
    note: '62% trống: nguồn chỉ ghi khi có cơ cấu',
    warn: true,
  },
];

function profileOf(table: SourceTable, source: SourceRow): TableProfile {
  const isLoans = table.id === 'tbl-ld-loans';
  return {
    id: table.id,
    name: table.name,
    table_ref: `${source.name}.${table.name}`,
    source: { id: source.id, name: source.name },
    row_count: table.row_count ?? 0,
    column_count: table.column_count ?? 0,
    refreshed_at: table.refreshed_at,
    profiled_text: 'Chủ nhật hằng tuần, 03:00',
    // Only LD_LOANS has a profile in the design; the other tables read as not profiled yet.
    columns: isLoans ? LD_LOANS_COLUMNS : [],
    review: isLoans
      ? {
          agent_name: 'Agent Chuẩn bị dữ liệu',
          remarks: [
            'Bảng khớp thực thể Khoản vay của mô hình ngữ nghĩa; 22/24 cột đã ánh xạ.',
            'restructure_flag trống 62% là bình thường; nên coi trống là “không cơ cấu”.',
            'id_number là dữ liệu cá nhân, đã che; không dùng làm khoá nối.',
          ],
          footnote: 'UC-04-02 · mẫu dữ liệu luôn đã che; hồ sơ không tính trên cột dữ liệu cá nhân',
        }
      : null,
  };
}

const DB_PREP = [
  'Tài khoản chỉ có quyền SELECT trên các schema cần dùng',
  'Mở cổng từ máy chủ Data Agent tới {host}:{port}',
  'Với chế độ nạp về liên tục: bật supplemental logging cho CDC',
];

function connectorsFixture(): Connector[] {
  const c = (
    code: string,
    name: string,
    category: Connector['category'],
    extra: Partial<Connector> = {},
  ): Connector => ({
    code,
    name,
    category,
    subtitle: null,
    connected_count: 0,
    badge: null,
    form: null,
    prep_notes: [],
    sample_sql: null,
    ...extra,
  });
  const db = (label: string, port: number): Partial<Connector> => ({
    form: { database_label: label, default_port: port },
    prep_notes: DB_PREP,
    sample_sql:
      'CREATE USER {user} IDENTIFIED BY ***;\nGRANT CREATE SESSION TO {user};\nGRANT SELECT ANY TABLE ON SCHEMA card TO {user};',
  });
  return [
    c('oracle', 'Oracle', 'database', db('Service name', 1521)),
    c('postgresql', 'PostgreSQL', 'database', db('Tên CSDL', 5432)),
    c('sqlserver', 'SQL Server', 'database', db('Tên CSDL', 1433)),
    c('mysql', 'MySQL', 'database', db('Tên CSDL', 3306)),
    c('snowflake', 'Snowflake', 'warehouse'),
    c('bigquery', 'BigQuery', 'warehouse'),
    c('databricks', 'Databricks', 'warehouse'),
    c('clickhouse', 'ClickHouse', 'warehouse', { badge: 'new', ...db('Tên CSDL', 8123) }),
    c('rest', 'REST API', 'app'),
    c('kafka', 'Kafka (CDC)', 'app'),
    c('csv', 'CSV / Excel', 'file', { badge: 'upload' }),
    c('sharepoint', 'SharePoint', 'document'),
    c('folder', 'Thư mục quét', 'document'),
    c('email', 'Hộp thư email', 'document'),
    c('recording', 'Ghi âm tổng đài', 'document'),
    c('custom', 'Connector tuỳ chỉnh', 'app', {
      subtitle: 'Bằng SDK hoặc MCP',
      badge: 'engineering',
    }),
  ];
}

const SECRET_REFS: SecretRef[] = [
  { ref: 'openbao://db/card-ro', label: 'Lưu trong kho bí mật · openbao://db/card-ro' },
  { ref: 'openbao://db/core-ro', label: 'Lưu trong kho bí mật · openbao://db/core-ro' },
  { ref: 'openbao://db/gl-ro', label: 'Lưu trong kho bí mật · openbao://db/gl-ro' },
];

function testResult(source: NewSource, passReadOnly: boolean): ConnectionTest {
  const { host, port, username } = source.config;
  const checks: ConnectionTest['checks'] = [
    { key: 'network', title: `Kết nối mạng tới ${host}:${port}`, ok: true, detail: '38 ms' },
    { key: 'login', title: `Đăng nhập bằng ${username}`, ok: true, detail: 'thành công' },
    {
      key: 'catalog',
      title: 'Đọc được danh mục bảng',
      ok: true,
      detail: '46 bảng trong schema CARD',
    },
    passReadOnly
      ? { key: 'read_only', title: 'Tài khoản không có quyền ghi', ok: true, detail: 'chỉ đọc' }
      : {
          key: 'read_only',
          title: 'Tài khoản không có quyền ghi',
          ok: false,
          detail: `${username} có quyền INSERT, UPDATE trên CARD.CARD_LIMITS`,
        },
    { key: 'version', title: 'Phiên bản và mã ký tự', ok: true, detail: 'Oracle 19c · AL32UTF8' },
  ];
  return {
    checked_at: new Date().toISOString(),
    checks,
    fix: passReadOnly
      ? null
      : {
          reason:
            'Data Agent chỉ kết nối bằng tài khoản không ghi được vào nguồn, để agent không bao giờ sửa dữ liệu gốc. Nhờ đội quản trị CSDL thu hồi quyền ghi rồi bấm Kiểm tra lại.',
          sql: `REVOKE INSERT, UPDATE ON CARD.CARD_LIMITS FROM ${username};`,
        },
    schema: 'CARD',
    table_count: 46,
    tables: [
      {
        name: 'card_statements',
        description: 'Sao kê thẻ theo kỳ',
        personal_data: null,
        estimated_rows: 41_000_000,
      },
      {
        name: 'card_accounts',
        description: 'Tài khoản thẻ',
        personal_data: 'Số thẻ · che',
        estimated_rows: 2_000_000,
      },
      {
        name: 'card_transactions',
        description: 'Giao dịch thẻ',
        personal_data: null,
        estimated_rows: 150_000_000,
      },
      {
        name: 'card_limits',
        description: 'Hạn mức thẻ',
        personal_data: null,
        estimated_rows: 2_000_000,
      },
      {
        name: 'card_products',
        description: 'Sản phẩm thẻ',
        personal_data: null,
        estimated_rows: 120,
      },
    ],
    scan_minutes: 4,
    initial_load_hours: 3,
  };
}

function jobsFixture(): IngestionJob[] {
  const repeat = <T>(value: T, n: number): T[] => Array.from({ length: n }, () => value);
  return [
    {
      id: 'job-ld-loans',
      table_name: 'ld_loans',
      source_name: 'Core banking',
      method: 'cdc',
      hours: repeat('ok', 24),
      lag_seconds: 12,
      late: false,
      rows_today: 1_280_000,
      status: 'running',
      job_status: 'active',
      status_reason: null,
    },
    {
      id: 'job-gl-balances',
      table_name: 'gl_balances',
      source_name: 'Sổ cái GL',
      method: 'schedule',
      hours: [...repeat<'ok'>('ok', 23), 'none'],
      lag_seconds: null,
      late: false,
      rows_today: 412_000,
      status: 'on_time',
      job_status: 'active',
      status_reason: null,
    },
    {
      id: 'job-card-transactions',
      table_name: 'card_transactions',
      source_name: 'Thẻ tín dụng',
      method: 'incremental',
      hours: [...repeat<'ok'>('ok', 16), ...repeat<'none'>('none', 8)],
      lag_seconds: 6 * 3600,
      late: true,
      rows_today: 0,
      status: 'paused',
      job_status: 'schema_drift',
      status_reason: 'cấu trúc đổi',
    },
    {
      id: 'job-retail-sales',
      table_name: 'retail_sales',
      source_name: 'DWH bán lẻ',
      method: 'schedule',
      hours: [...repeat<'ok'>('ok', 8), ...repeat<'error'>('error', 16)],
      lag_seconds: 8 * 3600,
      late: true,
      rows_today: 0,
      status: 'error',
      job_status: 'failing',
      status_reason: 'đăng nhập',
    },
    {
      id: 'job-txn-events',
      table_name: 'txn_events',
      source_name: 'Sự kiện giao dịch',
      method: 'continuous',
      hours: repeat('ok', 24),
      lag_seconds: 3,
      late: false,
      rows_today: 9_400_000,
      status: 'running',
      job_status: 'active',
      status_reason: null,
    },
    {
      id: 'job-branch-targets',
      table_name: 'branch_targets',
      source_name: 'Tải tệp',
      method: 'new_files',
      hours: [...repeat<'none'>('none', 10), 'ok', ...repeat<'none'>('none', 13)],
      lag_seconds: null,
      late: false,
      rows_today: 184,
      status: 'on_time',
      job_status: 'active',
      status_reason: null,
    },
  ];
}

function uploadAnalysis(fileName: string): UploadAnalysis {
  const stem = fileName
    .replace(/\.[^.]+$/, '')
    .replace(/_Q\d$/i, '')
    .toLowerCase();
  const columns: UploadColumn[] = [
    {
      header: 'Mã CN',
      name: 'branch_code',
      type: 'string',
      unit: null,
      example: 'HPG01, QNH02',
      personal: false,
      issue: null,
    },
    {
      header: 'Tên chi nhánh',
      name: 'branch_name',
      type: 'string',
      unit: null,
      example: 'Hải Phòng',
      personal: false,
      issue: null,
    },
    {
      header: 'Chỉ tiêu dư nợ (tỷ)',
      name: 'loan_target',
      type: 'number',
      unit: 'tỷ đồng',
      example: '1.250,5',
      personal: false,
      issue: null,
    },
    {
      header: 'Chỉ tiêu nợ xấu (%)',
      name: 'npl_target',
      type: 'percent',
      unit: '%',
      example: '1,8%',
      personal: false,
      issue: null,
    },
    {
      header: 'Ngày hiệu lực',
      name: 'effective_date',
      type: 'date',
      unit: null,
      example: '01/10/2026',
      personal: false,
      issue: '3 dòng sai',
    },
    {
      header: 'GĐ chi nhánh',
      name: 'manager_name',
      type: 'string',
      unit: null,
      example: 'Nguyễn V… (đã che)',
      personal: true,
      issue: null,
    },
  ];
  return {
    id: `upload-${Math.random().toString(36).slice(2, 8)}`,
    file_name: fileName,
    sheet: 'Chỉ tiêu',
    row_count: 184,
    header_row: 3,
    columns,
    issue_note:
      '3 dòng có ngày dạng “1/10/26”: agent đọc là 01/10/2026. Bấm vào dòng vàng để xem và sửa từng ô.',
    target: {
      table: `upload.${stem}`,
      is_new: true,
      data_space_name: 'Kinh doanh bán lẻ',
      on_reupload: 'Thay toàn bộ, giữ bản cũ 30 ngày',
      expires: null,
    },
  };
}

function collectionsFixture(): Collection[] {
  const c = (
    id: string,
    name: string,
    icon: Collection['icon'],
    content: string,
    extraction: string,
    status: Collection['status'],
  ): Collection => ({
    id,
    name,
    icon,
    content_text: content,
    extraction_text: extraction,
    status,
    archived: status === null,
  });
  return [
    c(
      'col-credit-files',
      'Hồ sơ tín dụng',
      'file',
      'PDF scan, ảnh · 18.400 tệp',
      '14 trường · 96% đã trích · liên kết khoản vay',
      { tone: 'success', text: 'Mới 06:00' },
    ),
    c(
      'col-contracts',
      'Hợp đồng & phụ lục',
      'file',
      'PDF, Word · 6.210 tệp',
      '22 trường · 91% · liên kết khách hàng',
      { tone: 'success', text: 'Mới 05:40' },
    ),
    c(
      'col-regulation',
      'Văn bản pháp quy',
      'file',
      'PDF, HTML · 412 văn bản',
      'điều khoản · hiệu lực · liên kết chỉ số',
      { tone: 'success', text: 'Mới 08:12' },
    ),
    c(
      'col-complaints',
      'Email khiếu nại',
      'mail',
      'Email, tệp đính kèm · 12.900 thư',
      'phân loại · cảm xúc · liên kết khách hàng',
      { tone: 'warning', text: '2 lô chờ duyệt PII' },
    ),
    c(
      'col-calls',
      'Ghi âm tổng đài',
      'phone',
      'Âm thanh → văn bản · 3.100 giờ',
      'ý định · cam kết trả nợ · liên kết khoản vay',
      { tone: 'info', text: 'Đang nạp 312' },
    ),
    c(
      'col-collateral',
      'Ảnh tài sản bảo đảm',
      'file',
      'Ảnh, biên bản · 7.300 ảnh',
      'loại TS · địa chỉ · liên kết hợp đồng',
      { tone: 'error', text: '4 lỗi nhận dạng' },
    ),
    c(
      'col-committee',
      'Biên bản hội đồng tín dụng',
      'file',
      'Word, PDF · 840 tệp',
      'quyết định · điều kiện · liên kết khoản vay',
      { tone: 'success', text: 'Mới hôm qua' },
    ),
    c(
      'col-old-reports',
      'Báo cáo nội bộ cũ',
      'file',
      'PDF, Excel · 3.900 tệp',
      'bảng · số liệu · —',
      null,
    ),
    c(
      'col-product-docs',
      'Tài liệu sản phẩm',
      'file',
      'Wiki, PDF · 650 trang',
      'điều kiện sản phẩm · liên kết sản phẩm',
      { tone: 'success', text: 'Mới 02/10' },
    ),
  ];
}

const STEP_NAMES = [
  'Định danh',
  'Trích xuất',
  'Chuẩn hoá',
  'Lọc',
  'Dữ liệu cá nhân',
  'Chia đoạn',
  'Metadata',
  'Kiểm tra',
];

function steps(done: number, tail: StepState[] = []): StepState[] {
  const list: StepState[] = [...Array.from({ length: done }, () => 'done' as const), ...tail];
  while (list.length < 8) list.push('todo');
  return list;
}

function documentsFixture(): Record<string, DocumentDetail[]> {
  const doc = (d: CollectionDocument, detail: Partial<DocumentDetail> = {}): DocumentDetail => ({
    origin_text: 'Đồng bộ từ SharePoint “Pháp chế/Tín dụng”',
    processing: d.steps.map((state, i) => ({
      state:
        state === 'done'
          ? 'done'
          : state === 'warn'
            ? 'pendingApproval'
            : state === 'error'
              ? 'error'
              : 'waiting',
      title: STEP_NAMES[i],
      detail:
        state === 'done'
          ? 'xong'
          : state === 'warn'
            ? 'chờ người xem lại'
            : state === 'error'
              ? 'lỗi'
              : 'chưa chạy',
      duration: null,
    })),
    excerpt: null,
    effective_text: null,
    impact_text: null,
    ...d,
    ...detail,
  });
  return {
    'col-regulation': [
      doc(
        {
          id: 'doc-tt31',
          title: 'TT 31/2024/TT-NHNN · phân loại nợ',
          type_text: 'PDF · 48 trang',
          steps: steps(8),
          validity: { text: 'Đang hiệu lực', warn: false },
          status: { tone: 'success', text: 'Sẵn sàng' },
        },
        {
          origin_text: 'Nạp tự động từ cổng văn bản · 08:12 hôm nay',
          processing: [
            {
              state: 'done',
              title: 'Đọc và nhận dạng',
              detail: '32 trang · độ tin 0,98',
              duration: '0:41',
            },
            {
              state: 'done',
              title: 'Trích điều khoản',
              detail: '14 điều khoản mới hoặc sửa',
              duration: '1:02',
            },
            {
              state: 'done',
              title: 'Liên kết chỉ số',
              detail: 'NPL_RATIO, COST_OF_RISK',
              duration: '0:12',
            },
            {
              state: 'pendingApproval',
              title: 'Đề xuất NPL_RATIO v5',
              detail: 'Chờ chủ sở hữu chỉ số',
              duration: null,
            },
          ],
          excerpt: {
            label: 'Điều 10, khoản 2 · sửa đổi',
            text: '“Khoản nợ được cơ cấu lại thời hạn trả nợ lần thứ hai được phân loại tối thiểu vào nhóm 3…”',
          },
          effective_text: '01/01/2027 · thay thế bản 2024 một phần',
          impact_text: '1 chỉ số · 4 báo cáo · 3 agent',
        },
      ),
      doc({
        id: 'doc-qd1120',
        title: 'QĐ 1120/2023 · quy trình tín dụng bán lẻ',
        type_text: 'Word · 22 trang',
        steps: steps(8),
        validity: { text: 'Bị thay thế 01/09', warn: true },
        status: { tone: 'idle', text: 'Sẵn sàng · không dùng trả lời hiện tại' },
      }),
      doc({
        id: 'doc-hdtd',
        title: 'Biên bản họp HĐTD 05/10',
        type_text: 'PDF scan · 6 trang',
        steps: steps(3, ['warn']),
        validity: null,
        status: { tone: 'warning', text: 'Chờ xem lại · OCR kém trang 4' },
      }),
      doc({
        id: 'doc-contract',
        title: 'Hợp đồng mẫu vay tiêu dùng',
        type_text: 'PDF · 12 trang',
        steps: steps(5),
        validity: { text: 'Đang hiệu lực', warn: false },
        status: { tone: 'info', text: 'Đang xử lý · bước 5' },
      }),
      doc({
        id: 'doc-email',
        title: 'Email trao đổi pháp chế 02/10',
        type_text: 'Email · 3 thư',
        steps: steps(4, ['error', 'error']),
        validity: null,
        status: { tone: 'error', text: 'Lỗi · không đọc được tệp đính kèm' },
      }),
    ],
  };
}

const COLLECTION_DETAIL: Record<string, Omit<CollectionDetail, keyof Collection>> = {
  'col-regulation': {
    document_count: 412,
    sync_text: 'đồng bộ từ SharePoint “Pháp chế/Tín dụng” mỗi giờ',
    data_space_name: 'Rủi ro tín dụng',
    pages_pending_review: 23,
  },
};

/* ─── Lệch cấu trúc, Job nạp · Thiết lập, Bản ghi lỗi (UC-04-03, -06, -07) ─ */

const CARD_DRIFT_ID = 'drift-card-0810';

function sourceDriftFixture(): SourceDrift {
  return {
    id: CARD_DRIFT_ID,
    source_id: 'src-card',
    source_name: 'Thẻ tín dụng',
    job_id: 'job-card-transactions',
    table_name: 'card_transactions',
    title: 'Thẻ tín dụng đổi cấu trúc',
    status: 'pending',
    detected_text: '08:00 hôm nay khi quét',
    job_paused: true,
    held_records: 1402,
    changes: [
      {
        column: 'merchant_category',
        before: null,
        after: 'VARCHAR2(8)',
        kind: 'add_column',
        note: null,
      },
      {
        column: 'amount',
        before: 'NUMBER(15,2)',
        after: 'NUMBER(18,2)',
        kind: 'widen_type',
        note: 'an toàn',
      },
      {
        column: 'channel_code',
        before: 'CHAR(2)',
        after: 'VARCHAR2(10)',
        kind: 'change_type',
        note: '2 chỉ số dùng cột này',
      },
    ],
    impact_by: { name: 'Agent Chất lượng dữ liệu', at_text: '08:02' },
    impact: [
      {
        object: 'CARD_CHANNEL_MIX',
        kind_label: 'Chỉ số',
        effect: 'Giá trị kênh mới “QR_DYN” chưa có trong nhóm kênh',
      },
      {
        object: 'Báo cáo thẻ tháng',
        kind_label: 'Báo cáo',
        effect: 'Dùng CARD_CHANNEL_MIX; kỳ tới sẽ thiếu nhóm mới',
      },
      {
        object: 'Agent Giám sát rủi ro',
        kind_label: 'Agent',
        effect: 'Theo dõi “Dư nợ thẻ” không bị ảnh hưởng',
      },
    ],
    proposal:
      'Chấp nhận cả ba thay đổi. Ánh xạ channel_code “QR_DYN” vào nhóm kênh “QR” của CARD_CHANNEL_MIX, rồi nạp lại 1.402 bản ghi đang giữ.',
    reviewers_text:
      'Trần Quốc An · chủ sở hữu bảng. Đổi kiểu cột mà chỉ số đang dùng cần thêm người phụ trách chỉ số: Phạm Đức Long.',
    if_rejected_text:
      'Job giữ cấu trúc cũ, cột mới bị bỏ qua; bản ghi có channel_code dài hơn 2 ký tự vào hàng bản ghi lỗi.',
    approvals_required: 2,
    approvals: [],
  };
}

const driftWire = (value: SourceDrift) => ({
  id: value.id,
  source_id: value.source_id,
  created_at: '2026-10-13T08:00:00+07:00',
  resolution:
    value.status === 'accepted' ? 'approved_new' : value.status === 'rejected' ? 'reverted' : null,
  action: value.job_paused ? 'quarantine' : 'none',
  signals: { table: value.table_name, changes: value.changes },
  display: value,
});

function errorGroupsFixture(): ErrorRecordGroup[] {
  return [
    {
      id: 'err-channel-code',
      cause: 'channel_code dài hơn 2 ký tự',
      job_id: 'job-card-transactions',
      table_name: 'card_transactions',
      count: 1399,
      retention_days: 30,
      batch_at: new Date(2026, 9, 8, 8, 0).toISOString(),
      target_table: 'raw.card_transactions',
    },
    {
      id: 'err-customer-id',
      cause: 'Thiếu customer_id',
      job_id: 'job-card-transactions',
      table_name: 'card_transactions',
      count: 3,
      retention_days: 30,
      batch_at: new Date(2026, 9, 8, 7, 45).toISOString(),
      target_table: 'raw.card_transactions',
    },
    {
      id: 'err-date-range',
      cause: 'Ngày ngoài khoảng hợp lệ',
      job_id: 'job-branch-targets',
      table_name: 'branch_targets',
      count: 2,
      retention_days: 30,
      batch_at: new Date(2026, 9, 8, 6, 0).toISOString(),
      target_table: 'raw.branch_targets',
    },
  ];
}

function jobCandidatesFixture(): JobCandidate[] {
  return [
    {
      dataset_id: 'tbl-card-transactions',
      source_id: 'src-card',
      source_object: 'dbo.card_transactions',
      table_name: 'card_transactions',
      source_name: 'Thẻ tín dụng',
      cursor_columns: [
        {
          name: 'updated_at',
          data_type: 'TIMESTAMP',
          hint: 'Agent gợi ý: cột này luôn được cập nhật khi dòng đổi',
        },
        { name: 'txn_time', data_type: 'TIMESTAMP', hint: null },
        { name: 'txn_id', data_type: 'VARCHAR2(16)', hint: null },
      ],
      cursor_value: '2026-10-08 10:00:00',
      suggested_method: 'incremental',
      target_text: 'raw.card_transactions · ghi thêm theo phân vùng ngày',
      estimate: {
        rows_per_run: '~180.000 dòng',
        duration: '~2 phút',
        source_load: 'thấp · dùng chỉ mục updated_at',
      },
    },
    {
      dataset_id: 'tbl-card-statements',
      source_id: 'src-card',
      source_object: 'dbo.card_statements',
      table_name: 'card_statements',
      source_name: 'Thẻ tín dụng',
      cursor_columns: [{ name: 'stmt_date', data_type: 'DATE', hint: null }],
      cursor_value: '2026-09-30',
      suggested_method: 'schedule',
      target_text: 'raw.card_statements · thay theo kỳ sao kê',
      estimate: { rows_per_run: '~2 triệu dòng', duration: '~9 phút', source_load: 'vừa' },
    },
  ];
}

/* ─── Khám phá bảng (UC-04-02, UC-06-02) ───────────────────────────────── */

const LD_LOANS_PREVIEW_COLUMNS: TablePreview['columns'] = [
  { name: 'loan_id', type_label: 'text', numeric: false, masked: false },
  { name: 'customer_id', type_label: 'text · che', numeric: false, masked: true },
  { name: 'region', type_label: 'text', numeric: false, masked: false },
  { name: 'product', type_label: 'text', numeric: false, masked: false },
  { name: 'balance', type_label: 'số', numeric: true, masked: false },
  { name: 'debt_group', type_label: 'số', numeric: true, masked: false },
  { name: 'overdue_days', type_label: 'số', numeric: true, masked: false },
  { name: 'settle_date', type_label: 'ngày', numeric: false, masked: false },
];

const LD_LOANS_ROWS: CellValue[][] = [
  ['LD2409-0187', '••••4821', 'DH Bắc Bộ', 'Tiêu dùng', 1_250_000_000, 3, 96, null],
  ['LD2409-0190', '••••7712', 'DH Bắc Bộ', 'Tiêu dùng', 480_000_000, 3, 104, null],
  ['LD2311-0456', '••••3390', 'DH Bắc Bộ', 'Tiêu dùng', 620_000_000, 3, 121, '2026-10-01'],
  ['LD2402-1190', '••••1180', 'DH Bắc Bộ', 'Thẻ', 95_000_000, 4, 188, null],
  ['LD2402-1190', '••••1180', 'DH Bắc Bộ', 'Thẻ', 95_000_000, 4, 188, null],
  ['LD2406-0071', '••••5504', 'DH Bắc Bộ', 'Tiêu dùng', 310_000_000, 3, 92, null],
  ['LD2405-0333', '••••6021', 'Nam Bộ', 'Mua nhà', 2_400_000_000, 1, 0, null],
  ['LD2408-0912', '••••2287', 'Nam Bộ', 'Tiêu dùng', 150_000_000, 2, 35, null],
  ['LD2401-0450', '••••9930', 'Trung Bộ', 'Kinh doanh', 3_100_000_000, 1, 0, '2026-09-15'],
  ['LD2407-0118', '••••4410', 'Trung Bộ', 'Thẻ', 42_000_000, 5, 402, null],
];

const OVERDUE_HISTOGRAM = [70, 12, 8, 6, 10, 14, 9, 5, 3, 2].map((h, i) => ({
  height: h / 70,
  flagged: i === 1 || i === 4 || i === 5,
}));

function matches(row: CellValue[], filter: ExploreFilter): boolean {
  const index = LD_LOANS_PREVIEW_COLUMNS.findIndex((c) => c.name === filter.column);
  if (index < 0) return false;
  const cell = row[index];
  if (filter.op === 'eq') return String(cell ?? '') === filter.value;
  const n = Number(filter.value);
  if (typeof cell !== 'number' || Number.isNaN(n)) return false;
  return filter.op === 'gte' ? cell >= n : cell <= n;
}

function previewOf(table: SourceTable, sourceName: string, filters: ExploreFilter[]): TablePreview {
  const rows = LD_LOANS_ROWS.filter((r) => filters.every((f) => matches(r, f)));
  const seen = new Map<string, number>();
  const duplicates: number[] = [];
  let firstPair: [number, number] | null = null;
  rows.forEach((r, i) => {
    const key = JSON.stringify(r);
    const earlier = seen.get(key);
    if (earlier === undefined) seen.set(key, i);
    else {
      duplicates.push(i);
      firstPair ??= [earlier, i];
    }
  });
  const pair = firstPair as [number, number] | null;
  return {
    id: table.id,
    name: table.name.toLowerCase(),
    source_name: sourceName,
    row_count: table.row_count ?? 0,
    matched_rows: filters.length === 0 ? (table.row_count ?? 0) : rows.length,
    row_count_capped: false,
    matched_capped: filters.length > 0 && rows.length >= 50,
    snapshot_text: 'snapshot 30/09 v3',
    columns: LD_LOANS_PREVIEW_COLUMNS,
    rows,
    duplicate_rows: duplicates,
    quality: pair
      ? {
          agent_name: 'Agent Chất lượng dữ liệu',
          text: `dòng ${pair[1] + 1} trùng hoàn toàn với dòng ${pair[0] + 1} (${duplicates.length} bản ghi trùng trong bộ lọc này).`,
        }
      : null,
  };
}

function columnStatsOf(name: string): ColumnStats | null {
  const index = LD_LOANS_PREVIEW_COLUMNS.findIndex((c) => c.name === name);
  if (index < 0) return null;
  const column = LD_LOANS_PREVIEW_COLUMNS[index];
  if (name === 'overdue_days')
    return {
      name,
      type_label: 'số nguyên',
      null_ratio: 0,
      distinct: 1204,
      min: '0',
      max: '1.462',
      median: '0',
      histogram: OVERDUE_HISTOGRAM,
      buckets_text: '0 · 30 · 60 · 90 · 120 · 180+ ngày',
    };
  const values = LD_LOANS_ROWS.map((r) => r[index]);
  const present = values.filter((v): v is string | number => v !== null);
  const sorted = [...present].sort((a, b) =>
    typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b)),
  );
  const text = (v: string | number | undefined) =>
    v === undefined ? '—' : typeof v === 'number' ? v.toLocaleString('vi-VN') : v;
  return {
    name,
    type_label: column.numeric ? 'số' : column.type_label,
    null_ratio: (values.length - present.length) / values.length,
    distinct: new Set(present.map(String)).size,
    min: text(sorted[0]),
    max: text(sorted[sorted.length - 1]),
    median: text(sorted[Math.floor(sorted.length / 2)]),
    histogram: [],
    buckets_text: '',
  };
}

/* ─── Kết nối API (REST connector) ─────────────────────────────────────── */

const API_SECRET_REFS: SecretRef[] = [
  { ref: 'openbao://api/card-client', label: 'Lưu trong kho bí mật · openbao://api/card-client' },
  { ref: 'openbao://api/sbv-fx', label: 'Lưu trong kho bí mật · openbao://api/sbv-fx' },
];

const CARD_API_MAPPING: ApiFieldMapping[] = [
  { path: 'data[].card_id', column: 'card_id', type: 'text', note: 'Khoá chính' },
  {
    path: 'data[].loan_ref',
    column: 'loan_id',
    type: 'text',
    note: 'Liên kết Core banking · khớp 97,8%',
  },
  {
    path: 'data[].stmt_date',
    column: 'statement_date',
    type: 'date',
    note: 'Dùng làm mốc thời điểm',
  },
  { path: 'data[].overdue_days', column: 'overdue_days', type: 'number', note: 'Đặt quy tắc ≥ 0' },
];

const CARD_API_BODY = `{ "data": [ { "card_id": "C-55102",
    "loan_ref": "LD2402-1190",
    "stmt_date": "2026-09-30",
    "min_due": 1250000,
    "overdue_days": 188 } ],
  "next_page": 2 }`;

function apiConfigsFixture(): Record<string, ApiSourceConfig> {
  return {
    'src-card': {
      source_id: 'src-card',
      name: 'Nguồn thẻ tín dụng',
      request: {
        url: 'https://card-api.noibo/v2/statements',
        query: 'updated_since={{last_run}}&page={{page}}',
        headers: [{ name: 'X-Branch-Scope', value: 'retail' }],
        auth: 'oauth2_client',
        secret_ref: 'openbao://api/card-client',
        pagination: 'page',
        max_pages: 200,
        schedule: 'every_2h',
        rate_limit_per_second: 10,
        retries: 3,
      },
      mapping: CARD_API_MAPPING,
      health: {
        last_run_text: '08/10 08:00 · 1.204 bản ghi',
        latency_ms: 380,
        errors_7d_text: '2 lần 429 · đã tự thử lại',
        gap: {
          text: '6 ngày 24–29/09 (nguồn báo bảo trì)',
          from: '2026-09-24',
          to: '2026-09-29',
          label: '24–29/09',
        },
      },
    },
  };
}

export function createSourcesHandlers() {
  let sources = sourceRowsFixture();
  const tables = tablesFixture();
  const configs: Record<string, NewSource> = {};
  const tests: Record<string, number> = {};
  const passed: Record<string, boolean> = {};
  // What the last connection test found, which the structure scan turns into the source's tables.
  const found: Record<string, ReturnType<typeof testResult>['tables']> = {};
  // Personal-data columns of the scanned tables, by dataset id (catalog.column_meta.pii_label).
  const scannedPii: Record<
    string,
    { id: string; name: string; pii_label: string; pii_confirmed: boolean }[]
  > = {};
  let jobs = jobsFixture();
  const uploads: Record<string, UploadAnalysis> = {};
  const collections = collectionsFixture();
  const collectionEdits: Record<string, Record<string, unknown>> = {};
  const collectionView = (c: Collection) => ({
    id: c.id,
    code: c.id,
    name: c.name,
    purpose: `Tra cứu ${c.name.toLowerCase()}`,
    media_kinds: c.icon === 'mail' ? ['email'] : c.icon === 'phone' ? ['audio'] : ['pdf', 'docx'],
    status: c.archived ? 'archived' : 'active',
    extraction_schema_id: null,
    pii_policy: 'mask',
    embed_model: 'bge-m3',
    qdrant_collection: c.id,
    retention_days: null,
    ingest_profile: {},
    data_space_id: 'ds-rui-ro-tin-dung',
    created_at: '2026-09-01T09:00:00+07:00',
    updated_at: '2026-10-01T09:00:00+07:00',
    ...collectionEdits[c.id],
  });
  const documents = documentsFixture();
  const connectors = connectorsFixture();
  let drift = sourceDriftFixture();
  let errorGroups = errorGroupsFixture();
  const candidates = jobCandidatesFixture();
  const apiConfigs = apiConfigsFixture();

  const findTable = (id: string) => {
    for (const [sourceId, list] of Object.entries(tables)) {
      const table = list.find((t) => t.id === id);
      if (table) return { table, source: sources.find((s) => s.id === sourceId)! };
    }
    return null;
  };

  return [
    http.get('*/v1/sources', () => page(sources)),
    http.get('*/v1/sources/:id', ({ params }) => {
      const source = sources.find((s) => s.id === params.id);
      return source
        ? HttpResponse.json(source)
        : problem(404, 'not_found', 'Không tìm thấy nguồn.');
    }),
    // A source's tables are its datasets (A2 has no GET /v1/sources/{id}); without source_id the
    // dataset list of handlers.ts answers.
    http.get('*/v1/datasets', ({ request }) => {
      const sourceId = new URL(request.url).searchParams.get('source_id');
      if (!sourceId) return undefined;
      return page(
        (tables[sourceId] ?? []).map((t) => ({
          ...t,
          source_id: sourceId,
          schema_name: 'dbo',
          table_name: t.name,
          display_name: null,
          row_estimate: t.row_count,
        })),
      );
    }),
    http.post('*/v1/sources', async ({ request }) => {
      const raw = (await request.json()) as NewSource & {
        api?: { request: ApiRequest; mapping: ApiFieldMapping[] };
      };
      if (raw.api) {
        if (!raw.name?.trim() || !raw.api.request.url.startsWith('https://'))
          return problem(422, 'validation_failed', 'Cần tên và URL https.');
        const id = `src-api-${Object.keys(apiConfigs).length + 1}`;
        const created = row({
          id,
          name: raw.name,
          connector: 'rest',
          connector_label: 'API',
          endpoint: new URL(raw.api.request.url).host,
          status: 'testing',
          status_label: 'Đang chạy lần đầu',
          refresh_text: { hourly: 'mỗi giờ', every_2h: '2 giờ', daily: 'hằng ngày' }[
            raw.api.request.schedule
          ],
        });
        apiConfigs[id] = {
          source_id: id,
          name: raw.name,
          request: raw.api.request,
          mapping: raw.api.mapping,
          health: null,
        };
        sources = [created, ...sources];
        return HttpResponse.json(created, { status: 201 });
      }
      const created_ = raw as unknown as {
        name: string;
        kind: string;
        mode: SourceRow['mode'];
        host: string | null;
        port: number | null;
        database_name: string | null;
        credentials: { secret_ref?: string; username?: string; password?: string } | null;
      };
      if (!created_.name?.trim() || !created_.host?.trim())
        return problem(422, 'validation_failed', 'Cần tên và máy chủ.');
      // The connector the form used, from the source kind it was sent as.
      const code =
        { rest_api: 'rest', kafka_cdc: 'kafka', file: 'folder', other: 'custom' }[created_.kind] ??
        created_.kind;
      const body: NewSource = {
        name: created_.name,
        connector: code,
        mode: created_.mode,
        config: {
          host: created_.host,
          port: created_.port ?? 0,
          database: created_.database_name ?? '',
          username: created_.credentials?.username ?? 'agent_ro',
          password: created_.credentials?.password ?? '',
        },
      };
      const connector = connectors.find((c) => c.code === body.connector);
      const id = `src-new-${Object.keys(configs).length + 1}`;
      const created = row({
        id,
        name: body.name,
        connector: body.connector,
        connector_label: connector?.name ?? body.connector,
        endpoint: body.config.host,
        mode: body.mode,
        status: 'draft',
        status_label: 'Bản nháp',
        last_checked_at: null,
        refresh_text: body.mode === 'ingest' ? 'CDC' : null,
      });
      configs[id] = body;
      sources = [created, ...sources];
      return HttpResponse.json(created, { status: 201 });
    }),
    http.patch('*/v1/sources/:id', async ({ params, request }) => {
      const source = sources.find((s) => s.id === params.id);
      if (!source) return problem(404, 'not_found', 'Không tìm thấy nguồn.');
      // Settings, pause and archive land; the connect flow's host and account stay as first set.
      const body = (await request.json()) as Record<string, unknown>;
      for (const key of [
        'name',
        'status',
        'authority_level',
        'freshness_sla',
        'query_timeout_s',
        'max_concurrency',
      ]) {
        if (body[key] !== undefined) Object.assign(source, { [key]: body[key] });
      }
      return HttpResponse.json(source);
    }),
    // The structure scan before activation finishes at once here.
    http.post('*/v1/sources/:id/scans', ({ params }) => {
      const id = String(params.id);
      if (!sources.some((s) => s.id === id))
        return problem(404, 'not_found', 'Không tìm thấy nguồn.');
      tables[id] = (found[id] ?? []).map((t, i) => {
        const datasetId = `${id}-t${i}`;
        if (t.personal_data)
          scannedPii[datasetId] = [
            {
              id: `${datasetId}-c0`,
              name: 'so_the',
              pii_label: 'account_no',
              pii_confirmed: false,
            },
          ];
        return {
          id: datasetId,
          name: t.name,
          description: t.description,
          row_count: t.estimated_rows,
          column_count: null,
          refreshed_at: null,
          enabled: true,
        };
      });
      return HttpResponse.json(
        { id: `scan-${id}`, status: 'running', poll_after_ms: 0 },
        { status: 202 },
      );
    }),
    http.get('*/v1/scan-runs/:id', ({ params }) => {
      const id = String(params.id);
      const sourceId = id.replace(/^scan-/, '');
      const count = tables[sourceId]?.length ?? 0;
      return HttpResponse.json({
        id,
        source_id: sourceId,
        kind: 'schema',
        trigger: 'manual',
        workflow_id: null,
        status: 'succeeded',
        tables_total: count,
        tables_scanned: count,
        tables_skipped: [],
        resume_from: null,
        started_at: new Date().toISOString(),
        finished_at: new Date().toISOString(),
        created_at: new Date().toISOString(),
      });
    }),
    // A scanned table's detail: only its personal-data columns matter to the connect flow.
    http.get('*/v1/datasets/:id', ({ params }) => {
      const columns = scannedPii[String(params.id)];
      if (columns === undefined) return undefined;
      return HttpResponse.json({ id: String(params.id), columns });
    }),
    http.patch('*/v1/datasets/:id', async ({ params, request }) => {
      const columns = scannedPii[String(params.id)];
      if (columns === undefined) return undefined;
      const body = (await request.json()) as {
        columns?: { id: string; pii_confirmed?: boolean }[];
      };
      for (const patch of body.columns ?? []) {
        const column = columns.find((c) => c.id === patch.id);
        if (column && patch.pii_confirmed) column.pii_confirmed = true;
      }
      return HttpResponse.json({ id: String(params.id), columns });
    }),
    http.post('*/v1/sources/:action', async ({ params, request }) => {
      const [id, verb] = String(params.action).split(':');
      const source = sources.find((s) => s.id === id);
      if (!source) return problem(404, 'not_found', 'Không tìm thấy nguồn.');
      if (verb === 'test') {
        const config = configs[id] ?? {
          name: source.name,
          connector: source.connector,
          mode: source.mode,
          config: {
            host: source.endpoint,
            port: 1521,
            database: '',
            username: 'agent_ro',
            password: '',
          },
        };
        tests[id] = (tests[id] ?? 0) + 1;
        const result = testResult(config, tests[id] > 1 || !configs[id]);
        passed[id] = result.checks.every((c) => c.ok);
        found[id] = result.tables;
        return HttpResponse.json(result);
      }
      if (verb === 'activate') {
        if (!passed[id])
          return problem(409, 'invalid_state', 'Tài khoản còn quyền ghi: không lưu được kết nối.');
        const body = (await request.json()) as ActivateSource;
        if (!body.tables?.length)
          return problem(422, 'validation_failed', 'Chọn ít nhất một bảng.');
        tables[id] = body.tables.map((t, i) => ({
          id: `${id}-t${i}`,
          name: t.name.toUpperCase(),
          description: null,
          row_count: null,
          column_count: null,
          refreshed_at: null,
          enabled: true,
        }));
        const activated: SourceRow = {
          ...source,
          status: 'testing',
          status_label: 'Đang quét cấu trúc',
          last_checked_at: new Date().toISOString(),
        };
        sources = sources.map((s) => (s.id === id ? activated : s));
        return HttpResponse.json(activated);
      }
      return problem(404, 'not_found', 'Không có thao tác này.');
    }),
    http.get('*/v1/sources/:id/api-config', ({ params }) => {
      const config = apiConfigs[String(params.id)];
      return config
        ? HttpResponse.json(config)
        : problem(404, 'not_found', 'Nguồn này không phải nguồn REST API.');
    }),
    http.put('*/v1/sources/:id/api-config', async ({ params, request }) => {
      const config = apiConfigs[String(params.id)];
      if (!config) return problem(404, 'not_found', 'Nguồn này không phải nguồn REST API.');
      const body = (await request.json()) as { request: ApiRequest; mapping: ApiFieldMapping[] };
      if (!body.request?.url?.startsWith('https://'))
        return problem(422, 'validation_failed', 'URL phải bắt đầu bằng https://.');
      apiConfigs[config.source_id] = { ...config, ...body };
      return HttpResponse.json(apiConfigs[config.source_id]);
    }),
    http.post('*/v1/connectors/rest\\:try', async ({ request }) => {
      const { request: req } = (await request.json()) as { request: ApiRequest };
      if (!req?.url?.startsWith('https://'))
        return problem(422, 'validation_failed', 'URL phải bắt đầu bằng https://.');
      if (!req.secret_ref)
        return problem(422, 'validation_failed', 'Chọn thông tin xác thực trong kho bí mật.');
      return HttpResponse.json({
        status: 200,
        duration_ms: 412,
        body: CARD_API_BODY,
        mapping: CARD_API_MAPPING,
      });
    }),

    http.get('*/v1/datasets/:id', ({ params }) => {
      const found = findTable(String(params.id));
      if (!found) return problem(404, 'not_found', 'Không tìm thấy bảng.');
      const profile = profileOf(found.table, found.source);
      const candidateColumns =
        found.table.id === 'tbl-card-transactions'
          ? [
              { name: 'updated_at', data_type: 'TIMESTAMP', normalized_type: 'timestamp' },
              { name: 'txn_time', data_type: 'TIMESTAMP', normalized_type: 'timestamp' },
              { name: 'txn_id', data_type: 'VARCHAR2(16)', normalized_type: 'text' },
            ]
          : found.table.id === 'tbl-card-statements'
            ? []
            : profile.columns.map((column) => ({
                ...column,
                normalized_type: 'string',
              }));
      return HttpResponse.json({
        id: found.table.id,
        source_id: found.source.id,
        data_space_id: found.source.data_space_id,
        origin: 'source',
        schema_name: 'dbo',
        table_name: found.table.name,
        object_kind: 'table',
        display_name: found.table.name,
        column_count: found.table.column_count,
        profile_review: profile.review,
        description: found.table.description,
        description_status: 'none',
        row_estimate: found.table.row_count,
        history_kind: 'none',
        business_date_col: null,
        knowledge_time_col: null,
        enabled: true,
        steward_id: null,
        scope: 'data_space',
        expires_at: null,
        current_version: 1,
        quality_state: 'unknown',
        created_at: at(8, 0),
        updated_at: at(8, 0),
        // DF-13: the login reads the table, and the api ranks its cursors (modification time first).
        can_select: true,
        cursor_candidates: candidateColumns
          .filter((column) => ['timestamp', 'date'].includes(column.normalized_type))
          .map((column) => ({
            name: column.name,
            data_type: column.data_type,
            normalized_type: column.normalized_type,
            hint:
              column.name === 'updated_at'
                ? 'thời điểm sửa dòng: bắt được cả dòng mới lẫn dòng sửa'
                : 'thời điểm: chỉ bắt dòng mới nếu không bao giờ sửa lùi',
          })),
        columns: candidateColumns.map((column, ordinal) => ({
          id: `${found.table.id}-column-${ordinal}`,
          dataset_version: 1,
          name: column.name,
          ordinal,
          data_type: column.data_type,
          normalized_type: column.normalized_type,
          is_nullable: true,
          is_key: false,
          display_name: null,
          description: 'note' in column ? column.note : null,
          description_status: 'none',
          unit: null,
          pii_label:
            column.name === 'card_no' ||
            ('histogram_note' in column && column.histogram_note === 'che')
              ? 'other'
              : null,
          pii_confirmed: false,
          profile: {
            scan_run_id: 'scan-1',
            sample_rows: found.table.row_count ?? 0,
            null_ratio: 'null_ratio' in column ? column.null_ratio : null,
            distinct_est:
              'distinct' in column && typeof column.distinct === 'number' ? column.distinct : null,
            min_value: null,
            max_value: null,
            top_values:
              'histogram' in column && column.histogram
                ? column.histogram.map((count) => ({ count }))
                : null,
            pattern_hint: null,
            created_at: profile.refreshed_at ?? at(8, 0),
          },
        })),
      });
    }),
    http.get('*/v1/datasets/:id/profile', ({ params }) => {
      const found = findTable(String(params.id));
      return found
        ? HttpResponse.json(profileOf(found.table, found.source))
        : problem(404, 'not_found', 'Không tìm thấy bảng.');
    }),
    // The table explorer reads a table through POST /v1/query-runs (dataset_id + filters).
    http.post('*/v1/query-runs', async ({ request }) => {
      const body = (await request.clone().json()) as {
        dataset_id?: string;
        filters?: ExploreFilter[];
      };
      const found = body.dataset_id ? findTable(body.dataset_id) : undefined;
      if (!found) return undefined;
      const preview = previewOf(found.table, found.source.name, body.filters ?? []);
      const run = recordQueryRun({
        caller_kind: 'ad_hoc',
        columns: preview.columns.map((c) => ({ name: c.name, type: c.type_label })),
        rows: preview.rows,
      });
      return HttpResponse.json(run, { status: 202 });
    }),
    http.post('*/v1/datasets/:action', async ({ params, request }) => {
      const [id, verb] = String(params.action).split(':');
      const found = findTable(id);
      if (!found) return problem(404, 'not_found', 'Không tìm thấy bảng.');
      if (verb === 'profile') return HttpResponse.json({ status: 'queued' }, { status: 202 });
      if (verb === 'derive') {
        const body = (await request.json()) as {
          filters: ExploreFilter[];
          drop_duplicates: boolean;
        };
        const preview = previewOf(found.table, found.source.name, body.filters ?? []);
        const rows =
          preview.rows.length - (body.drop_duplicates ? preview.duplicate_rows.length : 0);
        return HttpResponse.json(
          {
            id: `${id}-derived`,
            name: `${preview.name}_${body.drop_duplicates ? 'dedup' : 'filtered'}`,
            row_count: body.filters?.length ? rows : preview.row_count,
          },
          { status: 201 },
        );
      }
      return problem(404, 'not_found', 'Không có thao tác này.');
    }),
    http.get('*/v1/datasets/:id/columns/:column', ({ params }) => {
      if (!findTable(String(params.id))) return problem(404, 'not_found', 'Không tìm thấy bảng.');
      const column = LD_LOANS_PREVIEW_COLUMNS.find((c) => c.name === params.column);
      if (column?.masked)
        return problem(
          403,
          'masked_column',
          'Cột dữ liệu cá nhân không lập hồ sơ, chỉ hiện “đã che”.',
        );
      const stats = columnStatsOf(String(params.column));
      return stats ? HttpResponse.json(stats) : problem(404, 'not_found', 'Không có cột này.');
    }),

    http.get('*/v1/connectors', () =>
      page(
        connectors.map((c) => ({
          ...c,
          connected_count: sources.filter((s) => s.connector === c.code && s.status !== 'draft')
            .length,
        })),
      ),
    ),
    // As the api: every reference the Data Space's sources use, of any kind.
    http.get('*/v1/secret-refs', () => page([...SECRET_REFS, ...API_SECRET_REFS])),

    http.get('*/v1/jobs', ({ request }) => {
      // A REST source loads through its own job (what :backfill is asked of).
      const sourceId = new URL(request.url).searchParams.get('source_id');
      if (sourceId && apiConfigs[sourceId])
        return page([
          {
            id: `job-${sourceId}`,
            name: sourceId,
            mode: 'incremental',
            source_object: 'api',
            source_id: sourceId,
            dlq_pending: 0,
            dlq_retention_days: 30,
            status: 'active',
            paused_reason: null,
            lag_seconds: 0,
            last_run: {
              status: 'succeeded',
              rows_written: 0,
              started_at: new Date().toISOString(),
            },
          },
        ]);
      return page(
        jobs.map((job) => ({
          id: job.id,
          name: job.source_name,
          mode:
            job.method === 'cdc' ? 'cdc' : job.method === 'incremental' ? 'incremental' : 'full',
          source_object:
            job.id === 'job-ld-loans'
              ? 'dbo.LD_LOANS'
              : job.id === 'job-gl-balances'
                ? 'dbo.GL_BALANCES'
                : job.table_name,
          source_id:
            job.id === 'job-ld-loans' ? 'src-core' : job.id === 'job-gl-balances' ? 'src-gl' : null,
          dlq_pending: errorGroups
            .filter((group) => group.job_id === job.id)
            .reduce((total, group) => total + group.count, 0),
          dlq_retention_days: 30,
          // The api's vocabulary (ingest/schemas.py JobStatus, job_run.status): no "late" or
          // "running" job, lateness is lag beyond the freshness SLA.
          status:
            job.status === 'error' ? 'failing' : job.status === 'paused' ? 'paused' : 'active',
          paused_reason: job.status_reason,
          lag_seconds: job.lag_seconds,
          freshness_sla: job.late ? 'PT1H' : null,
          last_run: {
            status:
              job.status === 'running'
                ? 'running'
                : job.hours?.at(-1) === 'error'
                  ? 'failed'
                  : job.hours?.at(-1) === 'none'
                    ? null
                    : 'succeeded',
            rows_written: job.rows_today,
            started_at: new Date().toISOString(),
          },
        })),
      );
    }),
    // The runs of the last 24 hours, one per fixture cell; today's rows ride on the last one.
    http.get('*/v1/job-runs', () => {
      const start = Date.now() - 24 * 3_600_000;
      return page(
        jobs.flatMap((job) => {
          const cells = job.hours ?? [];
          const last = cells.reduce((at, cell, index) => (cell === 'none' ? at : index), -1);
          return cells.flatMap((cell, index) =>
            cell === 'none'
              ? []
              : [
                  {
                    id: `${job.id}-run-${index}`,
                    job_id: job.id,
                    status: cell === 'ok' ? 'succeeded' : 'failed',
                    // The last hour's run a second ago, so its rows count as today's.
                    started_at: new Date(
                      index === 23
                        ? start + 24 * 3_600_000 - 1_000
                        : start + index * 3_600_000 + 1_800_000,
                    ).toISOString(),
                    rows_written: index === last ? job.rows_today : 0,
                  },
                ],
          );
        }),
      );
    }),
    http.get('*/v1/jobs/:id/dlq', ({ params }) => {
      const records = errorGroups
        .filter((group) => group.job_id === params.id)
        .flatMap((group) =>
          Array.from({ length: group.count }, (_, index) => ({
            id: `${group.id}-${index + 1}`,
            job_id: group.job_id,
            job_run_id: `${group.job_id}-run`,
            error_kind: group.id,
            error: group.cause,
            payload_ref: `dlq/${group.id}-${index + 1}.json`,
            replay_count: 0,
            discard_reason: null,
            expires_at: new Date(
              new Date(group.batch_at).getTime() + 30 * 86_400_000,
            ).toISOString(),
            created_at: new Date(new Date(group.batch_at).getTime() + index).toISOString(),
            status: 'pending',
          })),
        );
      return page(records);
    }),
    // A job's records in one call (POST /v1/jobs/{id}/dlq:replay|:discard): each id of a group
    // leaves it; an id of no group is refused as the api refuses it.
    ...(['replay', 'discard'] as const).map((verb) =>
      http.post(`*/v1/jobs/:id/dlq\\:${verb}`, async ({ params, request }) => {
        const body = (await request.json()) as { record_ids?: string[]; reason?: string };
        if (verb === 'discard' && !body.reason?.trim())
          return problem(422, 'validation_failed', 'Cần lý do để bỏ bản ghi.');
        const unknown: string[] = [];
        let done = 0;
        for (const recordId of body.record_ids ?? []) {
          const group = errorGroups.find(
            (candidate) =>
              candidate.job_id === params.id && recordId.startsWith(`${candidate.id}-`),
          );
          if (!group || group.count === 0) {
            unknown.push(recordId);
            continue;
          }
          done += 1;
          errorGroups = errorGroups.map((candidate) =>
            candidate.id === group.id ? { ...candidate, count: candidate.count - 1 } : candidate,
          );
        }
        const refused = unknown.length
          ? [{ code: 'not_found', detail: 'Not a DLQ record of this job.', record_ids: unknown }]
          : [];
        return verb === 'replay'
          ? HttpResponse.json(
              {
                id: params.id,
                status: 'pending',
                poll_after_ms: 2000,
                queued: done,
                skipped: 0,
                refused,
              },
              { status: 202 },
            )
          : HttpResponse.json({ discarded: done, skipped: 0, refused });
      }),
    ),
    http.post('*/v1/dlq/:id\\:replay', ({ params }) => {
      const recordId = String(params.id);
      const group = errorGroups.find((candidate) => recordId.startsWith(`${candidate.id}-`));
      if (!group) return problem(404, 'not_found', 'Không tìm thấy bản ghi lỗi.');
      errorGroups = errorGroups.map((candidate) =>
        candidate.id === group.id
          ? { ...candidate, count: Math.max(0, candidate.count - 1) }
          : candidate,
      );
      return HttpResponse.json({ replayed: 1 });
    }),
    http.post('*/v1/dlq/:id\\:discard', async ({ params, request }) => {
      const recordId = String(params.id);
      const group = errorGroups.find((candidate) => recordId.startsWith(`${candidate.id}-`));
      if (!group) return problem(404, 'not_found', 'Không tìm thấy bản ghi lỗi.');
      const body = (await request.json()) as { reason?: string };
      if (!body.reason?.trim())
        return problem(422, 'validation_failed', 'Cần lý do để bỏ bản ghi.');
      errorGroups = errorGroups.map((candidate) =>
        candidate.id === group.id
          ? { ...candidate, count: Math.max(0, candidate.count - 1) }
          : candidate,
      );
      return HttpResponse.json({ discarded: 1 });
    }),
    http.post('*/v1/jobs/:action', async ({ params, request }) => {
      const [id, verb] = String(params.action).split(':');
      if (verb === 'backfill' && apiConfigs[id.replace(/^job-/, '')]) {
        const range = (await request.json()) as { from?: string; to?: string };
        if (!range.from || !range.to || range.from > range.to)
          return problem(422, 'validation_failed', 'Khoảng ngày không hợp lệ.');
        return HttpResponse.json(
          { id: `run-${id}`, status: 'running', poll_after_ms: 1000 },
          { status: 202 },
        );
      }
      const job = jobs.find((j) => j.id === id);
      if (!job) return problem(404, 'not_found', 'Không tìm thấy job.');
      const next: Partial<Record<string, IngestionJob['status']>> = {
        pause: 'paused',
        resume: 'running',
        run: 'running',
      };
      const status = next[verb];
      if (!status) return problem(404, 'not_found', 'Không có thao tác này.');
      if (verb === 'pause' && job.status === 'paused')
        return problem(409, 'invalid_state', 'Job đã tạm dừng.');
      if (verb === 'resume' && job.status !== 'paused')
        return problem(409, 'invalid_state', 'Job không ở trạng thái tạm dừng.');
      const updated: IngestionJob = {
        ...job,
        status,
        job_status: status === 'paused' ? 'paused' : 'active',
        status_reason: status === 'paused' ? 'bạn tạm dừng' : null,
      };
      jobs = jobs.map((j) => (j.id === id ? updated : j));
      return HttpResponse.json(updated);
    }),

    http.get('*/v1/uploads', () =>
      page(
        Object.values(uploads).map((upload) => ({
          id: upload.id,
          file_name: upload.file_name,
          size_bytes: 0,
          status: 'analyzed',
          target_dataset_id: null,
          created_at: new Date().toISOString(),
        })),
      ),
    ),
    http.get('*/v1/uploads/:id', ({ params }) => {
      const upload = uploads[String(params.id)];
      if (!upload) return problem(404, 'not_found', 'Không tìm thấy tệp đã tải.');
      return HttpResponse.json({ ...upload, status: 'analyzed' });
    }),
    http.post('*/v1/uploads', async ({ request }) => {
      const fileName = request.headers.get('X-Upload-Filename') ?? '';
      if (!/\.(xlsx|xls|csv)$/i.test(fileName))
        return problem(415, 'unsupported_media_type', 'Chỉ nhận tệp CSV hoặc Excel.');
      const analysis = uploadAnalysis(fileName);
      uploads[analysis.id] = analysis;
      return HttpResponse.json(analysis, { status: 201 });
    }),
    http.post('*/v1/uploads/:action', ({ params }) => {
      const [id, verb] = String(params.action).split(':');
      const upload = uploads[id];
      if (verb !== 'commit' || !upload)
        return problem(404, 'not_found', 'Không tìm thấy tệp đã tải.');
      return HttpResponse.json({ table: upload.target.table });
    }),

    // CollectionView; the older screens' card still travels under display.
    http.get('*/v1/collections', () =>
      page(
        collections.map((c) => ({
          ...collectionView(c),
          display: { ...c, ...(COLLECTION_DETAIL[c.id] ?? {}) },
        })),
      ),
    ),
    http.get('*/v1/collections/:id', ({ params }) => {
      const collection = collections.find((c) => c.id === params.id);
      return collection
        ? HttpResponse.json(collectionView(collection))
        : problem(404, 'not_found', 'Không tìm thấy bộ sưu tập.');
    }),
    http.post('*/v1/collections', async ({ request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      if (!String(body.name ?? '').trim() || !body.code || !body.purpose)
        return problem(422, 'validation_failed', 'Thiếu tên, mã hoặc mục đích.');
      if (collections.some((c) => collectionEdits[c.id]?.code === body.code || c.id === body.code))
        return problem(409, 'conflict', `Đã có bộ sưu tập mã ${String(body.code)}.`);
      const id = `col-new-${collections.length + 1}`;
      collections.push({
        id,
        name: String(body.name),
        icon: 'file',
        content_text: '',
        extraction_text: 'Chưa có lược đồ trích',
        status: { tone: 'success', text: 'Đang hoạt động' },
        archived: false,
      });
      collectionEdits[id] = { ...body, created_at: new Date().toISOString() };
      return HttpResponse.json(collectionView(collections.at(-1)!), { status: 201 });
    }),
    http.patch('*/v1/collections/:id', async ({ params, request }) => {
      const collection = collections.find((c) => c.id === params.id);
      if (!collection) return problem(404, 'not_found', 'Không tìm thấy bộ sưu tập.');
      const body = (await request.json()) as Record<string, unknown>;
      collectionEdits[collection.id] = {
        ...collectionEdits[collection.id],
        ...body,
        updated_at: new Date().toISOString(),
      };
      if (typeof body.name === 'string') collection.name = body.name;
      if (body.status) collection.archived = body.status === 'archived';
      return HttpResponse.json(collectionView(collection));
    }),
    http.get('*/v1/document-sources', () => page([])),
    http.get('*/v1/documents', ({ request }) => {
      const collection = new URL(request.url).searchParams.get('collection_id');
      if (!collection) return undefined;
      return page((documents[collection] ?? []).map((doc) => documentApi(doc.id, doc.title, doc)));
    }),
    http.get('*/v1/collections/:id/documents', ({ params }) => {
      const list = documents[String(params.id)] ?? [];
      return page(
        list.map(({ id, title, type_text, steps: s, validity, status }) => ({
          id,
          title,
          type_text,
          steps: s,
          validity,
          status,
        })),
      );
    }),
    http.post('*/v1/collections/:id/documents', async ({ params, request }) => {
      const id = String(params.id);
      if (!collections.some((c) => c.id === id))
        return problem(404, 'not_found', 'Không tìm thấy bộ sưu tập.');
      const body = (await request.json()) as { file_name: string };
      const created: DocumentDetail = {
        id: `doc-${Math.random().toString(36).slice(2, 8)}`,
        title: body.file_name,
        type_text: body.file_name.split('.').pop()?.toUpperCase() ?? 'Tệp',
        steps: steps(1),
        validity: null,
        status: { tone: 'info', text: 'Đang xử lý · bước 2' },
        origin_text: 'Tải lên thủ công · vừa xong',
        processing: [
          { state: 'running', title: 'Trích xuất', detail: 'đang đọc tệp', duration: null },
        ],
        excerpt: null,
        effective_text: null,
        impact_text: null,
      };
      documents[id] = [created, ...(documents[id] ?? [])];
      return HttpResponse.json(created, { status: 201 });
    }),
    http.get('*/v1/documents/:id', ({ params }) => {
      const doc = Object.values(documents)
        .flat()
        .find((d) => d.id === params.id);
      return doc
        ? HttpResponse.json(documentApi(doc.id, doc.title, doc))
        : problem(404, 'not_found', 'Không tìm thấy tài liệu.');
    }),

    // Schema drifts of connected sources. P14's mock serves the same paths for crawled sources:
    // answer only our ids (and the list of one of our sources) and fall through otherwise.
    http.get('*/v1/schema-drifts', ({ request }) => {
      const query = new URL(request.url).searchParams;
      const sourceId = query.get('source_id');
      if (!sources.some((s) => s.id === sourceId)) return undefined;
      const open = query.get('resolution') !== 'open' || drift.status === 'pending';
      return page(drift.source_id === sourceId && open ? [driftWire(drift)] : []);
    }),
    http.get('*/v1/schema-drifts/:id', ({ params }) =>
      params.id === drift.id ? HttpResponse.json(driftWire(drift)) : undefined,
    ),
    http.post('*/v1/schema-drifts/:action', async ({ params, request }) => {
      const [id, verb] = String(params.action).split(':');
      if (id !== drift.id) return undefined;
      if (verb !== 'resolve') return problem(404, 'not_found', 'Không có thao tác này.');
      if (drift.status !== 'pending')
        return problem(409, 'conflict', 'Thay đổi này đã được xử lý.');
      const body = (await request.json()) as { resolution: string; note?: string };
      const resolution =
        body.resolution === 'accept' || body.resolution === 'approved_new'
          ? 'accept'
          : body.resolution === 'reject' || body.resolution === 'reverted'
            ? 'reject'
            : null;
      if (resolution === 'accept') {
        if (drift.approvals.some((a) => a.name === 'Bạn'))
          return problem(
            409,
            'second_approval_required',
            'Bạn đã duyệt; thay đổi này cần thêm người phụ trách chỉ số duyệt.',
          );
        const approvals = [...drift.approvals, { name: 'Bạn', at: new Date().toISOString() }];
        drift = {
          ...drift,
          approvals,
          status: approvals.length >= drift.approvals_required ? 'accepted' : 'pending',
        };
      } else if (resolution === 'reject') {
        drift = { ...drift, status: 'rejected' };
      } else return problem(422, 'validation_failed', 'Chọn chấp nhận hoặc từ chối.');
      if (drift.status !== 'pending') {
        // Decided: the job runs again (old or new structure) and the source is no longer flagged.
        sources = sources.map((s) =>
          s.id === drift.source_id
            ? { ...s, schema_drift: false, drift_id: null, status_label: 'Đúng lịch' }
            : s,
        );
        jobs = jobs.map((j) =>
          j.id === drift.job_id ? { ...j, status: 'running', status_reason: null } : j,
        );
      }
      return HttpResponse.json(driftWire(drift));
    }),

    http.get('*/v1/ingestion-job-candidates', () => page(candidates)),
    http.post('*/v1/sources/:id/jobs', async ({ params, request }) => {
      if (params.id !== 'src-card') return problem(404, 'not_found', 'Không tìm thấy nguồn.');
      const body = (await request.json()) as {
        mode?: string;
        cursor_column?: string | null;
        schedule_cron?: string;
        source_object?: string;
      };
      if ((body.mode === 'incremental' || body.mode === 'cdc') && !body.cursor_column)
        return problem(422, 'validation_failed', 'Nạp tăng dần/CDC cần một cột con trỏ.');
      if (new URL(request.url).searchParams.get('dry_run') === 'true')
        return HttpResponse.json(
          { id: 'sample-1', status: 'running', poll_after_ms: 10 },
          { status: 202 },
        );
      return HttpResponse.json(
        {
          id: `job-new-${jobs.length + 1}`,
          source_id: 'src-card',
          source_object: body.source_object ?? 'dbo.card_transactions',
          status: 'queued',
        },
        { status: 201 },
      );
    }),
    http.get('*/v1/job-samples/:id', () =>
      HttpResponse.json({
        id: 'sample-1',
        status: 'succeeded',
        dry_run: true,
        sample: Array.from({ length: 1000 }, () => ({})),
        errors: [{}, {}, {}],
        note: 'đạt',
        poll_after_ms: 0,
      }),
    ),
    http.post('*/v1/ingestion-jobs\\:dry-run', async ({ request }) => {
      const body = (await request.json()) as NewJob;
      const candidate = candidates.find((c) => c.dataset_id === body.dataset_id);
      if (!candidate) return problem(404, 'not_found', 'Không tìm thấy bảng.');
      if (body.method === 'incremental' && !body.cursor_column)
        return problem(422, 'validation_failed', 'Nạp tăng dần cần một cột con trỏ.');
      return HttpResponse.json({
        rows_read: 1000,
        checks: [
          {
            title: body.method === 'incremental' ? 'Đọc được theo con trỏ' : 'Đọc được từ nguồn',
            result: 'đạt',
            ok: true,
          },
          { title: 'Khớp kiểu với bảng đích', result: 'đạt', ok: true },
          { title: 'Dòng trùng khoá', result: '0', ok: true },
          {
            title: 'Dòng thiếu trường bắt buộc',
            result:
              body.on_invalid_record === 'stop'
                ? '3 · job sẽ dừng'
                : body.on_invalid_record === 'skip_and_log'
                  ? '3 · sẽ bị bỏ, có ghi nhật ký'
                  : '3 · sẽ vào hàng bản ghi lỗi',
            ok: false,
          },
        ],
      });
    }),
    http.post('*/v1/ingestion-jobs', async ({ request }) => {
      const body = (await request.json()) as NewJob;
      const candidate = candidates.find((c) => c.dataset_id === body.dataset_id);
      if (!candidate) return problem(404, 'not_found', 'Không tìm thấy bảng.');
      if (body.method === 'incremental' && !body.cursor_column)
        return problem(422, 'validation_failed', 'Nạp tăng dần cần một cột con trỏ.');
      const created: IngestionJob = {
        id: `job-new-${jobs.length + 1}`,
        table_name: candidate.table_name,
        source_name: candidate.source_name,
        method: body.method,
        hours: Array.from({ length: 24 }, () => 'none' as const),
        lag_seconds: null,
        late: false,
        rows_today: 0,
        status: 'on_time',
        job_status: 'active',
        status_reason: 'chờ lần chạy đầu',
      };
      jobs = [created, ...jobs];
      return HttpResponse.json(created, { status: 201 });
    }),
  ];
}
