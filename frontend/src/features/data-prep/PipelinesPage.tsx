import { Controller } from 'react-hook-form';
import { z } from 'zod';
import { FormRow, useSchemaForm } from '../../design-system/Form';
import { ManagePage } from '../../design-system/ManagePage';
import { Select } from '../../design-system/Select';
import { Textarea } from '../../design-system/Textarea';
import { listDatasets } from '../../lib/v1/api';
import { useMemo, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { useTableView } from '../../design-system/tableView';
import { StatusChip } from '../../design-system/StatusChip';
import { useToast } from '../../design-system/Toast';
import { formatDate, formatTime } from '../../lib/formatVN';
import {
  createPipelineFrom,
  setPipelineStatus,
  listPipelines,
  runPipeline,
  type Pipeline,
  type PipelineStatus,
} from '../../lib/v1/dataPrep';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { Dialog } from '../../design-system/Dialog';
import { ScheduleDialog } from './ScheduleDialog';

/*
 * "P06 · Pipeline · Danh sách" (2288:17612, UC-06-03): every transformation pipeline with its
 * inputs and output, schedule, last run and state. Pipelines run on Temporal after their inputs
 * load; when an input job has not finished they wait instead of running on stale data. A row's
 * name opens the conversation that builds it; its menu runs it now or edits its schedule.
 */
const STATUS: Record<
  PipelineStatus,
  { tone: 'success' | 'error' | 'info' | 'warning' | 'idle'; label: string }
> = {
  succeeded: { tone: 'success', label: 'Thành công' },
  failed: { tone: 'error', label: 'Lỗi' },
  running: { tone: 'info', label: 'Đang chạy' },
  waiting_input: { tone: 'warning', label: 'Chờ job nạp' },
  draft: { tone: 'idle', label: 'Bản nháp' },
  active: { tone: 'success', label: 'Đang bật' },
  paused: { tone: 'warning', label: 'Tạm dừng' },
};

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
            ? `${items.length} pipeline chạy theo phụ thuộc: ${count('succeeded')} thành công lần gần nhất, ${count('waiting_input')} đang chờ job nạp đầu vào thay vì chạy trên dữ liệu cũ.`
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
                  Pipeline mới
                </Button>
              }
            />
          </div>
        }
        onCreate={() => setCreating(true)}
        createLabel="Pipeline mới"
        onOpen={(p) => navigate('data', 'PIPELINE', p.id)}
        rowActions={(p) => [
          {
            label: 'Mở',
            icon: 'external-link',
            onSelect: () => navigate('data', 'PIPELINE', p.id),
          },
          { label: 'Chạy ngay', icon: 'play', onSelect: () => runNow.run(p) },
          { label: 'Lịch chạy…', icon: 'calendar', onSelect: () => setScheduling(p) },
          {
            label: 'Dòng dữ liệu',
            icon: 'lineage',
            // Without a table to start from, the lineage screen asks for one.
            onSelect: () => navigate('data', 'LINEAGE', p.lineage_id ?? undefined),
          },
          ...(p.status === 'paused'
            ? [
                {
                  label: 'Bật lại',
                  onSelect: () => setStatus.run({ pipeline: p, status: 'active' }),
                },
              ]
            : p.status === 'draft'
              ? []
              : [
                  {
                    label: 'Tạm dừng',
                    onSelect: () => setStatus.run({ pipeline: p, status: 'paused' }),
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
            navigate('data', 'PIPELINE', p.id);
          }}
        />
      )}
    </div>
  );
}

/* What PipelineCreate takes from a person: steps are the agent's, from the instruction. */
const newPipeline = z.object({
  name: z.string().trim().min(1, 'Đặt tên pipeline.').max(200, 'Tối đa 200 ký tự.'),
  inputs: z
    .array(z.string())
    .transform((ids) => ids.filter(Boolean))
    .pipe(z.array(z.string()).min(1, 'Chọn ít nhất một bảng đầu vào.').max(50, 'Tối đa 50 bảng.')),
  instruction: z.string().max(4000, 'Tối đa 4000 ký tự.'),
  scope: z.enum(['personal', 'data_space']),
});

