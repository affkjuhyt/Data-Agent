import { ChartRenderer } from '../ask/components/ChartRenderer';
import type { ChartSpec } from '../ask/types';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { formatCell } from '../../lib/formatVN';
import { getTileData } from '../../lib/v1/sessions';

/** What a tile's snapshot reads back; sessions.ts keeps the type to itself. */
type TileData = NonNullable<Awaited<ReturnType<typeof getTileData>>>;
import { useV1 } from '../../lib/v1/useV1';
import { Table } from '../../design-system/Table';

/*
 * A query tile drawn from its latest snapshot (AN-11: a board looks like a board). x is the first
 * column, the measures every column whose values are all numbers, as the worker's chart check
 * reads a chart tile (tiles.py); a time-like x is a line. A chart the check blocked, or rows with
 * no measure, are shown as a short table.
 */
const ROWS_SHOWN = 8;
const PERIOD = /^\d{4}(-\d{2}(-\d{2})?|-Q[1-4])?$/;

const isNumber = (v: unknown) =>
  typeof v === 'number' || (typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v)));

export function tileChart(title: string, columns: string[], rows: unknown[][]): ChartSpec | null {
  if (columns.length < 2 || rows.length < 2) return null;
  const measures = columns.filter(
    (_, i) =>
      i > 0 &&
      rows.every((r) => r[i] === null || isNumber(r[i])) &&
      rows.some((r) => r[i] !== null),
  );
  if (measures.length === 0) return null;
  const x = columns[0];
  return {
    chart_type: rows.every((r) => PERIOD.test(String(r[0] ?? ''))) ? 'line' : 'bar',
    title,
    x_key: x,
    y_keys: measures,
    data: rows.map((r) =>
      Object.fromEntries(
        columns.map((c, i) => [c, measures.includes(c) && r[i] !== null ? Number(r[i]) : r[i]]),
      ),
    ),
  };
}

export function TileResult({
  tileId,
  snapshotId = null,
  title,
}: {
  tileId: string;
  /** The tile's latest snapshot: a re-run's new one reads the new result. */
  snapshotId?: string | null;
  title: string;
}) {
  const data = useV1(['getTileData', tileId, snapshotId], () => getTileData(tileId));
  return (
    <AsyncRegion state={data} what="kết quả của ô" skeletonRows={2}>
      {(result) => (result ? <TileDrawing result={result} title={title} /> : null)}
    </AsyncRegion>
  );
}

function TileDrawing({ result, title }: { result: TileData; title: string }) {
  if (!result.readable) {
    return (
      <p className="m-0 text-muted-foreground da-caption">
        Kết quả do người khác chạy: làm mới phiên để xem số theo quyền của bạn.
      </p>
    );
  }
  const spec = result.drawable ? tileChart(title, result.columns, result.rows) : null;
  if (spec) {
    return (
      <div className="h-[220px] w-full">
        <ChartRenderer spec={spec} />
      </div>
    );
  }
  return (
    <Table className="w-full border-collapse da-caption">
      <thead>
        <tr className="border-b border-border text-left text-muted-foreground">
          {result.columns.map((c) => (
            <th key={c} className="px-da-sm py-da-xs font-normal">
              {c}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {result.rows.slice(0, ROWS_SHOWN).map((r, i) => (
          <tr key={i} className="border-b border-border">
            {r.map((v, j) => (
              <td key={j} className="px-da-sm py-da-xs text-foreground tabular-nums">
                {formatCell(v, result.columns[j])}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
