import type { ReactNode } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { useCapabilities } from '../../components/shell/useCapabilities';
import { Button } from '../../design-system/Button';
import { Card, CardLink } from '../../design-system/Card';
import { EmptyState } from '../../design-system/EmptyState';
import { Notice } from '../../design-system/Notice';
import { formatElapsed } from '../../lib/formatVN';
import { getReadiness } from '../../lib/v1/readiness';
import { listPipelines, type Pipeline } from '../../lib/v1/dataPrep';
import { listCatalogMetrics, type CatalogMetric } from '../../lib/v1/metricCatalog';
import { listPeriods, type PeriodSummary } from '../../lib/v1/periods';
import {
  listCollections,
  listSourceRows,
  listUploads,
  type Collection,
} from '../../lib/v1/sources';
import type { Source } from '../../lib/v1/types';
import { useV1, type V1State } from '../../lib/v1/useV1';
import { DataToday } from '../home/DataToday';
import { ReadinessCard } from '../home/ReadinessCard';

/*
 * The data landing is the six doors of the rail, each filled from the list the door itself
 * uses. A space with no source and no upload would show six empty doors, so it shows one next
 * step instead. "Thay đổi gần đây" and "Được hỏi nhiều tuần này" stay off the page: nothing
 * lists them.
 */
const SHOWN = 4;

const PERIOD_STATUS: Record<PeriodSummary['status'], string> = {
  open: 'Đang mở',
  closing: 'Đang chốt',
  locked: 'Đã khoá',
  published: 'Đã nộp',
};

const UPLOAD_STATUS: Record<string, string> = {
  uploaded: 'Đã tải lên',
  analyzed: 'Đã phân tích',
  mapped: 'Đã ánh xạ',
  committed: 'Đã tạo bảng',
  rejected: 'Bị từ chối',
  expired: 'Hết hạn',
};

