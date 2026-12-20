/**
 * A data answer (qa.answer kind "data") as the Ask screen draws it: the table, the chart and the
 * trust label, built from the answer's figures F1…Fn (worker-agent answer/narrate.py).
 *
 * The figures, not GET /v1/query-runs/{id}/rows, are the source: a figure whose data product is
 * overdue arrives masked (BR-178), and drawing the raw rows would show the number the text hides.
 * One figure is one result row: its dimension members and its value.
 */
import type { ReadingChip } from './interpretation';
import type { TrustCode } from './trust';
import type { AskMessage, ChartSpec, EvidenceRun } from './types';

/** One entry of qa.answer.figures as the worker writes it (Figure.as_json). */
export interface FigureWire {
  key: string;
  label: string;
  /** a decimal string, so no digit is lost (A1.1); null when masked or missing */
  value: string | null;
  unit: string | null;
  decimals: number;
  dimensions: Record<string, string>;
  display_state: 'shown' | 'masked_stale' | 'not_available';
  /** null for a figure computed from others */
  query_run_id: string | null;
  metric_version_id: string;
  trust: string;
  /** Governance facts copied from the catalog at answer time. */
  provenance?: import('./types').DataProvenance | null;
  /** {query_run_id, row, col} for a result row; {compute_run_id, expr} for a derived figure */
  source?: { expr?: string };
  comparison_only?: boolean;
}

/** qa.answer.chart_spec: the cut to draw, never the values. */
type ChartWireType = ChartSpec['chart_type'];

interface ChartSpecWire {
  type: ChartWireType;
  /** what the chart shows; optional on older answers */
  intent?: string;
  x: string;
  x_label?: string;
  series?: string;
  series_label?: string;
  y: string;
  y_label?: string;
  unit?: string | null;
  /** the metric's other allowed cuts: where a picked bar can be drilled (UC-01-04) */
  drill?: { code: string; name: string }[];
}

const CHART_WIRE_TYPES: ReadonlySet<string> = new Set([
  'bar',
  'line',
  'area',
  'pie',
  'scatter',
  'radar',
  'radialBar',
  'composed',
]);

const MASKED = {
  masked_stale: 'Đã ẩn: dữ liệu quá hạn cập nhật',
  not_available: 'CHƯA CÓ',
} as const;

/** The figures that are result rows. A derived one (a gap, a change, a share: worker-agent
 *  answer/insights.py) is told in the text, not drawn as one more bar or row. */
export function readFigures(raw: unknown): FigureWire[] {
  return Array.isArray(raw)
    ? raw.filter(
        (f): f is FigureWire =>
          typeof f === 'object' &&
          f !== null &&
          'key' in f &&
          !(f as FigureWire).source?.expr &&
          !(f as FigureWire).comparison_only,
      )
    : [];
}

export function readChartSpec(raw: unknown): ChartSpecWire | null {
  if (typeof raw !== 'object' || raw === null) return null;
  const spec = raw as Partial<ChartSpecWire>;
  return typeof spec.type === 'string' &&
    CHART_WIRE_TYPES.has(spec.type) &&
    typeof spec.x === 'string'
    ? (spec as ChartSpecWire)
    : null;
}

/** The figure's label up to its first comma is the metric's name (the agent's figure labels). */
function metricName(figures: FigureWire[], spec: ChartSpecWire | null): string {
  return spec?.y_label || figures[0]?.label.split(', ')[0] || 'Giá trị';
}

function dimensionLabel(code: string, spec: ChartSpecWire | null): string {
  if (spec?.x === code && spec.x_label) return spec.x_label;
  if (spec?.series === code && spec.series_label) return spec.series_label;
  return code;
}

function numberOf(f: FigureWire): number | null {
  if (f.display_state !== 'shown' || f.value === null) return null;
  const n = Number(f.value);
  return Number.isFinite(n) ? n : null;
}

/** The answer's result table: one column per dimension, then the metric. */
export function figureRun(
  figures: FigureWire[],
  spec: ChartSpecWire | null,
  /** the query's row count when the figures keep only its first rows (number_check.rows_total) */
  total?: number | null,
  /** the answer's code (AE-06): which path computed the numbers */
  code?: TrustCode | null,
): EvidenceRun | null {
  if (!figures.length) return null;
  const metric = metricName(figures, spec);
  const codes = Object.keys(figures[0].dimensions);
  const columns = [...codes.map((c) => dimensionLabel(c, spec)), metric];
  const rows = figures.map((f) => {
    const row: Record<string, unknown> = {};
    codes.forEach((c, i) => {
      row[columns[i]] = f.dimensions[c] ?? '';
    });
    row[metric] = f.display_state === 'shown' ? numberOf(f) : MASKED[f.display_state];
    return row;
  });
  const unit = figures.find((f) => f.unit)?.unit;
  const provenance = figures.find((f) => f.provenance)?.provenance ?? null;
  return {
    id: figures[0].query_run_id ?? undefined,
    kind: 'sql',
    sql: '',
    // Which path computed the numbers, from the code the server set: anything weaker than
    // governed never reads as the semantic layer (invariant 14).
    generated_by:
      code === 'VERIFIED' ? 'verified_query' : code === 'GOVERNED' ? 'semantic_layer' : 'llm',
    columns,
    column_units: unit ? { [metric]: unit } : {},
    rows,
    row_count: typeof total === 'number' && total > rows.length ? total : rows.length,
    metric: { metric, unit: unit ?? null, dimensions: codes.map((c) => dimensionLabel(c, spec)) },
    provenance,
  };
}

/**
 * The chart of the figures: x along the spec's cut, one line or bar group per series member.
 * A time cut is put in order (period codes sort as text: 2026-08 < 2026-09); masked figures are
 * left out, never drawn as zero. Fewer than two points draw nothing.
 */
