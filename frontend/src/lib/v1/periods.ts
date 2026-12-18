import { getHitl } from './api';
import { V1Error, type Page, api, ok } from './client';
import type { components } from './schema';

type Schemas = components['schemas'];

/*
 * Kỳ chốt (period.period_close, A2 "Kỳ chốt"): the reporting periods of a Data Space and the
 * close of one. A2 has GET /v1/periods, GET /v1/periods/{id}, :close (start, 202) and :publish
 * (mark filed and freeze). There is no lock and no cancel: locking is the last step of :close,
 * taken by the worker once every item matches or its exceptions have both approvals (UC-10-02
 * step 5, BR-132), and a close that fails is closed again (E1). Fields marked PROPOSAL are what
 * "P10 · Kỳ chốt · Chốt kỳ" (2304:19277) shows beyond PeriodCloseDetail; the api's rows are read
 * into the screens' shapes below, the PROPOSAL parts come along under `display` when the mock
 * sends them and are said from the row otherwise.
 */
export type PeriodStatus = 'open' | 'closing' | 'locked' | 'published';

export interface PeriodSummary {
  id: string;
  /** "T9/2026", "Q2/2026" */
  code: string;
  status: PeriodStatus;
  /** Retro adjustments made after locking (RetroChange decided as new_version). */
  adjustment_count: number;
}

export type CloseStepState = 'done' | 'running' | 'needs_you' | 'pending';

export interface CloseStep {
  title: string;
  detail: string;
  state: CloseStepState;
  /**
   * PROPOSAL: a mismatch that stops the close, with the HITL request that decides it and its
   * options ("Chấp nhận kèm ghi chú", "Chờ sổ cái điều chỉnh"); answered with :resolve.
   */
  issue?: {
    text: string;
    hitl_id: string;
    options: { id: string; label: string; needs_note: boolean }[];
  };
}

export interface PeriodClose extends PeriodSummary {
  /** PROPOSAL: "Chốt kỳ tháng 9/2026". */
  title: string;
  /** PROPOSAL: "Data Space Rủi ro tín dụng · hạn chốt 05/10 · báo cáo NHNN phải nộp 10/10". */
  context_text: string;
  /** PROPOSAL: the close's steps (snapshot, hashes, reconciliation, lock). */
  steps: CloseStep[];
  /** PROPOSAL: the figures locking freezes, and what that means for the filed report. */
  frozen_figures: { label: string; value: string }[];
  frozen_note: string;
  /** A2 :close starts the close of an open period (or one whose close failed). */
  can_start_close: boolean;
}

/** period_close.status: open, closing, close_failed, closed, filed, retro_detected. */
const STATUS: Record<string, PeriodStatus> = {
  open: 'open',
  closing: 'closing',
  close_failed: 'closing',
  closed: 'locked',
  filed: 'published',
  retro_detected: 'published',
};

type PeriodWire = Schemas['PeriodCloseView'] & { display?: PeriodSummary };
type PeriodDetailWire = Schemas['PeriodCloseDetail'] & { display?: PeriodClose };

const readSummary = (raw: PeriodWire): PeriodSummary =>
  raw.display ?? {
    id: raw.id,
    code: raw.period_label,
    status: STATUS[raw.status] ?? 'open',
    adjustment_count: Math.max(0, raw.version - 1),
  };

/*
 * Without the PROPOSAL close page: the steps are the close's own states (snapshot hashed, the
 * reconciliation counted by status, locked, filed) and nothing is said frozen.
 */
