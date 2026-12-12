import type { EvidenceRun, MetricProvenance, ResultSet } from './types';

/** The grid shows this many rows before the person asks for the rest (AC-01-01-08). */
export const PREVIEW_ROWS = 50;

function metricOf(result: ResultSet): MetricProvenance | null | undefined {
  const metric = result.provenance.metric;
  if (!metric || metric.certified != null) return metric;
  // Compiled from the layer, but not a certified metric: the answer says so.
  if (result.provenance.generated_by === 'semantic_layer' && result.trust === 'EXPLORATORY') {
    return { ...metric, certified: false };
  }
  return metric;
}

/** Compatibility adapter for evidence widgets. Query rows always come from
 * `__result_set`; `__evidence.runs` is no longer the table source of truth. */
export function resultSetToEvidenceRun(result: ResultSet): EvidenceRun {
  const provenance = result.provenance;
  const preview = result.rows_preview.slice(0, PREVIEW_ROWS);
  const freshness = provenance.freshness
    ? {
        ...provenance.freshness,
        tables: provenance.freshness.tables?.length
          ? provenance.freshness.tables
          : provenance.tables.map(table => ({ table })),
      }
    : provenance.tables.length
      ? { status: 'unknown', tables: provenance.tables.map(table => ({ table })) }
      : null;

  return {
    id: result.result_id,
    kind: provenance.engine === 'pandas' ? 'pandas' : 'sql',
    db_name: provenance.connection_id,
    db_type: provenance.engine,
    sql: provenance.sql ?? '',
    sql_hash: provenance.sql_hash,
    executed_at: provenance.executed_at,
    watermark: provenance.watermark,
    row_count: result.row_count,
    generated_by: provenance.generated_by,
    trust: result.trust,
    metric: metricOf(result),
    provenance: freshness,
    truncation: provenance.truncation,
    aggregation: provenance.aggregation,
    columns: result.columns.map(column => column.name),
    column_units: Object.fromEntries(
      result.columns.filter(column => column.unit).map(column => [column.name, column.unit as string]),
    ),
    rows: preview,
    rows_capped: result.row_count > preview.length,
    result_warnings: result.warnings,
    stats: result.stats,
    citation_index: result.citation_index ?? undefined,
    export: result.full_rows_available
      ? {
          result_id: result.result_id,
          preview_rows: preview.length,
          total_rows: result.row_count,
          full_available: true,
          xlsx_available: true,
          file_name: `ask-result-${result.result_id.slice(0, 8)}.xlsx`,
          sheets: ['Dữ liệu', 'Nguồn'],
        }
      : undefined,
  };
}
