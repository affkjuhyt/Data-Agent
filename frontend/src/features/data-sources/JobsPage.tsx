import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { EmptyState } from '../../design-system/EmptyState';
import { Field } from '../../design-system/Field';
import { Input } from '../../design-system/Input';
import { ManagePage } from '../../design-system/ManagePage';
import type { MenuEntry } from '../../design-system/Menu';
import { Notice } from '../../design-system/Notice';
import { Segmented } from '../../design-system/Segmented';
import { useTableView } from '../../design-system/tableView';
import { StatusChip } from '../../design-system/StatusChip';
import { useToast } from '../../design-system/Toast';
import { Tooltip } from '../../design-system/Tooltip';
import { useBulkAction } from '../../design-system/useBulkAction';
import { cn } from '../../lib/utils';
import {
  backfillJob,
  controlJob,
  deleteJob,
  listJobs,
  resolveJobDrift,
  type IngestionJob,
} from '../../lib/v1/sources';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import {
  canRun,
  formatLag,
  formatRows,
  jobStatus,
  jobsSummary,
  matchesJobFilter,
  methodLabel,
  type JobFilter,
} from './sourceFormat';
import { LinkButton } from '../../components/shell/AppLink';

/*
 * "P04 · Job nạp · Giám sát" (2281:16917, UC-04-09): every ingestion job with a 24-hour strip
 * (one cell per hour: success, error, no run), lag, rows loaded today and status. "Tạo job" opens
 * Job nạp · Thiết lập; "Chạy bù" asks for a date range without moving the job cursor;
 * a row's "…" runs today's data again, pauses (BR-106) or resumes it, and deletes one that no
 * longer runs.
 */
const CELL: Record<NonNullable<IngestionJob['hours']>[number], string> = {
  ok: 'bg-success opacity-55',
  error: 'bg-error',
  none: 'bg-subtle',
};

/** A run takes seconds: its end shows without a reload. */
const POLL_MS = 5_000;

