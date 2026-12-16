import { useMemo, useState, type ComponentProps } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { ManagePage } from '../../design-system/ManagePage';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { formatDate, formatTime } from '../../lib/formatVN';
import {
  listPipelines,
  runPipeline,
  setPipelineStatus,
  type Pipeline,
  type PipelineStatus,
} from '../../lib/v1/dataPrep';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { NEW_PIPELINE, NewPipelineDialog } from './NewPipelineDialog';
import { ScheduleDialog } from './ScheduleDialog';

/*
 * Pipelines run after their inputs load; when an input job has not finished they wait instead of
 * running on stale data.
 */
const STATUS = {
  succeeded: { tone: 'success', label: 'Thành công' },
  failed: { tone: 'error', label: 'Lỗi' },
  running: { tone: 'info', label: 'Đang chạy' },
  waiting_input: { tone: 'warning', label: 'Chờ job nạp' },
  draft: { tone: 'idle', label: 'Bản nháp' },
  active: { tone: 'success', label: 'Đang bật' },
  paused: { tone: 'warning', label: 'Tạm dừng' },
} satisfies Record<
  PipelineStatus,
  { tone: ComponentProps<typeof StatusChip>['tone']; label: string }
>;

const isToday = (iso: string) => new Date(iso).toDateString() === new Date().toDateString();

function lastRunText(p: Pipeline): string {
  if (!p.last_run) return '—';
  const { started_at, duration_s } = p.last_run;
  // Runs before today show the day only, as in the design ("01/10").
  if (!isToday(started_at)) return formatDate(started_at).slice(0, 5);
  return `${formatTime(started_at)}, ${Math.max(1, Math.round(duration_s / 60))} phút`;
}

