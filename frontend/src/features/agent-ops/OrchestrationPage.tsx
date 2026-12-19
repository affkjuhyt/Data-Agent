import { useEffect, useRef, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { useCapabilities } from '../../components/shell/useCapabilities';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { DetailPanel } from '../../design-system/DetailPanel';
import { EmptyState } from '../../design-system/EmptyState';
import { ManagePage } from '../../design-system/ManagePage';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { useToast } from '../../design-system/Toast';
import { useTableView } from '../../design-system/tableView';
import { formatMoneyShort, formatTime } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import {
  getOrchestration,
  getRunEvents,
  listOrchestrations,
  type DelegatedTask,
  type OrchestrationRow,
} from '../../lib/v1/agentOps';
import { controlRun, getRun, retryRun } from '../../lib/v1/api';
import type { AgentRun } from '../../lib/v1/types';
import { invalidateV1, useV1, useV1Mutation } from '../../lib/v1/useV1';
import { forbiddenOf, AccessDenied } from '../access/AccessDenied';
import { PlanEditDrawer } from '../agents/PlanEditDrawer';
import { SpanDetail, TraceWaterfall, useSpanPick } from '../agents/RunTrace';
import { describeRunEvent, eventsPollMs, taskStatus } from './format';

/*
 * "P13 · Điều phối nhiều agent" (2311:20297, UC-13-08): the runs that handed work to other agents,
 * and, for the one opened, its tree: the lead and the agents it delegated to, each with its task,
 * what it found and its status. A branch can be cancelled, or retried once it failed; the lead
 * can be paused, resumed and have its plan edited; a branch's steps open as a trace. Actions need
 * run_agent. The recorded events of the lead need steward; anyone else reloads the tree.
 *
 * /agents/orchestration/{run_id} opens one beside the list.
 */
const ACTIVE = new Set(['queued', 'planning', 'running', 'waiting_human']);
const CANCELLABLE = new Set([...ACTIVE, 'paused']);

interface Action {
  verb: 'pause' | 'resume' | 'cancel' | 'retry';
  runId: string;
}

export default function OrchestrationPage() {
  const { routeId, navigate } = useAppState();
  const list = useV1(['OrchestrationPage.list'], listOrchestrations);
  const view = useTableView<OrchestrationRow>(list.data?.rows ?? [], {
    search: (r) => `${r.title} ${r.agent_name} ${r.code}`,
    filters: [{ id: 'status', label: 'Trạng thái', value: (r) => taskStatus(r.status).label }],
    sorts: [
      { id: 'agent', value: (r) => r.agent_name },
      { id: 'status', value: (r) => taskStatus(r.status).label },
      { id: 'started', value: (r) => r.started_at },
      { id: 'cost', value: (r) => r.cost },
    ],
  });
  const access = forbiddenOf(list.error, 'các lượt điều phối');

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Agents', 'Agent → Agent']}
        title="Agent → Agent"
        description="Các lượt chạy mà một agent giao việc cho agent khác, cùng nhánh việc của từng lượt."
      />
      {list.data?.more && (
        <div className="px-da-3xl pt-da-md">
          <Notice tone="info">Chỉ hiện 100 lượt điều phối mới nhất.</Notice>
        </div>
      )}
      <ManagePage
        view={view}
        noun="lượt điều phối"
        searchPlaceholder="Tìm agent hoặc mã lượt"
        rowKey={(r) => r.id}
        rowLabel={(r) => `${r.agent_name} ${r.code}`}
        loading={list.loading && !list.data}
        error={
          list.error && !list.data ? (
            access ? (
              <AccessDenied access={access} />
            ) : (
              <Notice
                tone="error"
                action={
                  <Button kind="secondary" size="sm" onClick={list.reload}>
                    Thử lại
                  </Button>
                }
              >
                Không tải được lượt điều phối. {list.error.message}
              </Notice>
            )
          ) : undefined
        }
        empty={
          <div className="px-da-3xl pt-da-xl">
            <EmptyState
              icon="users"
              title="Chưa có lượt điều phối nào"
              description="Một lượt điều phối hiện ở đây khi agent giao việc cho agent khác. Hiện chưa agent nào giao việc theo cách đó, nên danh sách còn trống; lượt chạy của từng agent vẫn xem ở Lượt chạy."
              action={<Button onClick={() => navigate('agents', 'RUNS')}>Xem các lượt chạy</Button>}
            />
          </div>
        }
        onOpen={(r) => navigate('agents', 'ORCHESTRATION', r.id)}
        openKey={routeId ?? null}
        columns={[
          {
            id: 'agent',
            header: 'Agent dẫn dắt',
            cell: (r) => (
              <span className="flex flex-col">
                <span className="font-medium">{r.agent_name}</span>
                <span className="text-muted-foreground da-caption">
                  {r.code}
                  {r.title && ` · ${r.title}`}
                </span>
              </span>
            ),
          },
          {
            id: 'status',
            header: 'Trạng thái',
            cell: (r) => (
              <StatusChip tone={taskStatus(r.status).tone}>{taskStatus(r.status).label}</StatusChip>
            ),
          },
          {
            id: 'started',
            header: 'Bắt đầu',
            cell: (r) => (r.started_at ? formatTime(r.started_at) : '—'),
          },
          { id: 'cost', header: 'Chi phí', cell: (r) => formatMoneyShort(r.cost) },
        ]}
        detail={
          routeId && (
            <OrchestrationDetail
              key={routeId}
              id={routeId}
              onClose={() => navigate('agents', 'ORCHESTRATION')}
            />
          )
        }
      />
    </div>
  );
}

function OrchestrationDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const toast = useToast();
  const capabilities = useCapabilities();
  const canRun = capabilities.has('run_agent');
  const tree = useV1(['OrchestrationPage.tree', id], () => getOrchestration(id));
  const [cancelling, setCancelling] = useState<string | null>(null);
  const [traced, setTraced] = useState<string>();
  const [editing, setEditing] = useState<AgentRun>();

  const act = useV1Mutation(
    async ({ verb, runId }: Action) => {
      if (verb === 'retry') await retryRun(runId);
      else await controlRun(runId, verb, verb === 'cancel' ? 'Người dùng huỷ' : undefined);
    },
    {
      invalidates: [['OrchestrationPage.tree'], ['OrchestrationPage.list']],
      onSuccess: (_, { verb }) => {
        setCancelling(null);
        toast({
          tone: 'success',
          message: {
            pause: 'Đã tạm dừng cả nhóm',
            resume: 'Cả nhóm chạy tiếp',
            cancel: 'Đã huỷ nhánh',
            retry: 'Đã xếp hàng chạy lại nhánh lỗi',
          }[verb],
        });
      },
      onError: () => setCancelling(null),
    },
  );
  // The plan editor needs the lead's plan, which the tree does not carry: read it on demand.
  const openPlan = useV1Mutation(() => getRun(id, 'technical'), { onSuccess: setEditing });
  const busy = (verb: Action['verb'], runId: string) =>
    act.pending && act.variables?.verb === verb && act.variables.runId === runId;
  const error = act.error ?? openPlan.error;

  return (
    <DetailPanel
      label="Chi tiết lượt điều phối"
      title={tree.data ? `${tree.data.lead_agent_name} ${tree.data.code}` : 'Lượt điều phối'}
      width="lg"
      onClose={onClose}
      actions={
        <Button kind="ghost" size="sm" loading={tree.loading} onClick={tree.reload}>
          Tải lại
        </Button>
      }
    >
      <AsyncRegion state={tree} what="lượt điều phối">
        {(o) => (
          <div className="flex flex-col gap-da-lg">
            <p className="text-muted-foreground da-body-small">
              {`${o.tasks.length - 1} nhánh`}
              {o.started_at && ` · bắt đầu ${formatTime(o.started_at)}`}
              {` · ${formatMoneyShort(o.cost)}`}
            </p>
            {canRun && (
              <div className="flex flex-wrap gap-da-sm">
                {o.status === 'paused' && (
                  <Button
                    kind="ghost"
                    loading={busy('resume', o.id)}
                    onClick={() => act.run({ verb: 'resume', runId: o.id })}
                  >
                    Tiếp tục tất cả
                  </Button>
                )}
                {ACTIVE.has(o.status) && (
                  <Button
                    kind="ghost"
                    loading={busy('pause', o.id)}
                    onClick={() => act.run({ verb: 'pause', runId: o.id })}
                  >
                    Tạm dừng tất cả
                  </Button>
                )}
                {(o.status === 'paused' || o.status === 'waiting_human') && o.open_plan_step && (
                  <Button loading={openPlan.pending} onClick={() => openPlan.run()}>
                    Sửa kế hoạch
                  </Button>
                )}
              </div>
            )}
            {error && <Notice tone="error">Không thực hiện được: {error.message}</Notice>}
            <ul aria-label="Giao việc" className="flex flex-col">
              {o.tasks.map((t) => {
                const branch = t.run_id !== o.id;
                return (
                  <TaskRow
                    key={t.run_id}
                    task={t}
                    selected={traced === t.run_id}
                    onTrace={() => setTraced(t.run_id)}
                    cancelling={busy('cancel', t.run_id)}
                    retrying={busy('retry', t.run_id)}
                    onCancel={
                      canRun && branch && CANCELLABLE.has(t.status)
                        ? () => setCancelling(t.run_id)
                        : undefined
                    }
                    onRetry={
                      canRun && branch && t.status === 'failed' && !t.retried
                        ? () => act.run({ verb: 'retry', runId: t.run_id })
                        : undefined
                    }
                  />
                );
              })}
            </ul>
            {traced && <BranchTrace key={traced} id={traced} />}
            <Events
              leadId={o.id}
              live={ACTIVE.has(o.status)}
              steward={capabilities.has('steward')}
            />
          </div>
        )}
      </AsyncRegion>
      {editing && (
        <PlanEditDrawer
          run={editing}
          onClose={() => setEditing(undefined)}
          onApplied={(version) => {
            setEditing(undefined);
            tree.reload();
            toast({ tone: 'success', message: `Đã lưu kế hoạch phiên bản ${version}` });
          }}
        />
      )}
      <ConfirmDialog
        open={cancelling !== null}
        title="Huỷ nhánh này?"
        confirmLabel="Huỷ nhánh"
        cancelLabel="Không huỷ"
        loading={cancelling !== null && busy('cancel', cancelling)}
        onCancel={() => setCancelling(null)}
        onConfirm={() => cancelling && act.run({ verb: 'cancel', runId: cancelling })}
      >
        Nhánh dừng ở ranh giới bước hiện tại và không làm gì thêm. Kết quả trung gian được giữ 30
        ngày.
      </ConfirmDialog>
    </DetailPanel>
  );
}

