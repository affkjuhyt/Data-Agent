import { Button } from '../../design-system/Button';
import { MatrixTable } from '../../design-system/tableView';
import type { ExploreRows } from '../../lib/v1/explore';

export function DetailRows({ rows, onBack }: { rows: ExploreRows; onBack: () => void }) {
  return (
    <section aria-label="Dòng gốc" className="flex flex-col gap-da-md">
      <div className="flex items-center gap-da-md">
        <p className="flex-1 text-muted-foreground da-caption">
          {rows.total === null
            ? `${rows.rows.length.toLocaleString('vi-VN')} dòng đầu`
            : `${rows.total.toLocaleString('vi-VN')} dòng`}
        </p>
        <Button size="sm" onClick={onBack}>
          Quay lại biểu đồ
        </Button>
      </div>
      <MatrixTable
        columns={rows.columns}
        rows={rows.rows}
        className="w-full border-separate border-spacing-0"
        searchLabel="Tìm dòng gốc"
      />
    </section>
  );
}
