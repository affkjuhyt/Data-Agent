import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { StatusChip } from '../../design-system/StatusChip';
import { useToast } from '../../design-system/Toast';
import { Tooltip } from '../../design-system/Tooltip';
import { formatDate, formatTime } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import {
  getAcquireSummary,
  listCrawlSources,
  runCrawlSource,
  type CrawlHealth,
  type CrawlSource,
  type ReviewGate,
} from '../../lib/v1/crawl';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { LinkButton } from '../../components/shell/AppLink';
import { Table } from '../../design-system/Table';

/*
 * "P14 · Nguồn thu thập · Danh sách" (2389:14334, UC-14-01, UC-14-06): every external source the
 * Agent Thu thập collects from. Four figures (sources collecting, random-sample accuracy, records
 * waiting for review, the latest consolidated data), then one row per source with its format,
 * schedule, health, last run, accuracy, queue and review gate. A row is selected to run it now;
 * its name opens the source.
 */
type Tone = 'success' | 'warning' | 'error' | 'info' | 'neutral';

const HEALTH: Record<CrawlHealth, Tone> = {
  on_schedule: 'success',
  drift_quarantined: 'warning',
  blocked: 'error',
  pending_schema: 'info',
  paused: 'neutral',
};

const GATE: Record<ReviewGate, string> = {
  auto: 'Tự động',
  exceptions: 'Duyệt ngoại lệ',
  all: 'Duyệt hết',
};

const pct = (n: number) => (n === 100 ? '100%' : `${n.toFixed(1).replace('.', ',')}%`);