function readClose(raw: PeriodDetailWire): PeriodClose {
  if (raw.display) return raw.display;
  const summary = readSummary(raw);
  const step = (title: string, done: boolean, detail: string): CloseStep => ({
    title,
    detail,
    state: done ? 'done' : 'pending',
  });
  return {
    ...summary,
    title: `Chốt kỳ ${raw.period_label}`,
    context_text: [
      `ngày nghiệp vụ ${raw.business_date}`,
      raw.filed_report_code && `báo cáo ${raw.filed_report_code}`,
    ]
      .filter(Boolean)
      .join(' · '),
    steps: [
      step(
        'Ảnh chụp dữ liệu',
        raw.snapshot_hash !== null,
        raw.snapshot_hash ? 'đã băm' : 'chưa chụp',
      ),
      reconciliationStep(raw),
      step(
        'Khoá kỳ',
        raw.closed_at !== null,
        raw.closed_at ? `lúc ${raw.closed_at.slice(0, 16)}` : 'chưa khoá',
      ),
      step(
        'Nộp báo cáo',
        raw.filed_at !== null,
        raw.filed_at ? `lúc ${raw.filed_at.slice(0, 16)}` : 'chưa nộp',
      ),
    ],
    frozen_figures: [],
    frozen_note: '',
    can_start_close: raw.status === 'open' || raw.status === 'close_failed',
  };
}

/** period_reconciliation.status: matched, mismatched, exception_pending, exception_approved. */
function reconciliationStep(raw: PeriodDetailWire): CloseStep {
  const counts = (raw.reconciliation ?? {}) as Record<string, number>;
  const n = (status: string) => counts[status] ?? 0;
  const total = Object.values(counts).reduce((sum, v) => sum + v, 0);
  const detail = [
    n('matched') && `${n('matched')} khớp`,
    n('mismatched') && `${n('mismatched')} lệch`,
    n('exception_pending') && `${n('exception_pending')} chờ duyệt ngoại lệ`,
    n('exception_approved') && `${n('exception_approved')} ngoại lệ đã duyệt`,
  ]
    .filter(Boolean)
    .join(' · ');
  return {
    title: 'Đối chiếu sổ cái',
    detail: total ? detail : 'chưa đối chiếu',
    state: !total
      ? 'pending'
      : n('mismatched')
        ? 'needs_you'
        : n('exception_pending')
          ? 'running'
          : 'done',
  };
}

export const listPeriods = async () => {
  const page = await ok<Page<PeriodWire>>(
    api.GET('/v1/periods', { params: { query: { page_size: 500 } } }),
  );
  return { ...page, items: page.items.map(readSummary) };
};

/*
 * The mismatch that waits on a person: the first reconciliation row (GET
 * /v1/periods/{id}/reconciliation) that is mismatched with a HITL request, and that request's
 * own options (GET /v1/hitl-requests/{id}). Nothing is offered when the request is closed, has
 * no options or cannot be read.
 */
async function issueOf(rows: Schemas['ReconciliationView'][]): Promise<CloseStep['issue']> {
  const row = rows.find((r) => r.status === 'mismatched' && r.hitl_request_id);
  if (!row?.hitl_request_id) return undefined;
  const hitl = await getHitl(row.hitl_request_id).catch(() => null);
  if (!hitl || hitl.resolved_at || hitl.options.length === 0) return undefined;
  return {
    text: `${hitl.title} · ${row.item_code}: sổ cái ${row.ledger_value}, ảnh chụp ${row.snapshot_value}, lệch ${row.delta} (dung sai ${row.tolerance})`,
    hitl_id: hitl.id,
    // The request says no option needs a note; the person may still add one on the inbox card.
    options: hitl.options.map((o) => ({ id: o.id, label: o.label, needs_note: false })),
  };
}

/** The snapshot figure of one reconciled item, with the delta when it does not match. */
function figureOf(row: Schemas['ReconciliationView']): PeriodClose['frozen_figures'][number] {
  const snapshot = number(row.snapshot_value);
  return {
    label: row.item_code,
    value:
      row.status === 'matched'
        ? snapshot
        : `${snapshot} · lệch ${number(row.delta)} (${row.status})`,
  };
}

async function reconciliationRows(id: string) {
  const rows = await ok<Page<Schemas['ReconciliationView']>>(
    api.GET('/v1/periods/{id}/reconciliation', {
      params: { path: { id }, query: { page_size: 500 } },
    }),
  ).catch(() => null);
  return rows?.items ?? [];
}