export function figureChart(figures: FigureWire[], spec: ChartSpecWire | null): ChartSpec | null {
  if (!spec) return null;
  const metric = metricName(figures, spec);
  const xKey = spec.x_label || spec.x;
  const byX = new Map<string, Record<string, unknown>>();
  const yKeys: string[] = [];
  for (const f of figures) {
    const value = numberOf(f);
    if (value === null) continue;
    const x = f.dimensions[spec.x] ?? '';
    const y = spec.series ? (f.dimensions[spec.series] ?? '') : metric;
    if (!yKeys.includes(y)) yKeys.push(y);
    const point = byX.get(x) ?? { [xKey]: x };
    point[y] = value;
    byX.set(x, point);
  }
  const data = [...byX.values()];
  if (data.length < 2) return null;
  if (spec.type === 'line' || spec.type === 'area') {
    data.sort((a, b) => String(a[xKey]).localeCompare(String(b[xKey])));
  }
  const unit = spec.unit ? ` (${spec.unit})` : '';
  return {
    chart_type: spec.type,
    title: `${metric}${unit} theo ${xKey}`,
    x_key: xKey,
    y_keys: yKeys,
    data,
  };
}

/** Where a picked bar of the chart can be drilled: its axis and the other cuts (UC-01-04). */
export interface Drill {
  axis: string;
  cuts: { code: string; name: string }[];
}

export function figureDrill(spec: ChartSpecWire | null): Drill | null {
  if (!spec?.drill?.length || spec.type !== 'bar' || spec.series) return null;
  return { axis: spec.x_label || spec.x, cuts: spec.drill };
}

/** The follow-up a drill sends; the worker reads it against this question (resolver follow_up). */
export const drillQuestion = (member: string, cut: string) => `Đi sâu ${member} theo ${cut}`;

/** A step of the plan waiting for the person: the decomposition skill of a "vì sao" question. */
export interface DecompositionProposal {
  explain: string;
  params: { metric: string; dimension: string; period: string; base_period: string };
}

const CHIP_LABEL: Record<string, string> = {
  metric: 'Chỉ số',
  dimension: 'Chiều',
  filter: 'Phạm vi',
  period: 'Kỳ',
  // R1-06: "so với tháng trước", read off the question and kept on an edited plan.
  compare: 'So sánh',
  // "tỷ trọng", "luỹ kế", "từ đầu năm": the analysis over the metric (worker semantic/analysis.py).
  analysis: 'Phép tính',
  // GEN-22: "giá trị trên 1 tỷ", a condition on a number dimension; it changes the figure.
  condition: 'Điều kiện',
  // AC-07-09-01: the meaning a several-meaning term of the glossary was read with.
  term: 'Thuật ngữ',
};

interface PlanWire {
  version?: number;
  chips?: unknown;
  steps?: unknown;
}

/** Operator summary written by worker_agent/agentic/operator_view.py (OP-8). */
interface OperatorSummary {
  why: string;
  failedStepIds: string[];
  replans: number;
  trusts: string[];
}

/** "Hệ thống hiểu là" from the plan's chips, an inherited chip marked as such (AC-01-04-01, 07:
 *  one chip per filter), and the decomposition the plan proposes. */
export function readPlan(plan: PlanWire | null | undefined): {
  reading: ReadingChip[];
  /** What PATCH /v1/questions/{id}/plan edits: every chip, on the version they were read at. */
  editable: AskMessage['plan'];
  proposal: DecompositionProposal | null;
  operator: OperatorSummary | null;
} {
  const chips = Array.isArray(plan?.chips) ? (plan.chips as Record<string, unknown>[]) : [];
  const reading = chips
    .filter((c) => typeof c.kind === 'string' && c.kind in CHIP_LABEL)
    .map((c, i) => ({
      key: `${String(c.kind)}-${i}`,
      label: CHIP_LABEL[String(c.kind)],
      value: String(c.label ?? c.value ?? ''),
      inherited: c.source === 'inherited',
      raw: c,
    }));
  const ir = (plan?.steps ?? {}) as { steps?: unknown; operator?: unknown };
  const steps = Array.isArray(ir.steps) ? (ir.steps as Record<string, unknown>[]) : [];
  const step = steps.find((s) => s.kind === 'skill' && s.checkpoint === 'confirm');
  const args = (step?.args ?? {}) as { category?: string; params?: Record<string, unknown> };
  const p = args.params ?? {};
  const proposal =
    step &&
    args.category === 'decomposition' &&
    typeof p.metric === 'string' &&
    typeof p.period === 'string'
      ? {
          explain: String(step.explain ?? 'Phân rã biến động'),
          params: {
            metric: p.metric,
            dimension: String(p.dimension ?? ''),
            period: p.period,
            base_period: String(p.base_period ?? ''),
          },
        }
      : null;
  const raw =
    ir.operator && typeof ir.operator === 'object'
      ? (ir.operator as Record<string, unknown>)
      : null;
  const why = raw && typeof raw.why === 'string' ? raw.why.trim() : '';
  const operator: OperatorSummary | null =
    why.length > 0
      ? {
          why,
          failedStepIds: Array.isArray(raw?.failed_step_ids)
            ? (raw!.failed_step_ids as unknown[]).filter((x): x is string => typeof x === 'string')
            : [],
          replans: typeof raw?.replans === 'number' ? raw.replans : 0,
          trusts: Array.isArray(raw?.trusts)
            ? (raw!.trusts as unknown[]).filter((x): x is string => typeof x === 'string')
            : [],
        }
      : null;
  const editable =
    typeof plan?.version === 'number' && chips.length > 0
      ? { version: plan.version, chips }
      : undefined;
  return { reading, editable, proposal, operator };
}