function TaskRow({
  task: t,
  selected,
  onTrace,
  cancelling,
  retrying,
  onCancel,
  onRetry,
}: {
  task: DelegatedTask;
  selected: boolean;
  cancelling: boolean;
  retrying: boolean;
  onTrace: () => void;
  onCancel?: () => void;
  onRetry?: () => void;
}) {
  const status = taskStatus(t.status);
  return (
    <li
      className={cn(
        'flex items-start gap-da-md border-b border-border py-da-md',
        t.delegated_by && 'pl-da-xl',
        selected && 'bg-subtle',
      )}
    >
      <div className="flex min-w-0 flex-1 flex-col gap-da-xs">
        <div className="flex items-center gap-da-md">
          <span className="text-foreground da-body-strong">{t.agent_name}</span>
          {t.delegated_by && (
            <span className="text-muted-foreground da-caption">được giao bởi {t.delegated_by}</span>
          )}
        </div>
        {t.task && <p className="text-foreground da-body-small">{t.task}</p>}
        {t.result_text && <p className="text-muted-foreground da-body-small">→ {t.result_text}</p>}
        <div className="flex gap-da-sm">
          <Button kind="ghost" size="sm" aria-pressed={selected} onClick={onTrace}>
            Xem vết
          </Button>
          {onCancel && (
            <Button kind="ghost" size="sm" loading={cancelling} onClick={onCancel}>
              Huỷ nhánh
            </Button>
          )}
          {onRetry && (
            <Button kind="ghost" size="sm" loading={retrying} onClick={onRetry}>
              Chạy lại
            </Button>
          )}
        </div>
      </div>
      <StatusChip tone={status.tone}>{status.label}</StatusChip>
    </li>
  );
}

function BranchTrace({ id }: { id: string }) {
  const run = useV1(['OrchestrationPage.trace', id], () => getRun(id, 'technical'));
  return (
    <AsyncRegion state={run} what="vết chạy">
      {(r) => <TraceSection run={r} />}
    </AsyncRegion>
  );
}

function TraceSection({ run }: { run: AgentRun }) {
  const steps = run.steps ?? [];
  const { seq, step, pick } = useSpanPick(steps);
  return (
    <section aria-label={`Vết ${run.code}`} className="flex flex-col gap-da-md">
      <h3 className="text-foreground da-heading-3">Vết của {run.agent_name}</h3>
      <div className="overflow-x-auto">
        <TraceWaterfall run={run} steps={steps} selected={seq} onSelect={pick} />
      </div>
      {step && <SpanDetail step={step} />}
    </section>
  );
}

function Events({ leadId, live, steward }: { leadId: string; live: boolean; steward: boolean }) {
  // The route ends its stream after what is recorded and closes a finished run's with `done`, so a
  // live run is read again until then, and the tree (status, cost, buttons) is read once more.
  const events = useV1(
    ['OrchestrationPage.events', leadId],
    steward ? () => getRunEvents(leadId) : null,
    { refetchInterval: (recorded) => eventsPollMs(live, recorded) },
  );
  const done = events.data ? events.data.some((e) => e.event === 'done') : undefined;
  const wasDone = useRef<boolean | undefined>(undefined);
  useEffect(() => {
    if (done === undefined) return;
    if (wasDone.current === false && done)
      invalidateV1([['OrchestrationPage.tree'], ['OrchestrationPage.list']]);
    wasDone.current = done;
  }, [done]);
  if (!steward)
    return (
      <p className="text-muted-foreground da-body-small">
        Luồng diễn biến chỉ dành cho người phụ trách Data Space; dùng Tải lại để xem trạng thái mới.
      </p>
    );
  return (
    <AsyncRegion
      state={events}
      what="diễn biến"
      isEmpty={(e) => e.length === 0}
      empty={<p className="text-muted-foreground da-body-small">Chưa có diễn biến nào.</p>}
    >
      {(list) => (
        <section aria-label="Diễn biến" className="flex flex-col gap-da-sm">
          <h3 className="text-foreground da-heading-3">Diễn biến</h3>
          <ol className="flex flex-col">
            {list.map((e) => (
              <li key={e.key} className="flex gap-da-md border-b border-border py-da-xs">
                <span className="w-[110px] shrink-0 text-muted-foreground da-mono">{e.event}</span>
                <span className="min-w-0 flex-1 text-foreground da-body-small">
                  {describeRunEvent(e.event, e.data)}
                </span>
              </li>
            ))}
          </ol>
        </section>
      )}
    </AsyncRegion>
  );
}