export const getPeriod = async (id: string) => {
  const raw = await ok<PeriodDetailWire>(api.GET('/v1/periods/{id}', { params: { path: { id } } }));
  const close = readClose(raw);
  if (raw.display) return close;
  const rows = await reconciliationRows(id);
  const issue = await issueOf(rows);
  const figures = rows.map(figureOf);
  return {
    ...close,
    frozen_figures: figures.length > 0 ? figures : close.frozen_figures,
    frozen_note:
      close.frozen_note ||
      (figures.length > 0
        ? 'Số ảnh chụp của kỳ. Mục lệch chưa được khoá cho đến khi đối soát xong.'
        : ''),
    steps: issue
      ? close.steps.map((s) => (s.title === 'Đối chiếu sổ cái' ? { ...s, issue } : s))
      : close.steps,
  };
};

/**
 * A2: :close (202) — the worker snapshots, hashes and reconciles, then locks the period and
 * freezes its figures; afterwards every change goes through a retro change.
 */
export const startPeriodClose = async (id: string) =>
  ok<{ id: string; status: string; poll_after_ms?: number }>(
    api.POST('/v1/periods/{id}:close', { params: { path: { id } } }),
  );

/* ─── Thay đổi hồi tố (period.retro_change, UC-10-04) ─────────────────── */

export interface RetroChange {
  id: string;
  /** PROPOSAL: "RC-012" */
  code: string;
  period_id: string;
  period_code: string;
  /** new_version / no_change once decided (A3: decision). */
  status: 'open' | 'new_version' | 'no_change';
  /** PROPOSAL: "Dữ liệu kỳ T8 thay đổi sau khi khoá". */
  title: string;
  /** PROPOSAL: when and how it was found, and what changed, in one line. */
  detected_text: string;
  /** PROPOSAL: the source rows that changed after the lock. */
  source_changes: { table: string; rows: number; fields: string; changed_at_text: string }[];
  /** PROPOSAL: each locked figure against its recalculation, and where it was published. */
  impact: {
    metric: string;
    locked: string;
    recalculated: string;
    delta: string;
    published_to: string | null;
  }[];
  /** PROPOSAL: "T8 · v2" — the version a new_version decision creates. */
  next_version_label: string;
  /** PROPOSAL: what a new version means for answers. */
  version_note: string;
  /** PROPOSAL: who else must decide when a published figure moved (null when none did). */
  escalation: { title: string; text: string } | null;
  decision_note: string | null;
}

type RetroWire = Schemas['RetroChangeView'] & { display?: RetroChange };

const number = (v: number | string) => String(v).replace('.', ',');

/** a − b at the precision the two decimals came with, so 1.96 − 0.12 reads 1,84. */
const minus = (a: number | string, b: number | string) => {
  const places = Math.max(...[a, b].map((v) => String(v).split('.')[1]?.length ?? 0));
  return number((Number(a) - Number(b)).toFixed(places));
};

function readRetro(raw: RetroWire, period: PeriodSummary | undefined): RetroChange {
  if (raw.display) return raw.display;
  const label = period?.code ?? '';
  return {
    id: raw.id,
    code: `#${raw.id.slice(0, 8)}`,
    period_id: raw.period_close_id,
    period_code: label,
    status:
      raw.decision === 'new_version'
        ? 'new_version'
        : raw.decision === 'no_action'
          ? 'no_change'
          : 'open',
    title: `Dữ liệu kỳ ${label} thay đổi sau khi khoá`,
    detected_text: `Phát hiện ${raw.detected_at.slice(0, 10)} · lệch ${number(raw.delta)}${raw.below_materiality ? ' (dưới ngưỡng trọng yếu)' : ''}`,
    source_changes: [],
    // The published figure and its recalculation: current_value is now, delta what moved.
    impact: [
      {
        metric: 'Kết quả đã công bố',
        locked: minus(raw.current_value, raw.delta),
        recalculated: number(raw.current_value),
        delta: number(raw.delta),
        // A retro change is raised against a published result: it is published, named by id.
        published_to: raw.published_result_id
          ? `kết quả #${raw.published_result_id.slice(0, 8)}`
          : null,
      },
    ],
    next_version_label: `${label} · bản mới`,
    // What a new version does, as the decision dialog states it (UC-10-04).
    version_note: `${label || 'Kỳ này'} giữ bản đã công bố; ${label ? `${label} · bản mới` : 'bản mới'} chứa số tính lại.`,
    escalation: raw.compliance_notified
      ? { title: 'Đã báo tuân thủ', text: 'Số đã công bố thay đổi; bộ phận tuân thủ đã được báo.' }
      : null,
    decision_note: raw.decision_note,
  };
}

