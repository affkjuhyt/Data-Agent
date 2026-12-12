import { describe, expect, it } from 'vitest';
import { PREVIEW_ROWS, resultSetToEvidenceRun } from './resultSets';
import type { ResultSet } from './types';

function result(rows: number, trust: ResultSet['trust'] = 'GOVERNED'): ResultSet {
  return {
    result_id: 'r1',
    kind: 'table',
    columns: [{ name: 'vung', type: 'text' }],
    row_count: rows,
    rows_preview: Array.from({ length: rows }, (_, i) => ({ vung: i })),
    stats: {},
    provenance: {
      connection_id: 'src',
      engine: 'postgres',
      tables: [],
      executed_at: '2026-09-30T00:00:00Z',
      generated_by: 'semantic_layer',
      metric: { metric: 'npl_ratio@4' },
    },
    trust,
    warnings: [],
    full_rows_available: false,
  };
}

describe('resultSetToEvidenceRun', () => {
  it('AC-01-01-08 previews 50 rows when the result is longer', () => {
    const run = resultSetToEvidenceRun(result(120));
    expect(PREVIEW_ROWS).toBe(50);
    expect(run.rows).toHaveLength(50);
    expect(run.rows_capped).toBe(true);
    expect(run.row_count).toBe(120);
  });

  it('AC-01-01-07 an uncertified metric says it has no approved definition', () => {
    const run = resultSetToEvidenceRun(result(1, 'EXPLORATORY'));
    expect(run.metric?.certified).toBe(false);
  });
});
