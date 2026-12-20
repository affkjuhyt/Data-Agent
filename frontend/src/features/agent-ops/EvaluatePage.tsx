import { useEffect, useMemo, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { useCapabilities } from '../../components/shell/useCapabilities';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { EmptyState } from '../../design-system/EmptyState';
import { KpiCard } from '../../design-system/KpiCard';
import { ManagePage } from '../../design-system/ManagePage';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { StatusChip } from '../../design-system/StatusChip';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { Tabs } from '../../design-system/Tabs';
import { Textarea } from '../../design-system/Textarea';
import { useToast } from '../../design-system/Toast';
import { Tooltip } from '../../design-system/Tooltip';
import { formatNumber } from '../../lib/formatVN';
import {
  gateRules,
  loadReview,
  resolveRollout,
  rollbackRollout,
  setRolloutShare,
  type LiveStats,
  type Rollout,
} from '../../lib/v1/agentOps';
import type { components } from '../../lib/v1/schema';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { forbiddenOf, AccessDenied } from '../access/AccessDenied';
import { AddCaseDialog } from './AddCaseDialog';
import { EvalTimeline } from './EvalTimeline';
import { formatMeasure, formatThreshold, gateOf, rolloutStatus } from './format';

/*
 * "P13 · Đánh giá & triển khai" (2311:20138, UC-13-04/05): every deployment in progress, and for
 * one of them a new config version against the one it may replace — first on the eval set, then
 * side by side on live traffic — and the two decisions: roll back (with a reason) or widen the
 * share. Widening needs the quality gate (every eval criterion with a threshold within it) and
 * goes through "Xác nhận · rollout" (2094:8378); rolling back through "Xác nhận · rollback"
 * (2094:8361). The widen toast (2094:8040) can undo by restoring the previous share; a rollback
 * ends the deployment and is not undone. Holding the share is doing nothing: the quality gate
 * decides the next step (UC-13-05 step 4). Widening and rolling back need `create_agent`, adding
 * a case `steward`, as the routes do.
 *
 * /agents/evaluate lists the deployments; /agents/evaluate/{deployment_id} opens one. A link made
 * with an agent id opens that agent's deployment in progress.
 */
type Dialog = 'widen' | 'rollback' | null;
type Tab = 'current' | 'timeline';
type Deployment = components['schemas']['DeploymentView'];

const TABS: { value: Tab; label: string }[] = [
  { value: 'current', label: 'Hiện tại' },
  { value: 'timeline', label: 'Dòng thời gian' },
];
const TITLE = 'Đánh giá & triển khai';

export default function EvaluatePage() {
  const { routeId, navigate } = useAppState();
  const toast = useToast();
  const capabilities = useCapabilities();
  const canDeploy = capabilities.has('create_agent');
  const canSteward = capabilities.has('steward');
  const [tab, setTab] = useState<Tab>('current');
  const loaded = useV1<Rollout | null>(
    ['EvaluatePage.rollout', routeId],
    routeId ? () => resolveRollout(routeId) : null,
  );
  const review = useV1(['listDeployments', 'review'], routeId ? null : loadReview);
  // Actions answer with the new deployment; keep it rather than refetch, because the agent
  // drops its active deployment once it completes or is rolled back.
  const [current, setCurrent] = useState<Rollout | null>();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [adding, setAdding] = useState(false);
  // A rollback without a reason is caught here, before anything is sent.
  const [invalid, setInvalid] = useState<string>();
  const [reason, setReason] = useState('');

  useEffect(() => {
    setCurrent(undefined);
    setTab('current');
  }, [routeId]);

  const state = { ...loaded, data: current !== undefined ? current : loaded.data };
  const rollout = state.data ?? undefined;

  const action = useV1Mutation(
    ({ call }: { call: () => Promise<Rollout>; done: (next: Rollout) => void }) => call(),
    {
      invalidates: [['listDeployments']],
      onSuccess: (next, { done }) => {
        setCurrent(next);
        setDialog(null);
        done(next);
      },
    },
  );
  const sending = action.pending;
  const error = invalid ?? action.error?.message;
  const clearError = () => {
    setInvalid(undefined);
    action.reset();
  };
  const act = (call: () => Promise<Rollout>, done: (next: Rollout) => void) => {
    setInvalid(undefined);
    action.run({ call, done });
  };

  const undoTo = (r: Rollout, pct: number) => () => {
    act(
      () => setRolloutShare(r, pct),
      () => {},
    );
  };

  const header = (
    <Header
      rollout={rollout}
      detail={Boolean(routeId)}
      tabs={<Tabs<Tab> label="Phần của trang" items={TABS} value={tab} onChange={setTab} />}
      sending={sending}
      canDeploy={canDeploy}
      onBack={() => navigate('agents', 'EVALUATE')}
      onWiden={() => {
        clearError();
        setDialog('widen');
      }}
      onRollback={() => {
        clearError();
        setReason('');
        setDialog('rollback');
      }}
    />
  );

  if (tab === 'timeline')
    return (
      <div className="flex min-h-full flex-col">
        {header}
        {routeId ? (
          <AsyncRegion
            state={state}
            what="phiên bản đang thử"
            isEmpty={(r) => r === null}
            empty={<NoActiveVersion />}
          >
            {(r) => r && <EvalTimeline agentId={r.agent_id} canEdit={canSteward} />}
          </AsyncRegion>
        ) : (
          <AgentTimeline review={review} canEdit={canSteward} />
        )}
      </div>
    );

  return (
    <div className="flex min-h-full flex-col">
      {header}
      {!routeId && (
        <DeploymentList state={review} onOpen={(d) => navigate('agents', 'EVALUATE', d.id)} />
      )}
      {routeId && (
        <AsyncRegion
          state={state}
          what="phiên bản đang thử"
          skeletonRows={6}
          isEmpty={(r) => r === null}
          empty={<NoActiveVersion />}
        >
          {(r) =>
            r && (
              <RolloutBody
                rollout={r}
                error={dialog === null ? error : undefined}
                onAddCase={canSteward ? () => setAdding(true) : undefined}
              />
            )
          }
        </AsyncRegion>
      )}

      {rollout && (
        <Dialogs
          rollout={rollout}
          dialog={dialog}
          sending={sending}
          error={error}
          adding={adding}
          reason={reason}
          onReason={setReason}
          onCancel={() => setDialog(null)}
          onWiden={(r, pct) =>
            act(
              () => setRolloutShare(r, pct),
              (next) =>
                toast({
                  tone: 'success',
                  message: `v${next.candidate_version} đang nhận ${next.candidate_share_pct}% lượt chạy`,
                  // A completed deployment takes no traffic change, so 100% has no undo.
                  action:
                    next.status === 'rolling'
                      ? { label: 'Lùi lại', onClick: undoTo(next, r.candidate_share_pct) }
                      : undefined,
                }),
            )
          }
          onRollback={(r) => {
            if (!reason.trim()) {
              setInvalid('Ghi lý do quay lui.');
              return;
            }
            act(
              () => rollbackRollout(r, reason.trim()),
              (next) =>
                toast({
                  tone: 'success',
                  message:
                    next.baseline_version === null
                      ? `v${next.candidate_version} ngừng nhận lượt mới`
                      : `Đã lùi về v${next.baseline_version} · v${next.candidate_version} ngừng nhận lượt mới`,
                }),
            );
          }}
          onCloseAdd={() => setAdding(false)}
          onAdded={() => {
            setAdding(false);
            if (rollout.eval_set)
              setCurrent({
                ...rollout,
                eval_set: { ...rollout.eval_set, case_count: rollout.eval_set.case_count + 1 },
              });
            toast({ tone: 'success', message: 'Đã thêm tình huống vào bộ thử' });
          }}
        />
      )}
    </div>
  );
}

function Header({
  rollout: r,
  detail,
  tabs,
  sending,
  canDeploy,
  onBack,
  onWiden,
  onRollback,
}: {
  rollout?: Rollout;
  detail: boolean;
  tabs: React.ReactNode;
  sending: boolean;
  canDeploy: boolean;
  onBack: () => void;
  onWiden: () => void;
  onRollback: () => void;
}) {
  const back = detail && (
    <Button kind="ghost" onClick={onBack}>
      Tất cả triển khai
    </Button>
  );
  if (!r)
    return (
      <PageHeader
        bordered
        breadcrumb={['Agents', TITLE]}
        title={detail ? 'Phiên bản đang thử' : TITLE}
        description={
          detail ? undefined : 'Các phiên bản đang nhận một phần lượt chạy thật hoặc chờ duyệt.'
        }
        tabs={tabs}
        actions={back}
      />
    );
  const status = rolloutStatus(r);
  const gate = gateOf(r);
  const live = r.status === 'rolling' && canDeploy;
  const baseline = r.baseline_version === null ? 'bản cũ' : `v${r.baseline_version}`;
  const widen = r.next_share_pct !== null && (
    <Button kind="primary" disabled={!gate.open} onClick={onWiden}>
      Tăng lên {r.next_share_pct}%
    </Button>
  );
  return (
    <PageHeader
      bordered
      breadcrumb={['Agents', r.agent_name, 'Phiên bản']}
      title={
        <span className="flex items-center gap-[10px]">
          {r.agent_name} · v{r.candidate_version}
          <StatusChip tone={status.tone}>{status.label}</StatusChip>
        </span>
      }
      description={
        [
          r.change_summary,
          r.status === 'rolling' && `đang chạy ${r.candidate_share_pct}% lượt cùng ${baseline}`,
        ]
          .filter(Boolean)
          .join(' · ') || undefined
      }
      tabs={tabs}
      actions={
        <>
          {back}
          {live && r.baseline_version !== null && (
            <Button kind="ghost" loading={sending} onClick={onRollback}>
              Quay lại v{r.baseline_version}
            </Button>
          )}
          {live &&
            widen &&
            (gate.open ? (
              widen
            ) : (
              <Tooltip
                content={`Cổng chất lượng mới đạt ${gate.passed}/${gate.total}; chưa thể tăng.`}
              >
                {widen}
              </Tooltip>
            ))}
        </>
      }
    />
  );
}

const emptyBox = (props: { title: string; description: string }) => (
  <div className="px-da-3xl pt-da-xl">
    <EmptyState icon="layers" {...props} />
  </div>
);

const NoDeployments = () =>
  emptyBox({
    title: 'Chưa có triển khai nào',
    description: 'Không có phiên bản nào đang được thử hoặc chờ duyệt.',
  });

const NoActiveVersion = () =>
  emptyBox({
    title: 'Chưa có phiên bản nào đang thử',
    description:
      'Agent này không có phiên bản nào đang triển khai. Khi có phiên bản mới, nó chạy bộ đánh giá rồi nhận một phần lượt chạy thật trước khi thay phiên bản cũ.',
  });

const DEPLOYMENT_STATUS = {
  rolling: { tone: 'info', label: 'Đang triển khai' },
  pending_approval: { tone: 'warning', label: 'Chờ duyệt' },
} as const;
const statusOf = (d: Deployment) =>
  DEPLOYMENT_STATUS[d.status as keyof typeof DEPLOYMENT_STATUS] ?? {
    tone: 'neutral' as const,
    label: d.status,
  };

function DeploymentList({
  state,
  onOpen,
}: {
  state: ReturnType<typeof useV1<Awaited<ReturnType<typeof loadReview>>>>;
  onOpen: (d: Deployment) => void;
}) {
  const { data } = state;
  const rows = useMemo(() => (data ? [...data.rolling, ...data.pending] : []), [data]);
  const view = useTableView(rows, {
    search: (d) => `${d.agent_name} v${d.config_version} ${statusOf(d).label}`,
    filters: [{ id: 'status', label: 'Trạng thái', value: (d) => statusOf(d).label }],
    sorts: [
      { id: 'agent', value: (d) => d.agent_name },
      { id: 'version', value: (d) => d.config_version },
      { id: 'traffic', value: (d) => d.traffic_pct },
      { id: 'status', value: (d) => statusOf(d).label },
    ],
  });
  const access = forbiddenOf(state.error, 'các đợt triển khai');
  const cards = [
    ['Đang triển khai', data?.rolling.length],
    ['Chờ duyệt', data?.pending.length],
    ['Rollback 30 ngày', data?.rolledBackCount],
  ] as const;
  return (
    <>
      <div className="grid grid-cols-3 gap-da-lg px-da-3xl pt-da-xl max-[767px]:grid-cols-1 max-[767px]:px-da-md">
        {cards.map(([label, count]) => (
          <div key={label} role="group" aria-label={label} className="contents">
            <KpiCard
              label={label}
              value={count === undefined ? undefined : formatNumber(count)}
              state={count === undefined ? 'loading' : 'default'}
            />
          </div>
        ))}
      </div>
      <ManagePage
        view={view}
        noun="triển khai"
        searchPlaceholder="Tìm agent hoặc phiên bản"
        rowKey={(d) => d.id}
        rowLabel={(d) => `${d.agent_name} v${d.config_version}`}
        loading={state.loading && !data}
        error={
          state.error && !data ? (
            access ? (
              <AccessDenied access={access} />
            ) : (
              <Notice
                tone="error"
                action={
                  <Button kind="secondary" size="sm" onClick={state.reload}>
                    Thử lại
                  </Button>
                }
              >
                Không tải được các đợt triển khai. {state.error.message}
              </Notice>
            )
          ) : undefined
        }
        empty={<NoDeployments />}
        onOpen={onOpen}
        columns={[
          {
            id: 'agent',
            header: 'Agent',
            cell: (d) => <span className="font-medium">{d.agent_name}</span>,
          },
          { id: 'version', header: 'Phiên bản', cell: (d) => `v${d.config_version}` },
          { id: 'traffic', header: 'Lưu lượng', cell: (d) => `${d.traffic_pct}%` },
          { header: 'Cổng tự quay lui', cell: (d) => `${gateRules(d.gates).length} cổng` },
          {
            id: 'status',
            header: 'Trạng thái',
            cell: (d) => <StatusChip tone={statusOf(d).tone}>{statusOf(d).label}</StatusChip>,
          },
        ]}
      />
    </>
  );
}

/** The timeline of the list view needs an agent: the one of a deployment in the table. */
function AgentTimeline({
  review,
  canEdit,
}: {
  review: ReturnType<typeof useV1<Awaited<ReturnType<typeof loadReview>>>>;
  canEdit: boolean;
}) {
  const [chosen, setChosen] = useState<string>();
  const agents = useMemo(() => {
    const all = [...(review.data?.rolling ?? []), ...(review.data?.pending ?? [])];
    return [...new Map(all.map((d) => [d.agent_id, d.agent_name])).entries()];
  }, [review.data]);
  const agentId = chosen ?? agents[0]?.[0];
  return (
    <AsyncRegion
      state={review}
      what="các đợt triển khai"
      isEmpty={() => agents.length === 0}
      empty={<NoDeployments />}
    >
      {() => (
        <>
          {agents.length > 1 && (
            <div className="px-da-3xl pt-da-xl">
              <Select<string>
                label="Agent"
                options={agents.map(([value, label]) => ({ value, label }))}
                value={agentId ?? ''}
                onChange={setChosen}
              />
            </div>
          )}
          {agentId && <EvalTimeline key={agentId} agentId={agentId} canEdit={canEdit} />}
        </>
      )}
    </AsyncRegion>
  );
}

function RolloutBody({
  rollout: r,
  error,
  onAddCase,
}: {
  rollout: Rollout;
  error?: string;
  onAddCase?: () => void;
}) {
  const baseShare = 100 - r.candidate_share_pct;
  const baseline = r.baseline_version === null ? 'bản cũ' : `v${r.baseline_version}`;
  return (
    <>
      {error && (
        <p role="alert" className="px-da-3xl pt-da-md text-error da-caption">
          {error}
        </p>
      )}
      <div className="flex flex-1 items-stretch">
        <div className="flex min-w-0 flex-1 flex-col gap-[14px] pb-da-3xl pl-da-3xl pr-da-2xl pt-da-xl">
          {r.eval_set ? (
            <EvalTable rollout={r} evalSet={r.eval_set} onAddCase={onAddCase} />
          ) : (
            <p className="text-muted-foreground da-body-small">
              v{r.candidate_version} chưa có kết quả bộ đánh giá.
            </p>
          )}

          {/* deployment.observed has no writer yet: without numbers the comparison is left out
              rather than promised. */}
          {r.live && (
            <>
              <h2 className="text-foreground da-heading-3">Chạy thật song song</h2>
              <LiveTable
                rows={LIVE_ROWS}
                live={r.live}
                windowDays={r.live.window_days}
                baselineLabel={`${baseline} · ${baseShare}%`}
                candidateLabel={`v${r.candidate_version} · ${r.candidate_share_pct}%`}
              />
            </>
          )}
        </div>

        <aside className="flex w-[340px] shrink-0 flex-col gap-[10px] border-l border-border bg-background px-da-2xl pt-[20px] max-[1279px]:hidden">
          {r.auto_rollback_rules.length > 0 && (
            <h2 className="text-foreground da-heading-3">Tự quay lui khi</h2>
          )}
          {r.auto_rollback_rules.map((rule) => (
            <p key={rule} className="text-foreground da-body-small">
              · {rule}
            </p>
          ))}
          <p className="text-muted-foreground da-body-small">
            Quay lui đưa toàn bộ lượt chạy về {baseline} trong vài giây; lượt đang chạy của v
            {r.candidate_version} chạy nốt và được đánh dấu.
          </p>
        </aside>
      </div>
    </>
  );
}

function Dialogs({
  rollout: r,
  dialog,
  sending,
  error,
  adding,
  reason,
  onReason,
  onCancel,
  onWiden,
  onRollback,
  onCloseAdd,
  onAdded,
}: {
  rollout: Rollout;
  dialog: Dialog;
  sending: boolean;
  error?: string;
  adding: boolean;
  reason: string;
  onReason: (reason: string) => void;
  onCancel: () => void;
  onWiden: (r: Rollout, pct: number) => void;
  onRollback: (r: Rollout) => void;
  onCloseAdd: () => void;
  onAdded: () => void;
}) {
  const gate = gateOf(r);
  const next = r.next_share_pct;
  return (
    <>
      <ConfirmDialog
        open={dialog === 'widen' && next !== null}
        tone="primary"
        title={`Tăng v${r.candidate_version} lên ${next}% lượt chạy?`}
        confirmLabel={`Tăng lên ${next}%`}
        loading={sending}
        error={error}
        onCancel={onCancel}
        onConfirm={() => next !== null && onWiden(r, next)}
      >
        Cổng chất lượng đã đạt {gate.passed}/{gate.total}. Điều kiện tự lùi vẫn áp dụng.
      </ConfirmDialog>
      <ConfirmDialog
        open={dialog === 'rollback'}
        title={`Lùi về v${r.baseline_version}?`}
        confirmLabel={`Lùi về v${r.baseline_version}`}
        loading={sending}
        error={error}
        onCancel={onCancel}
        onConfirm={() => onRollback(r)}
      >
        <span className="flex flex-col gap-da-sm">
          v{r.candidate_version} ngừng nhận lượt mới; lượt đang chạy giữ phiên bản lúc bắt đầu. Kết
          quả bộ thử v{r.candidate_version} được giữ để xem lại.
          <Textarea
            aria-label="Lý do quay lui"
            placeholder="Lý do quay lui (bắt buộc)"
            value={reason}
            onChange={(e) => onReason(e.target.value)}
            rows={2}
          />
        </span>
      </ConfirmDialog>
      {r.eval_set && (
        <AddCaseDialog
          open={adding}
          agentId={r.agent_id}
          evalSetId={r.eval_set.id}
          onClose={onCloseAdd}
          onAdded={onAdded}
        />
      )}
    </>
  );
}

const dash = (v: number | null, suffix = '') => (v === null ? '—' : `${formatNumber(v)}${suffix}`);

const LIVE_ROWS: [string, (s: LiveStats) => string][] = [
  ['Lượt chạy', (s) => dash(s.runs)],
  ['Cần người duyệt', (s) => dash(s.needs_approval_pct, '%')],
  ['Lỗi', (s) => dash(s.errors)],
];

function EvalTable({
  rollout: r,
  evalSet,
  onAddCase,
}: {
  rollout: Rollout;
  evalSet: NonNullable<Rollout['eval_set']>;
  onAddCase?: () => void;
}) {
  const view = useTableView(evalSet.criteria, {
    search: (c) =>
      `${c.label} ${formatMeasure(c.baseline, c.unit)} ${formatMeasure(c.candidate, c.unit)} ${formatThreshold(c)}`,
    filters: [{ id: 'unit', label: 'Đơn vị', value: (c) => c.unit || 'Không đơn vị' }],
    sorts: [
      { id: 'label', value: (c) => c.label },
      { id: 'baseline', value: (c) => formatMeasure(c.baseline, c.unit) },
      { id: 'candidate', value: (c) => formatMeasure(c.candidate, c.unit) },
      { id: 'threshold', value: (c) => formatThreshold(c) },
    ],
    pageSize: 50,
  });
  return (
    <>
      <div className="flex items-center gap-da-md">
        <h2 className="flex-1 text-foreground da-heading-3">
          Bộ đánh giá · {formatNumber(evalSet.case_count)} tình huống
        </h2>
        {onAddCase && (
          <Button size="sm" kind="ghost" icon="plus" onClick={onAddCase}>
            Thêm tình huống
          </Button>
        )}
      </div>
      <TableToolbar view={view} placeholder="Tìm tiêu chí…" searchLabel="Tìm tiêu chí" />
      <table className="w-full table-fixed border-collapse">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground da-caption">
            <SortableTh view={view} column="label" className="px-da-lg py-da-md font-normal">
              Tiêu chí
            </SortableTh>
            <SortableTh
              view={view}
              column="baseline"
              className="w-[100px] px-da-lg py-da-md font-normal"
            >
              {r.baseline_version === null ? 'Bản cũ' : `v${r.baseline_version}`}
            </SortableTh>
            <SortableTh
              view={view}
              column="candidate"
              className="w-[100px] px-da-lg py-da-md font-normal"
            >
              v{r.candidate_version}
            </SortableTh>
            <SortableTh
              view={view}
              column="threshold"
              className="w-[100px] px-da-lg py-da-md font-normal"
            >
              Ngưỡng
            </SortableTh>
          </tr>
        </thead>
        <tbody>
          {view.rows.map((c) => (
            <tr key={c.key} className="border-b border-border">
              <td className="px-da-lg py-[9px] text-foreground da-body-small">{c.label}</td>
              <td className="px-da-lg py-[9px] text-muted-foreground da-mono">
                {formatMeasure(c.baseline, c.unit)}
              </td>
              <td className="px-da-lg py-[9px] text-foreground da-mono">
                {formatMeasure(c.candidate, c.unit)}
              </td>
              <td className="px-da-lg py-[9px] text-muted-foreground da-mono">
                {formatThreshold(c)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <TablePager view={view} />
    </>
  );
}

function LiveTable({
  rows,
  live,
  windowDays,
  baselineLabel,
  candidateLabel,
}: {
  rows: [string, (s: LiveStats) => string][];
  live: NonNullable<Rollout['live']>;
  windowDays: number | null;
  baselineLabel: string;
  candidateLabel: string;
}) {
  const records = rows.map(([label, read]) => ({
    label,
    baseline: read(live.baseline),
    candidate: read(live.candidate),
  }));
  const view = useTableView(records, {
    search: (row) => `${row.label} ${row.baseline} ${row.candidate}`,
    filters: [{ id: 'metric', label: 'Chỉ số', value: (row) => row.label }],
    sorts: [
      { id: 'metric', value: (row) => row.label },
      { id: 'baseline', value: (row) => row.baseline },
      { id: 'candidate', value: (row) => row.candidate },
    ],
    pageSize: 50,
  });
  return (
    <>
      <TableToolbar view={view} placeholder="Tìm chỉ số…" searchLabel="Tìm chỉ số chạy thật" />
      <table className="w-full table-fixed border-collapse">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground da-caption">
            <SortableTh view={view} column="metric" className="px-da-lg py-da-md font-normal">
              Chỉ số{windowDays !== null && ` ${windowDays} ngày`}
            </SortableTh>
            <SortableTh
              view={view}
              column="baseline"
              className="w-[120px] px-da-lg py-da-md font-normal"
            >
              {baselineLabel}
            </SortableTh>
            <SortableTh
              view={view}
              column="candidate"
              className="w-[120px] px-da-lg py-da-md font-normal"
            >
              {candidateLabel}
            </SortableTh>
          </tr>
        </thead>
        <tbody>
          {view.rows.map((row) => (
            <tr key={row.label} className="border-b border-border text-foreground">
              <td className="px-da-lg py-[9px] da-body-small">{row.label}</td>
              <td className="px-da-lg py-[9px] da-mono">{row.baseline}</td>
              <td className="px-da-lg py-[9px] da-mono">{row.candidate}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <TablePager view={view} />
    </>
  );
}
