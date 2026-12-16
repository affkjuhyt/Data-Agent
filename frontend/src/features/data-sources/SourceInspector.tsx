import { X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { formatNumber, formatPercent, formatTime } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import {
  getSource,
  getTableProfile,
  type ColumnProfile,
  type SourceRow,
  type SourceTable,
} from '../../lib/v1/sources';
import { useV1 } from '../../lib/v1/useV1';
import { askAbout, tableQuestion } from './askAbout';
import { dataSpacesText, freshnessText, modeLabel, sourceTone } from './sourceFormat';

/*
 * The panel beside the list (pattern A). The full page (tables, drift, the connect form) is one
 * step further; asking uses the same ?q= handoff as the home bar.
 */
export function SourceInspector({
  source,
  onCheck,
  checking,
  onClose,
}: {
  source: SourceRow;
  onCheck: () => void;
  checking: boolean;
  onClose: () => void;
}) {
  const { navigate } = useAppState();
  // Under 1280px the panel covers the table: focus goes in with it, and Esc closes it.
  const panelRef = useRef<HTMLElement>(null);
  useEffect(() => panelRef.current?.focus(), [source.id]);
  // Not the previous source's answer while this one loads: its tables would sit under this
  // source's header.
  const detail = useV1(['getSource', source.id], () => getSource(source.id), {
    keepPrevious: false,
  });
  const tone = sourceTone(source);
  const ask = (table?: SourceTable) =>
    askAbout(
      navigate,
      table
        ? tableQuestion(table.name, source.name)
        : `Nguồn ${source.name} đang có những bảng nào, và dữ liệu mới đến đâu?`,
    );

  return (
    <aside
      aria-label="Chi tiết nguồn"
      ref={panelRef}
      tabIndex={-1}
      onKeyDown={(event) => {
        if (event.key === 'Escape') onClose();
      }}
      className="flex w-[420px] shrink-0 flex-col gap-4 overflow-y-auto border-l border-border bg-card p-4 max-[1279px]:fixed max-[1279px]:inset-y-12 max-[1279px]:right-0 max-[1279px]:z-[var(--z-drawer)] max-[1279px]:shadow-lg max-[767px]:w-full"
    >
      <div className="flex flex-col gap-1">
        <div className="flex items-center gap-2">
          <h2 className="min-w-0 flex-1 truncate text-[16px] font-semibold leading-6">
            {source.name}
          </h2>
          <StatusChip tone={tone}>{source.status_label}</StatusChip>
          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng chi tiết"
            className="inline-flex size-8 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
          >
            <X className="size-4" strokeWidth={1.5} aria-hidden />
          </button>
        </div>
        <dl className="grid grid-cols-[112px_1fr] gap-x-3 gap-y-1 text-[13px]">
          <dt className="text-muted-foreground">Loại kết nối</dt>
          <dd>{source.connector_label}</dd>
          <dt className="text-muted-foreground">Cách đọc</dt>
          <dd>
            {modeLabel(source)}, {freshnessText(source)}
          </dd>
          <dt className="text-muted-foreground">Data Space</dt>
          <dd>{dataSpacesText(source)}</dd>
        </dl>
        {source.endpoint && (
          <p className="truncate text-muted-foreground da-mono">{source.endpoint}</p>
        )}
      </div>
      {source.status_reason && (tone === 'error' || tone === 'warning') && (
        <Notice tone={tone}>{source.status_reason}</Notice>
      )}
      <div className="flex flex-wrap gap-da-sm">
        <Button kind="primary" onClick={() => ask()}>
          Hỏi nguồn này
        </Button>
        <Button kind="secondary" onClick={onCheck} loading={checking}>
          Kiểm tra kết nối
        </Button>
        <Button kind="ghost" onClick={() => navigate('data', 'SOURCE', source.id)}>
          Mở trang nguồn
        </Button>
        {source.drift_id && (
          <Button kind="ghost" onClick={() => navigate('data', 'DRIFT', source.drift_id!)}>
            Duyệt thay đổi cấu trúc
          </Button>
        )}
      </div>
      <AsyncRegion state={detail} what="bảng của nguồn" skeletonRows={4}>
        {(data) =>
          data.tables.length === 0 ? (
            <EmptyState
              icon="table"
              title="Chưa có bảng nào"
              description="Bảng hiện ở đây sau khi nguồn được kiểm tra và bạn chọn dữ liệu để dùng."
            />
          ) : (
            <SourceTables
              tables={data.tables}
              onAsk={ask}
              onOpen={(id) => navigate('data', 'TABLE', id)}
            />
          )
        }
      </AsyncRegion>
    </aside>
  );
}

function SourceTables({
  tables,
  onAsk,
  onOpen,
}: {
  tables: SourceTable[];
  onAsk: (table: SourceTable) => void;
  onOpen: (id: string) => void;
}) {
  const [picked, setPicked] = useState(tables[0]?.id ?? null);
  const table = tables.find((item) => item.id === picked) ?? tables[0];
  const profile = useV1(
    ['getTableProfile', table?.id],
    table ? () => getTableProfile(table.id) : null,
  );
  return (
    <div className="flex flex-col gap-da-lg">
      <ul className="flex flex-col divide-y divide-border">
        {tables.map((item) => (
          <li key={item.id}>
            <Button
              kind="ghost"
              aria-pressed={item.id === table?.id}
              onClick={() => setPicked(item.id)}
              className={cn(
                'h-auto w-full flex-col items-start gap-[2px] px-0 py-da-sm text-left',
                item.id === table?.id && 'bg-subtle',
              )}
            >
              <span className="text-foreground da-mono">{item.name}</span>
              <span className="text-muted-foreground da-caption">
                {[
                  item.enabled ? null : 'Chưa bật — agent không đọc bảng này',
                  item.description,
                  item.row_count === null ? null : `${formatNumber(item.row_count)} dòng`,
                  item.column_count === null ? null : `${item.column_count} cột`,
                  item.refreshed_at ? formatTime(item.refreshed_at) : null,
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </span>
            </Button>
          </li>
        ))}
      </ul>
      {table && (
        <div className="flex flex-col gap-da-md">
          <div className="flex flex-wrap gap-da-sm">
            <Button kind="primary" onClick={() => onAsk(table)}>
              Hỏi bảng này
            </Button>
            <Button kind="ghost" onClick={() => onOpen(table.id)}>
              Mở hồ sơ bảng
            </Button>
          </div>
          <AsyncRegion state={profile} what="cột của bảng" skeletonRows={3}>
            {(data) =>
              data.columns.length === 0 ? (
                <p className="text-muted-foreground da-body-small">Bảng chưa có hồ sơ cột.</p>
              ) : (
                <ul
                  aria-label={`Cột của ${table.name}`}
                  className="flex flex-col divide-y divide-border"
                >
                  {data.columns.map((column) => (
                    <ColumnRow key={column.name} column={column} />
                  ))}
                </ul>
              )
            }
          </AsyncRegion>
        </div>
      )}
    </div>
  );
}

function ColumnRow({ column }: { column: ColumnProfile }) {
  return (
    <li className="flex flex-col gap-[2px] py-da-sm">
      <span className="flex flex-wrap items-baseline gap-da-sm">
        <span className="text-foreground da-mono">{column.name}</span>
        <span className="text-muted-foreground da-caption">{column.data_type}</span>
      </span>
      <span className={cn('da-caption', column.warn ? 'text-warning' : 'text-muted-foreground')}>
        {[
          column.null_ratio === null ? null : `trống ${formatPercent(column.null_ratio)}`,
          column.distinct === 'unique'
            ? 'mỗi dòng một giá trị'
            : column.distinct === null
              ? null
              : `${formatNumber(column.distinct)} giá trị`,
          column.histogram_note,
          column.note,
        ]
          .filter(Boolean)
          .join(' · ')}
      </span>
    </li>
  );
}