export default function DataPage() {
  const { navigate } = useAppState();
  // Sources are admin_data's (GET /v1/sources): without it the door would only show a 403 and
  // "Kết nối nguồn" would open a list that refuses. Files and collections stay everyone's.
  const managesSources = useCapabilities().has('admin_data');
  const sources = useV1(['listSourceRows'], managesSources ? listSourceRows : null);
  const uploads = useV1(['listUploads'], listUploads);
  const collections = useV1(['listCollections'], listCollections);
  const pipelines = useV1(['listPipelines'], listPipelines);
  const metrics = useV1(['listCatalogMetrics'], listCatalogMetrics);
  const periods = useV1(['listPeriods'], listPeriods);
  const readiness = useV1(['getReadiness'], getReadiness);
  const live = (sources.data?.items ?? []).filter((source) => source.status !== 'archived');
  const spaceEmpty =
    (!managesSources || sources.data !== undefined) &&
    uploads.data !== undefined &&
    live.length === 0 &&
    uploads.data.items.length === 0;

  return (
    <div className="flex flex-col gap-da-xl px-da-3xl py-da-xl">
      <PageHeader
        title="Dữ liệu"
        description="Ba cửa đưa dữ liệu vào: kho, tệp số, tài liệu. SQL, chỉ số và kỳ chốt làm việc trên dữ liệu đã có."
        actions={
          <>
            <Button onClick={() => navigate('data', 'COLLECTIONS')}>Bộ sưu tập</Button>
            <Button onClick={() => navigate('data', 'UPLOAD')}>Tải tệp</Button>
            {managesSources && (
              <Button kind="primary" onClick={() => navigate('data', 'SOURCES')}>
                Kết nối nguồn
              </Button>
            )}
          </>
        }
      />

      <div className="grid grid-cols-1 gap-da-lg min-[1024px]:grid-cols-2">
        <DataToday sources={sources} onManage={() => navigate('data', 'SOURCES')} />
        <ReadinessCard
          readiness={readiness.data}
          onOpen={(key) => {
            if (key === 'tables') {
              if ((readiness.data?.dictionaryWaiting ?? 0) > 0) navigate('needs-you');
              else navigate('data', 'CATALOG');
            } else if (key === 'metrics') navigate('data', 'METRIC_CATALOG');
            else if (key === 'examples') navigate('data', 'EXAMPLES');
            else navigate('analysis', 'ASK');
          }}
        />
      </div>

      {spaceEmpty ? (
        <EmptyState
          icon="database"
          title="Chưa có dữ liệu trong Data Space này"
          description="Nối một kho, tải một tệp CSV hoặc Excel, hoặc tạo bộ sưu tập cho văn bản."
          action={
            <div className="flex flex-wrap items-center justify-center gap-da-md">
              <Button onClick={() => navigate('data', 'COLLECTIONS')}>Bộ sưu tập</Button>
              <Button onClick={() => navigate('data', 'UPLOAD')}>Tải tệp</Button>
              {managesSources && (
                <Button kind="primary" onClick={() => navigate('data', 'SOURCES')}>
                  Kết nối nguồn
                </Button>
              )}
            </div>
          }
        />
      ) : (
        <>
          {sources.data && (
            <SourceHealth sources={live} onFix={() => navigate('data', 'SOURCES')} />
          )}

          <div className="grid grid-cols-1 gap-da-lg min-[1024px]:grid-cols-2">
            {managesSources && (
              <Door
                title="Nguồn"
                state={sources}
                actionLabel="Kết nối nguồn"
                rows={live.slice(0, SHOWN).map((source) => ({
                  id: source.id,
                  label: source.name,
                  meta: source.status_label,
                  onOpen: () => navigate('data', 'SOURCE', source.id),
                }))}
                onOpen={() => navigate('data', 'SOURCES')}
              />
            )}
            <Door
              title="Tải tệp"
              state={uploads}
              actionLabel="Tải tệp"
              rows={(uploads.data?.items ?? []).slice(0, SHOWN).map((upload) => ({
                id: upload.id,
                label: upload.file_name,
                meta: UPLOAD_STATUS[upload.status] ?? upload.status,
                onOpen: () => navigate('data', 'UPLOAD', upload.id),
              }))}
              onOpen={() => navigate('data', 'UPLOAD')}
            />
            <Door
              title="Bộ sưu tập"
              state={collections}
              actionLabel="Mở bộ sưu tập"
              rows={shownCollections(collections.data?.items ?? []).map((collection) => ({
                id: collection.id,
                label: collection.name,
                meta: collection.status?.text ?? '',
                onOpen: () => navigate('data', 'COLLECTION', collection.id),
              }))}
              onOpen={() => navigate('data', 'COLLECTIONS')}
            />
            <Door
              title="SQL"
              state={pipelines}
              actionLabel="Mở SQL"
              rows={(pipelines.data?.items ?? []).slice(0, SHOWN).map((pipeline) => ({
                id: pipeline.id,
                label: pipeline.name,
                meta: pipelineMeta(pipeline),
                onOpen: () => navigate('data', 'PIPELINE', pipeline.id),
              }))}
              onOpen={() => navigate('data', 'SQL')}
            />
            <Door
              title="Chỉ số"
              state={metrics}
              actionLabel="Mở danh mục chỉ số"
              rows={(metrics.data?.items ?? []).slice(0, SHOWN).map((metric) => ({
                id: metric.id,
                label: metric.name,
                meta: metricMeta(metric),
                onOpen: () => navigate('data', 'METRIC', metric.id),
              }))}
              onOpen={() => navigate('data', 'METRIC_CATALOG')}
            />
            <Door
              title="Kỳ chốt"
              state={periods}
              actionLabel="Mở kỳ chốt"
              rows={(periods.data?.items ?? []).slice(0, SHOWN).map((period) => ({
                id: period.id,
                label: period.code,
                meta: PERIOD_STATUS[period.status],
                onOpen: () => navigate('data', 'PERIOD', period.id),
              }))}
              onOpen={() => navigate('data', 'PERIOD')}
            />
          </div>
        </>
      )}
    </div>
  );
}

