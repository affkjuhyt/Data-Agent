import { useAppState } from '../../AppStateContext';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { Notice } from '../../design-system/Notice';
import { StatusDot } from '../../design-system/StatusDot';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { formatNumber, formatTime } from '../../lib/formatVN';
import { getSource, type SourceRow } from '../../lib/v1/sources';
import { useV1 } from '../../lib/v1/useV1';
import { dataSpacesText, freshnessText, modeLabel, sourceTone } from './sourceFormat';

/*
 * The right-hand inspector: the source stays selected on this screen, the way DeepEye keeps a
 * datasource open beside the list. The full page (tables, drift, the connect form) is one step
 * further; asking uses the same ?q= handoff as the home bar.
 */
export function SourceInspector({
  source,
  onCheck,
  checking,
}: {
  source: SourceRow;
  onCheck: () => void;
  checking: boolean;
}) {
  const { navigate } = useAppState();
  const detail = useV1(['getSource', source.id], () => getSource(source.id));
  const tone = sourceTone(source);
  const ask = () => {
    const question = `Nguồn ${source.name} đang có những bảng nào, và dữ liệu mới đến đâu?`;
    window.history.replaceState(null, '', `/analysis/ask?q=${encodeURIComponent(question)}`);
    navigate('analysis', 'ASK');
  };

  return (
    <aside
      aria-label="Chi tiết nguồn"
      className="flex min-w-0 flex-1 flex-col gap-da-lg rounded-lg border border-border bg-card p-da-lg"
    >
      <div className="flex flex-col gap-da-sm">
        <div className="flex flex-wrap items-center gap-da-md">
          <h2 className="text-foreground da-heading-2">{source.name}</h2>
          <StatusDot tone={tone}>{source.status_label}</StatusDot>
        </div>
        <p className="text-muted-foreground da-caption">
          {source.connector_label} · {modeLabel(source)} · {freshnessText(source)} ·{' '}
          {dataSpacesText(source)}
        </p>
        {source.endpoint && (
          <p className="truncate text-muted-foreground da-mono">{source.endpoint}</p>
        )}
      </div>
      {source.status_reason && (tone === 'error' || tone === 'warning') && (
        <Notice tone={tone}>{source.status_reason}</Notice>
      )}
      <div className="flex flex-wrap gap-da-sm">
        <Button kind="primary" onClick={ask}>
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
            <ul className="flex flex-col divide-y divide-border">
              {data.tables.map((table) => (
                <li key={table.id}>
                  <button
                    type="button"
                    onClick={() => navigate('data', 'TABLE', table.id)}
                    className="flex w-full flex-col items-start gap-[2px] py-da-sm text-left hover:bg-subtle"
                  >
                    <span className="text-foreground da-mono">{table.name}</span>
                    <span className="text-muted-foreground da-caption">
                      {[
                        table.description,
                        table.row_count === null ? null : `${formatNumber(table.row_count)} dòng`,
                        table.column_count === null ? null : `${table.column_count} cột`,
                        table.refreshed_at ? formatTime(table.refreshed_at) : null,
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )
        }
      </AsyncRegion>
    </aside>
  );
}
