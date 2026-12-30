import { Checkbox } from '../../design-system/Checkbox';
import { Notice } from '../../design-system/Notice';
import { Table } from '../../design-system/Table';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { formatNumber } from '../../lib/formatVN';
import type { ConnectionTest } from '../../lib/v1/sources';

export const schemaOf = (table: string) => table.split('.')[0];

/** Step 4: the source's tables, ticked to be used. */
export function ChooseTables({
  tables,
  skipped,
  chosen,
  onToggle,
}: {
  tables: ConnectionTest['tables'];
  /** The tables the scan could not read. */
  skipped: string[];
  chosen: Set<string>;
  onToggle: (name: string, on: boolean) => void;
}) {
  const read = [...new Set(tables.map((t) => schemaOf(t.name)))];
  const view = useTableView(tables, {
    search: (table) => `${table.name} ${table.description ?? ''}`,
    filters: [
      ...(read.length > 1
        ? [
            {
              id: 'schema',
              label: 'Schema',
              value: (t: ConnectionTest['tables'][number]) => schemaOf(t.name),
            },
          ]
        : []),
      {
        id: 'personal',
        label: 'Dữ liệu cá nhân',
        value: (table) => (table.personal_data ? 'Có' : 'Không'),
      },
    ],
    sorts: [
      { id: 'name', value: (table) => table.name },
      { id: 'rows', value: (table) => table.estimated_rows },
    ],
  });
  return (
    <div className="flex flex-col gap-da-lg px-da-3xl pt-[20px]">
      <div className="flex items-center gap-[10px]">
        <h2 className="text-foreground da-heading-3">Chọn bảng sẽ dùng</h2>
        <span className="text-muted-foreground da-caption">
          {tables.length} bảng trong {read.join(', ')} · đã chọn {chosen.size}
        </span>
      </div>
      {skipped.length > 0 && (
        <Notice>
          Chưa đọc được {skipped.length} bảng: {skipped.slice(0, 5).join(', ')}
          {skipped.length > 5 && '…'}. Các bảng này không chọn được.
        </Notice>
      )}
      {tables.length === 0 && (
        <p className="text-muted-foreground da-body-small">
          Lượt quét không thấy bảng nào trong schema đã chọn.
        </p>
      )}
      {tables.length > 0 && (
        <>
          <TableToolbar view={view} placeholder="Tìm bảng…" searchLabel="Tìm bảng" />
          <Table className="w-full border-collapse">
            <thead>
              <tr className="border-b border-border text-left text-muted-foreground da-caption">
                <SortableTh view={view} column="name" className="px-da-lg py-da-md font-normal">
                  Bảng
                </SortableTh>
                <SortableTh
                  view={view}
                  column="rows"
                  className="w-[160px] px-da-md py-da-md font-normal"
                >
                  Dòng
                </SortableTh>
              </tr>
            </thead>
            <tbody>
              {view.rows.map((table) => (
                <tr key={table.name} className="border-b border-border">
                  <td className="px-da-lg py-[9px]">
                    <Checkbox
                      checked={chosen.has(table.name)}
                      onChange={(on) => onToggle(table.name, on)}
                    >
                      <span className="flex flex-col gap-[2px]">
                        <span className="text-foreground da-mono">{table.name}</span>
                        {table.description && (
                          <span className="text-muted-foreground da-caption">
                            {table.description}
                          </span>
                        )}
                      </span>
                    </Checkbox>
                  </td>
                  <td className="px-da-md py-[9px] text-muted-foreground da-mono">
                    ~{formatNumber(table.estimated_rows)} dòng
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
          <TablePager view={view} />
        </>
      )}
    </div>
  );
}