export default function JobsPage() {
  const { navigate } = useAppState();
  const toast = useToast();
  const jobs = useV1(['listJobs'], listJobs, {
    refetchInterval: (page) => (page?.items.some((j) => j.status === 'running') ? POLL_MS : false),
  });
  const [filter, setFilter] = useState<JobFilter>('all');
  const items = jobs.data?.items ?? [];
  const count = (f: JobFilter) => items.filter((j) => matchesJobFilter(j, f)).length;
  const view = useTableView(items, {
    search: (job) =>
      `${job.table_name} ${job.source_name} ${methodLabel(job)} ${jobStatus(job).label}`,
    predicate: (job) => matchesJobFilter(job, filter),
    filters: [{ id: 'method', label: 'Cách nạp', value: (job) => methodLabel(job) }],
    sorts: [
      { id: 'name', value: (job) => job.table_name },
      { id: 'method', value: (job) => methodLabel(job) },
      { id: 'lag', value: (job) => job.lag_seconds },
      { id: 'rows', value: (job) => job.rows_today },
      { id: 'status', value: (job) => jobStatus(job).label },
    ],
  });

  const [pausing, setPausing] = useState<IngestionJob | null>(null);
  const [reason, setReason] = useState('');
  const [pauseError, setPauseError] = useState<string>();
  const [backfilling, setBackfilling] = useState<IngestionJob | null>(null);
  const iso = (d: Date) => d.toISOString().slice(0, 10);
  const [fromDay, setFromDay] = useState(() => {
    const d = new Date();
    d.setUTCDate(d.getUTCDate() - 7);
    return iso(d);
  });
  const [toDay, setToDay] = useState(() => iso(new Date()));

  const control = useV1Mutation(
    ({ job, verb, why }: { job: IngestionJob; verb: 'run' | 'pause' | 'resume'; why?: string }) =>
      controlJob(job.id, verb, why),
    {
      invalidates: [['listJobs']],
      onSuccess: (_, { job, verb }) => {
        const done = { run: 'Đã xếp lượt chạy lại', pause: 'Đã tạm dừng', resume: 'Đã tiếp tục' }[
          verb
        ];
        toast({ tone: 'success', message: `${done} ${job.table_name}.` });
        if (verb === 'pause') setPausing(null);
      },
      onError: (e, { job }) =>
        toast({
          tone: 'error',
          message: `Không thực hiện được với ${job.table_name}. ${e.message}`,
        }),
    },
  );
  const backfill = useV1Mutation(
    ({ job, from, to }: { job: IngestionJob; from: string; to: string }) =>
      backfillJob(job.id, from, to),
    {
      invalidates: [['listJobs']],
      onSuccess: (_, { job }) => {
        toast({ tone: 'success', message: `Đã xếp chạy bù ${job.table_name}.` });
        setBackfilling(null);
      },
      onError: (e, { job }) =>
        toast({ tone: 'error', message: `Không chạy bù ${job.table_name}. ${e.message}` }),
    },
  );
  const resolveDrift = useV1Mutation(
    ({
      job,
      action,
    }: {
      job: IngestionJob;
      action: 'rebuild_full' | 'accept_additive' | 'pause';
    }) => resolveJobDrift(job.id, action),
    {
      invalidates: [['listJobs']],
      onSuccess: (_, { job }) =>
        toast({ tone: 'success', message: `Đã xử lý lệch cấu trúc ${job.table_name}.` }),
      onError: (e, { job }) =>
        toast({ tone: 'error', message: `Không xử lý lệch ${job.table_name}. ${e.message}` }),
    },
  );
  const act = (job: IngestionJob, verb: 'run' | 'resume') => control.run({ job, verb });

  const pause = () => {
    if (!pausing) return;
    if (!reason.trim()) return setPauseError('Ghi lý do tạm dừng.');
    control.run({ job: pausing, verb: 'pause', why: reason.trim() });
  };

  const reloadable = items.find(takesDates);
  const remove = useBulkAction({
    act: (job: IngestionJob) =>
      canRun(job)
        ? Promise.reject(new Error('job còn chạy theo lịch, tạm dừng trước rồi xoá'))
        : deleteJob(job.id),
    invalidates: [['listJobs']],
    verb: 'xoá',
    noun: 'job nạp',
    name: (job) => job.table_name,
    confirm:
      'Job rời danh sách và không khôi phục được. Bảng đã nạp và lịch sử chạy giữ nguyên. Chỉ xoá được job đã tạm dừng, hoặc job có nguồn đã lưu trữ hay đã xoá.',
  });

  // What the api would refuse is not offered.
  const rowActions = (job: IngestionJob): MenuEntry[] => [
    ...(canRun(job)
      ? [{ label: 'Chạy lại ngay', icon: 'play' as const, onSelect: () => act(job, 'run') }]
      : []),
    ...(takesDates(job)
      ? [{ label: 'Chạy bù…', icon: 'refresh' as const, onSelect: () => setBackfilling(job) }]
      : []),
    ...(job.job_status === 'schema_drift' && canRun(job)
      ? [
          {
            label: 'Chấp nhận cột mới',
            icon: 'check' as const,
            onSelect: () => resolveDrift.run({ job, action: 'accept_additive' }),
          },
          {
            label: 'Nạp lại toàn bảng',
            icon: 'refresh' as const,
            onSelect: () => resolveDrift.run({ job, action: 'rebuild_full' }),
          },
        ]
      : []),
    ...(job.status === 'paused'
      ? [{ label: 'Tiếp tục', icon: 'play' as const, onSelect: () => act(job, 'resume') }]
      : []),
    canRun(job)
      ? {
          label: 'Tạm dừng',
          icon: 'clock',
          onSelect: () => {
            setReason('');
            setPauseError(undefined);
            setPausing(job);
          },
        }
      : { label: 'Xoá', icon: 'trash', danger: true, onSelect: () => remove.run([job]) },
  ];

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Job nạp']}
        title="Job nạp"
        description={
          jobs.data
            ? `${jobsSummary(items)} · nạp từ kho hoặc tệp số, không nạp văn bản`
            : 'Nạp từ kho hoặc tệp số. Văn bản đi qua Bộ sưu tập.'
        }
        actions={
          <>
            <Tooltip content="Nạp lại một khoảng ngày; không đẩy con trỏ job.">
              <Button
                disabled={!reloadable || backfill.pending}
                onClick={() => reloadable && setBackfilling(reloadable)}
              >
                Chạy bù
              </Button>
            </Tooltip>
            <LinkButton area="data" page="JOB_NEW" kind="primary">
              Tạo job
            </LinkButton>
          </>
        }
      />
      <ManagePage
        view={view}
        noun="job"
        searchPlaceholder="Tìm job, nguồn…"
        rowKey={(job) => job.id}
        rowLabel={(job) => job.table_name}
        loading={jobs.loading && !jobs.data}
        error={
          jobs.error && !jobs.data ? (
            <Notice
              tone="error"
              action={
                <Button kind="secondary" size="sm" onClick={jobs.reload}>
                  Thử lại
                </Button>
              }
            >
              Không tải được danh sách job nạp. {jobs.error.message}
            </Notice>
          ) : undefined
        }
        empty={
          <EmptyState
            icon="refresh"
            title="Chưa có job nạp nào"
            description="Job nạp được tạo khi bạn kết nối một nguồn ở chế độ nạp về hoặc tải tệp lên."
          />
        }
        toolbar={
          <Segmented<JobFilter>
            label="Lọc job"
            value={filter}
            onChange={setFilter}
            items={[
              { value: 'all', label: `Tất cả ${items.length}` },
              { value: 'problem', label: `Có vấn đề ${count('problem')}` },
              { value: 'running', label: `Đang chạy ${count('running')}` },
              { value: 'paused', label: `Tạm dừng ${count('paused')}` },
            ]}
          />
        }
        rowActions={rowActions}
        bulkActions={(rows, clear) => (
          <Button size="sm" kind="ghost" onClick={() => remove.run(rows, clear)}>
            Xoá
          </Button>
        )}
        columns={[
          {
            id: 'name',
            header: 'Job',
            className: 'max-w-[280px]',
            cell: (job) => (
              <div className="flex min-w-0 flex-col" title={job.table_name}>
                <span className="truncate font-mono">{job.table_name}</span>
                <span className="truncate text-[12px] text-muted-foreground">
                  {job.source_name}
                </span>
              </div>
            ),
          },
          {
            id: 'method',
            header: 'Cách nạp',
            className: 'whitespace-nowrap',
            cell: (job) => methodLabel(job),
          },
          {
            header: '24 giờ qua',
            className: 'max-[1279px]:hidden',
            headerClassName: 'max-[1279px]:hidden',
            // The runs could not be read: said, rather than 24 hours of "no run".
            cell: (job) =>
              job.hours ? (
                <span
                  className="flex h-3.5 items-center gap-px"
                  role="img"
                  aria-label={hoursLabel(job.hours)}
                >
                  {job.hours.map((h, i) => (
                    <span key={i} className={cn('h-3.5 w-1.5 rounded-[2px]', CELL[h])} />
                  ))}
                </span>
              ) : (
                <span className="text-muted-foreground">Không đọc được lịch sử chạy</span>
              ),
          },
          {
            id: 'lag',
            header: 'Độ trễ',
            className: 'whitespace-nowrap',
            cell: (job) => (
              <span className={job.late ? 'text-warning' : undefined}>
                {job.lag_seconds === null ? '—' : formatLag(job.lag_seconds)}
              </span>
            ),
          },
          {
            id: 'rows',
            header: 'Dòng hôm nay',
            className: 'whitespace-nowrap tabular-nums',
            cell: (job) => formatRows(job.rows_today),
          },
          {
            id: 'status',
            header: 'Trạng thái',
            className: 'min-w-[160px] max-w-[240px]',
            cell: (job) => {
              const status = jobStatus(job);
              return (
                <Tooltip content={job.error}>
                  <StatusChip
                    tone={status.tone}
                    className="h-auto min-h-5 whitespace-normal break-words"
                  >
                    {status.label}
                  </StatusChip>
                </Tooltip>
              );
            },
          },
        ]}
      />
      <p className="px-6 pb-4 text-muted-foreground da-caption max-[767px]:px-3">
        Mỗi ô là một giờ: xanh là chạy thành công, đỏ là lỗi, xám là không có lần chạy. Job trễ quá
        hạn độ mới sẽ báo người phụ trách nguồn và đánh dấu số liệu liên quan là “có thể cũ”.
      </p>
      {remove.dialog}
      <ConfirmDialog
        open={pausing !== null}
        size="md"
        tone="primary"
        title={`Tạm dừng ${pausing?.table_name ?? ''}?`}
        confirmLabel="Tạm dừng"
        error={pauseError}
        onConfirm={pause}
        onCancel={() => setPausing(null)}
      >
        <div className="flex flex-col gap-da-md">
          <p>Job không chạy cho tới khi được tiếp tục. Lý do được ghi vào nhật ký kiểm toán.</p>
          <Field label="Lý do">
            <Input
              className="w-full"
              value={reason}
              placeholder="Ví dụ: nguồn đang bảo trì"
              onChange={(e) => setReason(e.target.value)}
            />
          </Field>
        </div>
      </ConfirmDialog>
      <ConfirmDialog
        open={backfilling !== null}
        size="md"
        tone="primary"
        title={`Chạy bù ${backfilling?.table_name ?? ''}?`}
        confirmLabel="Chạy bù"
        onConfirm={() => {
          if (!backfilling) return;
          backfill.run({ job: backfilling, from: fromDay, to: toDay });
        }}
        onCancel={() => setBackfilling(null)}
      >
        <div className="flex flex-col gap-da-md">
          <p>Nạp lại khoảng ngày từ nguồn; con trỏ incremental/CDC của job không đổi.</p>
          <Field label="Từ ngày">
            <Input
              type="date"
              className="w-full"
              value={fromDay}
              onChange={(e) => setFromDay(e.target.value)}
            />
          </Field>
          <Field label="Đến ngày">
            <Input
              type="date"
              className="w-full"
              value={toDay}
              onChange={(e) => setToDay(e.target.value)}
            />
          </Field>
        </div>
      </ConfirmDialog>
    </div>
  );
}

/** A whole-table job has no days to choose: every run loads all of it. */
const takesDates = (job: IngestionJob) => canRun(job) && job.method !== 'schedule';

function hoursLabel(hours: NonNullable<IngestionJob['hours']>): string {
  const ok = hours.filter((h) => h === 'ok').length;
  const errors = hours.filter((h) => h === 'error').length;
  return `24 giờ qua: ${ok} giờ chạy thành công, ${errors} giờ lỗi`;
}