function shownCollections(items: Collection[]): Collection[] {
  return items.filter((collection) => !collection.archived).slice(0, SHOWN);
}

function pipelineMeta(pipeline: Pipeline): string {
  return pipeline.output_table ?? `${pipeline.step_count} bước`;
}

function metricMeta(metric: CatalogMetric): string {
  const state = metric.status === 'certified' ? 'Chứng nhận' : 'Nháp';
  return metric.name === metric.code ? state : `${metric.code} · ${state}`;
}

function Door<T>({
  title,
  state,
  actionLabel,
  rows,
  onOpen,
}: {
  title: string;
  state: V1State<T>;
  actionLabel: string;
  rows: { id: string; label: string; meta: string; onOpen: () => void }[];
  onOpen: () => void;
}) {
  let body: ReactNode;
  if (state.error && !state.data) body = <Notice tone="error">{state.error.message}</Notice>;
  else if (!state.data) body = <p className="text-muted-foreground da-body-small">Đang đọc…</p>;
  else if (rows.length === 0) body = <Button onClick={onOpen}>{actionLabel}</Button>;
  else
    body = (
      <ul className="flex flex-col">
        {rows.map((row) => (
          <li key={row.id} className="border-b border-border last:border-b-0">
            <Button
              kind="ghost"
              onClick={row.onOpen}
              className="h-auto w-full items-baseline justify-between gap-da-md py-da-sm text-left"
            >
              <span className="min-w-0 truncate text-foreground da-body-strong">{row.label}</span>
              {row.meta && (
                <span className="shrink-0 text-muted-foreground da-caption">{row.meta}</span>
              )}
            </Button>
          </li>
        ))}
      </ul>
    );
  return (
    <Card title={title} size="sm" action={<CardLink onClick={onOpen}>Mở</CardLink>}>
      {body}
    </Card>
  );
}

/** "11/12 nguồn đúng lịch. DWH bán lẻ ngừng cập nhật từ 02:10 — số liệu bán lẻ có thể cũ 8 giờ." */
function SourceHealth({ sources, onFix }: { sources: Source[]; onFix: () => void }) {
  const late = sources.filter((s) => s.status === 'needs_fix' || (s.late_by_minutes ?? 0) > 0);
  if (sources.length === 0) return null;
  const timed = sources.some((s) => s.late_by_minutes !== undefined && s.late_by_minutes !== null);
  const onTime = timed
    ? `${sources.length - late.length}/${sources.length} nguồn đúng lịch.`
    : `${sources.length - late.length}/${sources.length} nguồn không báo lỗi kết nối.`;
  if (late.length === 0)
    return (
      <Notice tone={timed ? 'success' : 'info'}>
        {onTime}
        {timed ? '' : ' Độ trễ cập nhật của từng nguồn chưa được đo.'}
      </Notice>
    );
  const first = late[0];
  const since = first.last_refreshed_at
    ? new Date(first.last_refreshed_at).toLocaleTimeString('vi-VN', {
        hour: '2-digit',
        minute: '2-digit',
      })
    : null;
  const stale = first.late_by_minutes
    ? ` — số liệu có thể cũ ${formatElapsed(first.late_by_minutes * 60)}`
    : '';
  return (
    <Notice tone="warning" action={<Button onClick={onFix}>Sửa kết nối</Button>}>
      {onTime} {first.name} {first.status === 'needs_fix' ? 'cần sửa kết nối' : 'ngừng cập nhật'}
      {since ? ` từ ${since}` : ''}
      {stale}.{late.length > 1 ? ` Còn ${late.length - 1} nguồn khác cần xem.` : ''}
    </Notice>
  );
}