function NewPipelineDialog({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (p: Pipeline) => void;
}) {
  const datasets = useV1(['listDatasets'], listDatasets);
  const form = useSchemaForm(newPipeline, {
    name: '',
    inputs: [''],
    instruction: '',
    scope: 'personal',
  });
  const inputs = form.watch('inputs');
  const options = (datasets.data?.items ?? []).map((d) => ({
    value: d.id,
    label: `${d.schema_name}.${d.table_name}`,
  }));
  const create = useV1Mutation(
    (values: z.output<typeof newPipeline>) =>
      createPipelineFrom(
        {
          name: values.name,
          input_dataset_ids: values.inputs,
          instruction: values.instruction.trim() || null,
          scope: values.scope,
        },
        new Map(options.map((o) => [o.value, o.label])),
      ),
    { invalidates: [['listPipelines']], onSuccess: onCreated },
  );
  const errors = form.formState.errors;

  return (
    <Dialog
      open
      title="Pipeline mới"
      description="Agent Chuẩn bị dữ liệu dựng các bước từ mô tả; agent chỉ đọc bảng đầu vào, không ghi vào nguồn."
      onClose={onClose}
      onSubmit={form.handleSubmit((values) => create.run(values))}
      submitLabel="Tạo và mô tả bước"
      submitting={create.pending}
      error={create.error?.message ?? datasets.error?.message}
    >
      <FormRow label="Tên" error={errors.name?.message}>
        {(field) => <Input {...field} autoComplete="off" {...form.register('name')} />}
      </FormRow>
      <FormRow label="Bảng đầu vào" error={errors.inputs?.message ?? errors.inputs?.root?.message}>
        {() => (
          <div className="flex flex-col gap-2">
            {inputs.map((value, index) => (
              <div key={index} className="flex items-center gap-2">
                <Select
                  className="min-w-0 flex-1"
                  label={`Bảng đầu vào ${index + 1}`}
                  placeholder={datasets.data ? 'Chọn bảng…' : 'Đang tải bảng…'}
                  value={value || null}
                  options={options}
                  onChange={(id) => {
                    const next = [...inputs];
                    next[index] = id;
                    form.setValue('inputs', next, { shouldDirty: true, shouldValidate: true });
                  }}
                />
                {inputs.length > 1 && (
                  <Button
                    kind="ghost"
                    size="sm"
                    aria-label={`Bỏ bảng đầu vào ${index + 1}`}
                    onClick={() =>
                      form.setValue(
                        'inputs',
                        inputs.filter((_, at) => at !== index),
                        { shouldDirty: true },
                      )
                    }
                  >
                    Bỏ
                  </Button>
                )}
              </div>
            ))}
            {inputs.length < 50 && (
              <Button
                kind="ghost"
                size="sm"
                className="self-start"
                onClick={() => form.setValue('inputs', [...inputs, ''])}
              >
                Thêm bảng đầu vào
              </Button>
            )}
          </div>
        )}
      </FormRow>
      <FormRow
        label="Việc cần làm"
        error={errors.instruction?.message}
        hint="Không bắt buộc. Ví dụ: bỏ khoản vay trùng, quy dư nợ về triệu đồng."
      >
        {(field) => <Textarea {...field} rows={3} {...form.register('instruction')} />}
      </FormRow>
      <FormRow label="Ai thấy">
        {() => (
          <Controller
            control={form.control}
            name="scope"
            render={({ field }) => (
              <Select
                label="Ai thấy"
                value={field.value}
                onChange={field.onChange}
                options={[
                  { value: 'personal', label: 'Chỉ mình tôi' },
                  { value: 'data_space', label: 'Cả Data Space' },
                ]}
              />
            )}
          />
        )}
      </FormRow>
    </Dialog>
  );
}