export default function CrawlSourcesPage() {
  const { navigate } = useAppState();
  const sources = useV1(['listCrawlSources'], listCrawlSources);
  const summary = useV1(['getAcquireSummary'], getAcquireSummary);
  const latest = summary.data?.latest_dataset ?? null;
  const mergeRunId = latest?.consolidation_run_id ?? null;
  const toast = useToast();
  const [selected, setSelected] = useState<string>();

  const items = sources.data?.items ?? [];
  const view = useTableView(items, {
    search: (s) =>
      `${s.name} ${s.scope_text} ${s.format_label} ${s.schedule_text} ${s.health_text}`,
    filters: [{ id: 'gate', label: 'Cổng duyệt', value: (s) => GATE[s.review_gate] }],
    sorts: [
      { id: 'name', value: (s) => s.name },
      { id: 'format', value: (s) => s.format_label },
      { id: 'schedule', value: (s) => s.schedule_text },
      { id: 'health', value: (s) => s.health_text },
      { id: 'last', value: (s) => s.last_run_text },
      { id: 'accuracy', value: (s) => s.sample_accuracy_pct },
      { id: 'pending', value: (s) => s.pending_review },
      { id: 'gate', value: (s) => GATE[s.review_gate] },
    ],
    pageSize: 50,
  });
  const chosen = items.find((s) => s.id === selected);
  const count = (h: CrawlHealth) => items.filter((s) => s.health === h).length;

  const runNow = useV1Mutation(
    (source: { id: string; name: string }) => runCrawlSource(source.id),
    {
      onSuccess: (_, source) => toast({ tone: 'info', message: `Đang thu ${source.name}` }),
      onError: (e) => toast({ tone: 'error', message: `Không chạy được: ${e.message}` }),
    },
  );

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Thu thập ngoài']}
        title="Nguồn thu thập"
        description={
          sources.data
            ? [
                `${items.length} nguồn`,
                `${count('on_schedule')} đúng lịch`,
                `${count('drift_quarantined')} đổi cấu trúc`,
                `${count('blocked')} bị chặn`,
                `${items.reduce((n, s) => n + s.pending_review, 0)} bản ghi chờ duyệt`,
              ].join(' · ')
            : undefined
        }
        actions={
          <>
            {chosen ? (
              <Button loading={runNow.pending} onClick={() => runNow.run(chosen)}>
                Chạy ngay
              </Button>
            ) : (
              <Tooltip content="Chọn một nguồn trong bảng để chạy ngay.">
                <Button disabled>Chạy ngay</Button>
              </Tooltip>
            )}
            <LinkButton area="data" page="CRAWL_NEW" kind="primary">
              Thêm nguồn thu thập
            </LinkButton>
          </>
        }
      />
      <div className="flex flex-col gap-da-xl px-da-3xl pb-da-2xl pt-da-xl">
        {summary.data && (
          <div className="flex gap-da-xl max-[1023px]:flex-wrap">
            <Stat
              label="Nguồn đang thu"
              value={`${summary.data.active} / ${summary.data.total}`}
              note={`${summary.data.paused} tạm ngưng · ${summary.data.blocked} bị chặn`}
              tone="warning"
              foot={summary.data.last_agent_run_text}
            />
            <Stat
              label="Độ chính xác mẫu ngẫu nhiên"
              value={
                summary.data.sample_accuracy_pct === null
                  ? '—'
                  : pct(summary.data.sample_accuracy_pct)
              }
              note={summary.data.sample_text}
              tone="success"
            />
            <Stat
              label="Bản ghi chờ duyệt"
              value={String(summary.data.pending_records)}
              note={`${summary.data.blocking_records} mục chặn phát hành`}
              tone="warning"
              foot="Hàng duyệt dữ liệu thu thập"
            />
            {latest && (
              <Stat
                label="Dữ liệu hợp nhất mới nhất"
                value={`${formatDate(latest.published_at).slice(0, 5)} ${formatTime(latest.published_at)}`}
                note={latest.title}
                foot={latest.detail}
                action={
                  mergeRunId
                    ? {
                        label: 'Lượt hợp nhất kế tiếp',
                        onClick: () => navigate('data', 'CRAWL_MERGE', mergeRunId),
                      }
                    : undefined
                }
              />
            )}
          </div>
        )}
        <AsyncRegion state={sources} what="nguồn thu thập" skeletonRows={6}>
          {() => (
            <>
              <TableToolbar
                view={view}
                placeholder="Tìm nguồn thu thập…"
                searchLabel="Tìm nguồn thu thập"
              />
              <Table className="w-full border-collapse overflow-hidden rounded-md border border-border">
                <thead>
                  <tr className="border-b border-border bg-subtle text-left text-muted-foreground da-caption">
                    <SortableTh
                      view={view}
                      column="name"
                      className="w-[260px] px-da-lg py-da-md font-normal"
                    >
                      Nguồn
                    </SortableTh>
                    <SortableTh
                      view={view}
                      column="format"
                      className="px-da-lg py-da-md font-normal"
                    >
                      Định dạng
                    </SortableTh>
                    <SortableTh
                      view={view}
                      column="schedule"
                      className="px-da-lg py-da-md font-normal"
                    >
                      Lịch
                    </SortableTh>
                    <SortableTh
                      view={view}
                      column="health"
                      className="w-[190px] px-da-lg py-da-md font-normal"
                    >
                      Trạng thái
                    </SortableTh>
                    <SortableTh view={view} column="last" className="px-da-lg py-da-md font-normal">
                      Lần thu cuối
                    </SortableTh>
                    <SortableTh
                      view={view}
                      column="accuracy"
                      className="w-[80px] px-da-lg py-da-md font-normal"
                    >
                      Chính xác
                    </SortableTh>
                    <SortableTh
                      view={view}
                      column="pending"
                      className="w-[56px] px-da-lg py-da-md font-normal"
                    >
                      Chờ
                    </SortableTh>
                    <SortableTh
                      view={view}
                      column="gate"
                      className="w-[120px] px-da-lg py-da-md font-normal"
                    >
                      Cổng duyệt
                    </SortableTh>
                  </tr>
                </thead>
                <tbody>
                  {view.rows.map((s) => (
                    <SourceRow
                      key={s.id}
                      source={s}
                      selected={s.id === selected}
                      onSelect={() => setSelected(s.id === selected ? undefined : s.id)}
                      onOpen={() => navigate('data', 'CRAWL_SOURCE', s.id)}
                      onOpenDrift={(driftId) => navigate('data', 'CRAWL_DRIFT', driftId)}
                      onOpenReview={(runId) => navigate('data', 'CRAWL_RUN', runId)}
                    />
                  ))}
                </tbody>
              </Table>
              <TablePager view={view} />
            </>
          )}
        </AsyncRegion>
        <p className="text-muted-foreground da-caption">
          Agent Thu thập chỉ tải trong các miền đã khai báo, tuân thủ robots.txt, tối đa 1 yêu cầu
          mỗi giây mỗi miền (BR-149). Bản gốc mọi trang được lưu nguyên kèm SHA-256 (BR-150). Nguồn
          chỉ chạy khi đã duyệt pháp lý; điều khoản được băm và kiểm lại mỗi lượt.
        </p>
      </div>
    </div>
  );
}