/*
 * A2 lists retro changes per period (GET /v1/periods/{id}/retro-changes) and has no read of one:
 * the open ones are gathered over the periods, one change is found among them.
 */
async function listRetroChanges(): Promise<RetroChange[]> {
  const periods = (await listPeriods()).items;
  const pages = await Promise.all(
    periods.map((p) =>
      ok<Page<RetroWire>>(
        api.GET('/v1/periods/{id}/retro-changes', { params: { path: { id: p.id } } }),
      ),
    ),
  );
  return pages.flatMap((page, i) => page.items.map((r) => readRetro(r, periods[i])));
}

export const listOpenRetroChanges = async (): Promise<Page<RetroChange>> => ({
  items: (await listRetroChanges()).filter((r) => r.status === 'open'),
  next_page_token: '',
});

export const getRetroChange = async (id: string) => {
  const change = (await listRetroChanges()).find((r) => r.id === id);
  if (!change) throw new V1Error(404, 'not_found', 'Không tìm thấy thay đổi hồi tố.');
  return change;
};

/**
 * A3: decision = new_version creates a new close version, the old one stays (BR-43); the
 * screen's "no change" is A3's no_action.
 */
export const decideRetroChange = async (
  id: string,
  body: { decision: 'new_version' | 'no_change'; decision_note: string },
) =>
  ok<RetroWire>(
    api.POST('/v1/retro-changes/{id}:decide', {
      params: { path: { id } },
      body: {
        decision: body.decision === 'no_change' ? 'no_action' : 'new_version',
        decision_note: body.decision_note,
      } satisfies Schemas['RetroDecision'],
    }),
  );

/* ─── So sánh hai bản (UC-10-05) ──────────────────────────────────────── */

export interface PeriodVersion {
  id: string;
  /** "T8/2026 · v1 · đã công bố" */
  label: string;
  /** "đã công bố 05/09", "điều chỉnh hồi tố 07/10" */
  note: string;
}

export interface PeriodComparison {
  left: PeriodVersion;
  right: PeriodVersion;
  /** The versions the pickers offer: every close of the Data Space. */
  versions: PeriodVersion[];
  /** Every gap traces back to the retro change or run that made it (UC-10-05). */
  rows: {
    metric: string;
    left: string;
    right: string;
    delta: string;
    changed: boolean;
    reason: string | null;
    retro_change_id: string | null;
  }[];
}

type CompareWire = Schemas['CompareResult'] & { display?: PeriodComparison };

const versionLabel = (label: string, version: number, status: string) =>
  `${label} · v${version} · ${STATUS[status] === 'published' ? 'đã công bố' : 'chưa công bố'}`;

const side = (s: Schemas['CompareSide']): PeriodVersion => ({
  id: s.period_close_id,
  label: versionLabel(s.period_label, s.version, s.status),
  note: s.values_from === 'retro' ? 'điều chỉnh hồi tố' : 'số đã công bố',
});

const CAUSE: Record<string, string> = {
  retro: 'điều chỉnh hồi tố',
  definition: 'đổi định nghĩa chỉ số',
  data: 'dữ liệu nguồn đổi',
  added: 'chỉ có ở bản sau',
  removed: 'chỉ có ở bản trước',
};

