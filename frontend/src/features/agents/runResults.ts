/**
 * What a run found, as the run screen shows it under the story: each answered question of the
 * goal (worker-agent runs.py, one step per line of a report goal, each asked of the agent) with its
 * answer and the chart the agent drew; a data audit's parts keep their columns, first rows and a
 * chart_spec drawn here (narrate.py chart_spec_of): bars along a member, a line along time, a second
 * cut as series.
 */
import type { ChartSpec } from '../ask/types';

interface StepChartSpec {
  type: string;
  x: string;
  x_label?: string;
  y_label?: string;
  unit?: string | null;
  series?: string;
}

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v);

const CHART_TYPES = new Set([
  'bar',
  'line',
  'area',
  'pie',
  'scatter',
  'radar',
  'radialBar',
  'composed',
]);

function specOf(raw: unknown): StepChartSpec | null {
  if (!isRecord(raw)) return null;
  return typeof raw.type === 'string' && CHART_TYPES.has(raw.type) && typeof raw.x === 'string'
    ? (raw as unknown as StepChartSpec)
    : null;
}

function numberOf(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

/** A chart the agent drew with its answer (agentic/blocks.py: the Ask screen's spec, data included). */
function drawnChart(raw: unknown): ChartSpec | null {
  if (!isRecord(raw)) return null;
  return typeof raw.chart_type === 'string' &&
    CHART_TYPES.has(raw.chart_type) &&
    typeof raw.x_key === 'string' &&
    Array.isArray(raw.y_keys) &&
    Array.isArray(raw.data)
    ? (raw as unknown as ChartSpec)
    : null;
}

/**
 * A query step's chart: the agent's, as it drew it, or the step's rows drawn along its
 * chart_spec (an audit's parts); null when there is nothing to compare.
 */
export function stepChart(output: unknown): ChartSpec | null {
  if (!isRecord(output)) return null;
  const drawn = drawnChart(output.chart_spec);
  if (drawn) return drawn;
  const spec = specOf(output.chart_spec);
  const columns = Array.isArray(output.columns) ? output.columns.map(String) : [];
  const rows = Array.isArray(output.rows) ? output.rows.filter(Array.isArray) : [];
  if (!spec) return null;
  const xAt = columns.indexOf(spec.x);
  const valueAt = columns.indexOf('value');
  const seriesAt = spec.series ? columns.indexOf(spec.series) : -1;
  if (xAt < 0 || valueAt < 0) return null;
  const metric = spec.y_label || 'Giá trị';
  const xKey = spec.x_label || spec.x;
  const byX = new Map<string, Record<string, unknown>>();
  const yKeys: string[] = [];
  for (const row of rows as unknown[][]) {
    const value = numberOf(row[valueAt]);
    if (value === null) continue;
    const x = String(row[xAt] ?? '');
    const y = seriesAt >= 0 ? String(row[seriesAt] ?? '') : metric;
    if (!yKeys.includes(y)) yKeys.push(y);
    const point = byX.get(x) ?? { [xKey]: x };
    point[y] = value;
    byX.set(x, point);
  }
  const data = [...byX.values()];
  if (data.length < 2) return null;
  // Period codes sort as text (2026-04-30 < 2026-09-30).
  if (spec.type === 'line' || spec.type === 'area') {
    data.sort((a, b) => String(a[xKey]).localeCompare(String(b[xKey])));
  }
  const unit = spec.unit ? ` (${spec.unit})` : '';
  return {
    chart_type: spec.type as ChartSpec['chart_type'],
    title: `${metric}${unit} theo ${xKey}`,
    x_key: xKey,
    y_keys: yKeys,
    data,
  };
}

/** The question a query step answered (the line of the goal it was planned from). */
function stepQuestion(output: unknown): string | null {
  return isRecord(output) && typeof output.question === 'string' ? output.question : null;
}

interface ResultPart {
  key: string;
  question: string | null;
  summary: string;
  chart: ChartSpec | null;
}

interface StepLike {
  seq: number;
  kind: string;
  status: string;
  summary: string | null;
  output?: unknown;
}

/**
 * What the run found, in order: a query step that ran is one part (its question, sentence and
 * chart); a step whose output has parts (a data-quality audit, worker-agent audit/) is its
 * summary, then each part with its chart.
 */
export function resultParts(steps: StepLike[]): ResultPart[] {
  const out: ResultPart[] = [];
  for (const s of steps) {
    if (s.status !== 'ok' || !s.summary) continue;
    const parts = isRecord(s.output) && Array.isArray(s.output.parts) ? s.output.parts : null;
    if (s.kind === 'query') {
      out.push({
        key: `${s.seq}`,
        question: stepQuestion(s.output),
        summary: s.summary,
        chart: stepChart(s.output),
      });
    } else if (parts) {
      out.push({ key: `${s.seq}`, question: null, summary: s.summary, chart: null });
      parts.forEach((p, i) => {
        if (!isRecord(p) || typeof p.summary !== 'string') return;
        out.push({
          key: `${s.seq}.${i}`,
          question: typeof p.question === 'string' ? p.question : null,
          summary: p.summary,
          chart: stepChart(p),
        });
      });
    }
  }
  return out;
}

/** A quality rule a data audit suggests for its table (worker-agent audit/findings._suggest). */
export interface RuleSuggestion {
  key: string;
  datasetId: string;
  kind: 'not_null' | 'range' | 'unique' | 'in_list';
  column: string;
  params: Record<string, unknown>;
  /** The rules screen's two levels: a high rule blocks reports, the others warn. */
  severity: 'block' | 'warn';
  text: string;
}

const RULE_KINDS = new Set(['not_null', 'range', 'unique', 'in_list']);

/** The rules the run's audits suggest; none exists until a person takes one (AC-06-07-02). */
export function ruleSuggestions(steps: StepLike[]): RuleSuggestion[] {
  const out: RuleSuggestion[] = [];
  for (const s of steps) {
    if (s.status !== 'ok' || !isRecord(s.output)) continue;
    const { dataset_id: datasetId, suggestions } = s.output;
    if (typeof datasetId !== 'string' || !Array.isArray(suggestions)) continue;
    suggestions.forEach((r, i) => {
      if (!isRecord(r) || !RULE_KINDS.has(String(r.kind)) || typeof r.column !== 'string') return;
      out.push({
        key: `${s.seq}.${i}`,
        datasetId,
        kind: r.kind as RuleSuggestion['kind'],
        column: r.column,
        params: isRecord(r.params) ? r.params : {},
        severity: r.severity === 'high' ? 'block' : 'warn',
        text: String(r.text ?? ''),
      });
    });
  }
  return out;
}