export default function PipelinesPage() {
  const { navigate } = useAppState();
  const pipelines = useV1(['listPipelines'], listPipelines);
  const toast = useToast();
  const [scheduling, setScheduling] = useState<Pipeline | null>(null);
  const [creating, setCreating] = useState(false);
  const open = (p: Pipeline) => navigate('data', 'PIPELINE', p.id);
  const items = useMemo(() => pipelines.data?.items ?? [], [pipelines.data]);
  const count = (status: PipelineStatus) => items.filter((p) => p.status === status).length;
  const view = useTableView(items, {
    search: (p) =>
      `${p.name} ${p.owner_name} ${p.inputs.join(' ')} ${p.output_table ?? ''} ${p.schedule_text}`,
    filters: [{ id: 'status', label: 'Trạng thái', value: (p) => STATUS[p.status].label }],
    sorts: [
      { id: 'name', value: (p) => p.name },
      { id: 'schedule', value: (p) => p.schedule_text },
      { id: 'last', value: (p) => p.last_run?.started_at },
      { id: 'status', value: (p) => STATUS[p.status].label },
    ],
    url: true,
  });

  const runNow = useV1Mutation((p: Pipeline) => runPipeline(p.id), {
    onSuccess: (_, p) => toast({ tone: 'info', message: `Đang chạy ${p.name}` }),
    onError: (e) => toast({ tone: 'error', message: `Không chạy được: ${e.message}` }),
  });
  const setStatus = useV1Mutation(
    ({ pipeline, status }: { pipeline: Pipeline; status: 'active' | 'paused' }) =>
      setPipelineStatus(pipeline.id, status),
    {
      invalidates: [['listPipelines']],
      onSuccess: (_, { pipeline, status }) =>
        toast({
          tone: 'success',
          message: `${pipeline.name}: ${status === 'paused' ? 'đã tạm dừng' : 'đã bật'}.`,
        }),
      onError: (e) => toast({ tone: 'error', message: e.message }),
    },
  );

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        kind="pipeline"
        breadcrumb={['Dữ liệu', 'Pipeline']}
        title="Pipeline"
        description={
          pipelines.data
            ? `${items.length} pipeline, ${count('paused')} tạm dừng. Pipeline chạy theo phụ thuộc: khi job nạp đầu vào chưa xong, nó chờ thay vì chạy trên dữ liệu cũ.`
            : undefined
        }
      />
      <ManagePage
        view={view}
        noun="pipeline"
        searchPlaceholder="Tìm tên, bảng đầu vào hoặc đầu ra"
        rowKey={(p) => p.id}
        rowLabel={(p) => p.name}
        loading={pipelines.loading && !pipelines.data}
        error={
          pipelines.error && !pipelines.data ? (
            <Notice
              tone="error"
              action={
                <Button kind="secondary" size="sm" onClick={pipelines.reload}>
                  Thử lại
                </Button>
              }
            >
              Không tải được pipeline. {pipelines.error.message}
            </Notice>
          ) : undefined
        }
        empty={
          <div className="px-6 py-6">
            <EmptyState
              icon="layers"
              title="Chưa có pipeline"
              description="Mô tả việc cần làm với một bảng, Agent Chuẩn bị dữ liệu sẽ dựng các bước."
              action={
                <Button kind="primary" onClick={() => setCreating(true)}>
                  {NEW_PIPELINE}
                </Button>
              }
            />
          </div>
        }
        onCreate={() => setCreating(true)}
        createLabel={NEW_PIPELINE}
        onOpen={open}
        rowActions={(p) => [
          { label: 'Mở', icon: 'external-link', onSelect: () => open(p) },
          { label: 'Chạy ngay', icon: 'play', onSelect: () => runNow.run(p) },
          { label: 'Lịch chạy…', icon: 'calendar', onSelect: () => setScheduling(p) },
          {
            label: 'Dòng dữ liệu',
            icon: 'lineage',
            // Without a table to start from, the lineage screen asks for one.
            onSelect: () => navigate('data', 'LINEAGE', p.lineage_id ?? undefined),
          },
          // A draft has nothing to pause; a paused one without its output table cannot be
          // turned on (the api's 409): it is materialised from its own page first.
          ...(p.status === 'draft' || (p.status === 'paused' && !p.output_table)
            ? []
            : [
                {
                  label: p.status === 'paused' ? 'Bật lại' : 'Tạm dừng',
                  icon: p.status === 'paused' ? ('play' as const) : ('clock' as const),
                  onSelect: () => {
                    if (setStatus.pending) return;
                    setStatus.run({
                      pipeline: p,
                      status: p.status === 'paused' ? 'active' : 'paused',
                    });
                  },
                },
              ]),
        ]}
        columns={[
          {
            id: 'name',
            header: 'Pipeline',
            cell: (p) => (
              <div className="flex flex-col">
                <span className="font-medium">{p.name}</span>
                <span className="text-[12px] text-muted-foreground">
                  {[p.owner_name, `${p.step_count} bước`].filter(Boolean).join(', ')}
                </span>
              </div>
            ),
          },
          {
            header: 'Đầu vào → đầu ra',
            cell: (p) => (
              <span className="font-mono text-[12px]">
                {p.inputs.join(' + ')} → {p.output_table ?? '—'}
              </span>
            ),
          },
          { id: 'schedule', header: 'Lịch', cell: (p) => p.schedule_text },
          {
            id: 'last',
            header: 'Lần chạy gần nhất',
            cell: (p) => <span className="text-muted-foreground">{lastRunText(p)}</span>,
          },
          {
            id: 'status',
            header: 'Trạng thái',
            cell: (p) => (
              <StatusChip tone={STATUS[p.status].tone}>{STATUS[p.status].label}</StatusChip>
            ),
          },
        ]}
      />
      <ScheduleDialog
        pipelineId={scheduling?.id ?? null}
        tableName={scheduling?.output_table ?? scheduling?.name ?? ''}
        onClose={() => setScheduling(null)}
        onSaved={(text) => {
          setScheduling(null);
          toast({ tone: 'success', message: `Đã lên lịch: ${text}` });
        }}
      />
      {creating && (
        <NewPipelineDialog
          onClose={() => setCreating(false)}
          onCreated={(p) => {
            setCreating(false);
            open(p);
          }}
        />
      )}
    </div>
  );
}