/** A retro change makes a new period_close of the same label with version + 1 (BR-43). */
async function listCloses(): Promise<Schemas['PeriodCloseView'][]> {
  const page = await ok<Page<PeriodWire>>(
    api.GET('/v1/periods', { params: { query: { page_size: 500 } } }),
  );
  return [...page.items].sort(
    (x, y) =>
      y.business_date.localeCompare(x.business_date) ||
      x.period_label.localeCompare(y.period_label) ||
      y.version - x.version,
  );
}

/**
 * Opened without a pair: the two newest versions of the newest period that has two; without
 * one, the two newest closes.
 */
function defaultPair(closes: Schemas['PeriodCloseView'][]): [string, string] {
  const byLabel = new Map<string, Schemas['PeriodCloseView'][]>();
  for (const c of closes) byLabel.set(c.period_label, [...(byLabel.get(c.period_label) ?? []), c]);
  const twice = [...byLabel.values()].find((list) => list.length >= 2);
  const [newer, older] = twice ?? closes;
  if (!newer || !older)
    throw new V1Error(404, 'not_found', 'Chưa có hai bản kỳ chốt nào để so sánh.');
  return [older.id, newer.id];
}

/** dimension_key in words: "region: Bắc Bộ · segment: retail"; empty for the whole metric. */
function dimensionText(key: unknown): string {
  if (!key || typeof key !== 'object') return '';
  return Object.entries(key as Record<string, unknown>)
    .map(([k, v]) => `${k}: ${String(v)}`)
    .join(' · ');
}

const rowKey = (metricVersionId: string | null, dimensionKey: unknown) =>
  `${metricVersionId ?? ''}|${JSON.stringify(dimensionKey ?? {})}`;

/**
 * A2: GET /v1/periods/compare?a&b — two closes (versions) of a period, item by item; its rows_id
 * pages the retro rows (GET /v1/periods/compare/{id}/rows) that name the retro change behind a
 * gap. Without a pair, the default above.
 */
export async function comparePeriodVersions(
  left?: string,
  right?: string,
): Promise<PeriodComparison> {
  const closes = await listCloses().catch(() => null);
  const [a, b] = left && right ? [left, right] : defaultPair(closes ?? []);
  const raw = await ok<CompareWire>(
    api.GET('/v1/periods/compare', { params: { query: { a, b } } }),
  );
  if (raw.display) return raw.display;
  const retro = new Map<string, string>();
  if (raw.rows_id) {
    const rows = await ok<Page<Schemas['DiffRow']>>(
      api.GET('/v1/periods/compare/{id}/rows', {
        params: { path: { id: raw.rows_id }, query: { page_size: 500 } },
      }),
    ).catch(() => null);
    for (const row of rows?.items ?? [])
      retro.set(rowKey(row.metric_version_id, row.dimension_key), row.retro_change_id);
  }
  const sideA = side(raw.a);
  const sideB = side(raw.b);
  const versions = closes?.map((c) => ({
    id: c.id,
    label: versionLabel(c.period_label, c.version, c.status),
    note: '',
  })) ?? [sideA, sideB];
  return {
    left: sideA,
    right: sideB,
    versions,
    rows: raw.items.map((item) => {
      const delta = item.delta === null ? null : Number(item.delta);
      const dims = dimensionText(item.dimension_key);
      return {
        metric: [item.metric_code ?? '', dims].filter(Boolean).join(' · '),
        left: item.a_value === null ? '—' : number(item.a_value),
        right: item.b_value === null ? '—' : number(item.b_value),
        delta: delta === null ? '—' : number(delta),
        changed: delta !== 0,
        reason: CAUSE[item.cause] ?? item.cause,
        retro_change_id:
          retro.get(rowKey(item.b_metric_version_id, item.dimension_key)) ??
          retro.get(rowKey(item.a_metric_version_id, item.dimension_key)) ??
          null,
      };
    }),
  };
}
