import { useState } from 'react';
import { Button } from '../../../../design-system/Button';
import { Dialog } from '../../../../design-system/Dialog';
import { Icon } from '../../../../design-system/Icon';
import { Menu } from '../../../../design-system/Menu';
import { Popover } from '../../../../design-system/Popover';
import { cn } from '../../../../lib/utils';
import { ChartRenderer } from '../../components/ChartRenderer';
import { DataGrid } from '../../components/DataGrid';
import type { ReadingChip } from '../../interpretation';
import type { ChartSpec } from '../../types';
import { RunSql } from '../RunSql';

/*
 * The answer's result as one card: the chart or its table (a toggle), and a toolbar —
 * "Mở trong Khám phá" puts its reading on Khám phá's shelves (E3), "SQL" opens the SQL that ran
 * (design C8, first labelled "Khám phá", renamed so the two do not share a name), "Xem" the card
 * full size, "Bộ lọc n" the
 * filters the answer applied, read-only (C7: changing one is a follow-up question, so no
 * un-governed figure appears inside an answer), and "…" for CSV and saving to a session.
 */

type View = 'chart' | 'table';

export function ResultCard({
  title,
  chart,
  columns,
  rows,
  rowCount,
  reading,
  queryRunId,
  onExportCsv,
  onSaveToSession,
  onPick,
  onOpenExplore,
  selected,
  subtitle,
}: {
  /** The point picked on the chart, kept marked on it (E3). */
  selected?: string | null;
  title: string;
  /** One line under the title: the reading the server computed from the drawn rows (E2). */
  subtitle?: string;
  chart: ChartSpec | null;
  columns: string[];
  rows: Record<string, unknown>[];
  rowCount: number | null;
  reading: ReadingChip[];
  queryRunId: string | null;
  onExportCsv?: () => void;
  onSaveToSession?: () => void;
  /** A bar or point picked on the chart: the member to drill into (DrillPicker). */
  onPick?: (category: string) => void;
  /** Absent when the result is not a certified metric's: Khám phá has nothing else to open. */
  onOpenExplore?: () => void;
}) {
  const [view, setView] = useState<View>(chart ? 'chart' : 'table');
  const [full, setFull] = useState(false);
  const [explore, setExplore] = useState(false);
  const filters = reading.filter((chip) => chip.label !== 'Chỉ số');
  const menu = [
    ...(onExportCsv
      ? [{ label: 'Tải CSV', icon: 'download' as const, onSelect: onExportCsv }]
      : []),
    ...(onSaveToSession
      ? [{ label: 'Lưu vào phiên', icon: 'bookmark' as const, onSelect: onSaveToSession }]
      : []),
  ];

  const body = (big: boolean) =>
    view === 'chart' && chart ? (
      <div className={big ? 'h-[480px]' : 'h-[280px]'}>
        <ChartRenderer spec={chart} onPick={onPick} selected={selected} />
      </div>
    ) : (
      <DataGrid
        columns={columns}
        rows={rows}
        rowCount={rowCount}
        title={title}
        pageSize={big ? 20 : 8}
      />
    );

  const toolButton =
    'h-auto gap-[4px] rounded-sm px-da-sm py-[3px] text-muted-foreground da-body-small';

  return (
    <section
      aria-label={`Kết quả: ${title}`}
      className="flex flex-col gap-da-sm rounded-lg border border-border bg-card p-da-md"
    >
      <header className="flex flex-wrap items-center gap-da-sm">
        <h3 className="m-0 min-w-0 flex-1 truncate text-foreground da-body-strong">{title}</h3>
        {chart && (
          <div
            role="tablist"
            aria-label="Cách hiển thị"
            className="inline-flex rounded-md border border-border p-[2px]"
          >
            {(['chart', 'table'] as const).map((v) => (
              <button
                key={v}
                type="button"
                role="tab"
                aria-selected={view === v}
                onClick={() => setView(v)}
                className={cn(
                  'rounded-sm px-da-sm py-[2px] da-caption',
                  view === v ? 'bg-accent text-primary' : 'text-muted-foreground',
                )}
              >
                {v === 'chart' ? 'Biểu đồ' : 'Bảng'}
              </button>
            ))}
          </div>
        )}
        {onOpenExplore && (
          <Button
            kind="ghost"
            size="sm"
            icon="compare"
            className={toolButton}
            onClick={onOpenExplore}
          >
            Mở trong Khám phá
          </Button>
        )}
        {queryRunId && (
          <Button
            kind="ghost"
            size="sm"
            icon="search"
            className={toolButton}
            onClick={() => setExplore(true)}
          >
            SQL
          </Button>
        )}
        <Button
          kind="ghost"
          size="sm"
          icon="external-link"
          className={toolButton}
          onClick={() => setFull(true)}
        >
          Xem
        </Button>
        {filters.length > 0 && (
          <Popover
            label="Bộ lọc của câu trả lời"
            trigger={
              <>
                <Icon name="filter" size={14} /> Bộ lọc {filters.length}
              </>
            }
            triggerClassName={toolButton}
            className="w-64"
          >
            <ul className="m-0 flex list-none flex-col gap-da-xs p-0 da-body-small">
              {filters.map((chip) => (
                <li key={chip.key} className="flex justify-between gap-da-md">
                  <span className="text-muted-foreground">{chip.label}</span>
                  <span className="text-foreground">{chip.value}</span>
                </li>
              ))}
            </ul>
            <p className="m-0 mt-da-sm text-muted-foreground da-caption">
              Muốn đổi bộ lọc, hãy hỏi tiếp.
            </p>
          </Popover>
        )}
        {menu.length > 0 && <Menu label="Thêm thao tác với kết quả" items={menu} />}
      </header>
      {subtitle && <p className="m-0 text-muted-foreground da-body-small">{subtitle}</p>}
      {body(false)}
      <Dialog open={full} title={title} size="lg" onClose={() => setFull(false)}>
        {body(true)}
      </Dialog>
      {queryRunId && (
        <Dialog
          open={explore}
          title="Truy vấn của câu trả lời"
          size="lg"
          onClose={() => setExplore(false)}
        >
          {explore && <RunSql queryRunId={queryRunId} />}
        </Dialog>
      )}
    </section>
  );
}