function SourceRow({
  source,
  selected,
  onSelect,
  onOpen,
  onOpenDrift,
  onOpenReview,
}: {
  source: CrawlSource;
  selected: boolean;
  onSelect: () => void;
  onOpen: () => void;
  onOpenDrift: (driftId: string) => void;
  onOpenReview: (runId: string) => void;
}) {
  return (
    <tr
      aria-selected={selected}
      tabIndex={0}
      onClick={onSelect}
      onKeyDown={(e) => {
        // Rows are selected with Space or Enter as well as the mouse.
        if (e.target === e.currentTarget && (e.key === ' ' || e.key === 'Enter')) {
          e.preventDefault();
          onSelect();
        }
      }}
      className={cn(
        'cursor-pointer border-b border-border last:border-b-0 da-body-small',
        selected ? 'bg-accent' : 'hover:bg-subtle',
      )}
    >
      <td className="px-da-lg py-[10px]">
        <Button
          wrap
          kind="ghost"
          size="sm"
          onClick={(e) => {
            e.stopPropagation();
            onOpen();
          }}
          className="h-auto px-0 py-0 text-left text-foreground da-body-strong underline-offset-2 hover:underline"
        >
          {source.name}
        </Button>
        <p className="text-muted-foreground da-mono">
          {source.kind} · {source.scope_text}
        </p>
      </td>
      <td className="px-da-lg py-[10px] text-foreground">{source.format_label}</td>
      <td className="px-da-lg py-[10px] text-foreground">{source.schedule_text}</td>
      <td className="px-da-lg py-[10px]">
        {source.drift_id ? (
          <Button
            kind="ghost"
            size="sm"
            onClick={(e) => {
              e.stopPropagation();
              onOpenDrift(source.drift_id as string);
            }}
            className="h-auto px-0 py-0 underline-offset-2 hover:underline"
          >
            <StatusChip tone={HEALTH[source.health]}>{source.health_text}</StatusChip>
          </Button>
        ) : (
          <StatusChip tone={HEALTH[source.health]}>{source.health_text}</StatusChip>
        )}
      </td>
      <td className="px-da-lg py-[10px] text-foreground">{source.last_run_text ?? '—'}</td>
      <td className="px-da-lg py-[10px] text-foreground">
        {source.sample_accuracy_pct === null ? '—' : pct(source.sample_accuracy_pct)}
      </td>
      <td className="px-da-lg py-[10px] text-foreground">
        {source.review_run_id && source.pending_review > 0 ? (
          <Button
            kind="ghost"
            size="sm"
            aria-label={`${source.pending_review} bản ghi chờ duyệt của ${source.name}`}
            onClick={(e) => {
              e.stopPropagation();
              onOpenReview(source.review_run_id as string);
            }}
            className="h-auto px-0 py-0 text-primary underline-offset-2 hover:underline"
          >
            {source.pending_review}
          </Button>
        ) : (
          source.pending_review
        )}
      </td>
      <td className="px-da-lg py-[10px] text-foreground">{GATE[source.review_gate]}</td>
    </tr>
  );
}

function Stat({
  label,
  value,
  note,
  tone,
  foot,
  action,
}: {
  label: string;
  value: string;
  note: string | null;
  tone?: 'warning' | 'success';
  foot?: string | null;
  action?: { label: string; onClick: () => void };
}) {
  return (
    <div className="flex min-w-[200px] flex-1 flex-col gap-[6px] rounded-md border border-border bg-card px-da-xl py-[14px]">
      <p className="text-muted-foreground da-caption">{label}</p>
      <p className="text-foreground da-metric">{value}</p>
      <p
        className={cn(
          'da-caption',
          tone === 'warning'
            ? 'text-warning'
            : tone === 'success'
              ? 'text-success'
              : 'text-foreground',
        )}
      >
        {note ?? '—'}
      </p>
      {foot && <p className="text-muted-foreground da-caption">{foot}</p>}
      {action && (
        <Button
          kind="ghost"
          size="sm"
          onClick={action.onClick}
          className="h-auto self-start px-0 py-0 text-info da-caption underline-offset-2 hover:underline"
        >
          {action.label}
        </Button>
      )}
    </div>
  );
}
