import { useState } from 'react';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { Field } from '../../design-system/Field';
import { Input } from '../../design-system/Input';
import { Menu } from '../../design-system/Menu';
import { Icon } from '../../design-system/Icon';
import { Select } from '../../design-system/Select';
import {
  SortableTh,
  TablePager,
  TableToolbar,
  tableEmptyRow,
  useTableView,
} from '../../design-system/tableView';
import { Tabs } from '../../design-system/Tabs';
import { useToast } from '../../design-system/Toast';
import { useAuth } from '../../lib/AuthProvider';
import { formatNumber } from '../../lib/formatVN';
import {
  addModel,
  getAiPolicy,
  getGpuLoad,
  getRoutingLog,
  listModelRoutes,
  MODEL_CHANGE_PENDING,
  rollbackModel,
  runModelEvals,
  saveAiPolicyRules,
  type AiPolicy,
  type AiPolicyRule,
  type GpuLoad,
  type ModelRoute,
} from '../../lib/v1/adminPlatform';
import { Unavailable } from '../../design-system/Unavailable';
import type { Page } from '../../lib/v1/client';
import { useV1, useV1Mutation, type V1State } from '../../lib/v1/useV1';
import { formatHour, formatLatency, pct } from './format';
import { Dialog } from '../../design-system/Dialog';
import { ProvidersTab, RoutingLogTab } from './ModelProviders';
import { AddProviderDialog } from './ProviderSetup';
import { RolesTab } from './ModelServing';
import { Table } from '../../design-system/Table';

/*
 * "P11 · Mô hình & chính sách AI" (UC-11-05 and UC-11-04) as four tabs (2436:15566): which
 * model serves each task with the GPU load now (2306:19746 drew 24 h, which the health call
 * does not keep), the org-wide AI guardrails,
 * the providers with the sensitivity routing rules, and the week's routing audit.
 *
 * Changes apply through their own dialogs: "Thêm mô hình" (2095:8757) registers and evaluates,
 * "Quay lại …" (2094:8469) rolls a task back, "Thêm provider" registers one pending AC06, and
 * the frontier switch is confirmed before it is saved. The policy tab saves its own rows
 * (PUT /v1/admin/ai-settings/{key}); the frame's page-level "Lưu" stays off the header.
 * The tab is screen state, not a route.
 *
 * The routing audit (GET /v1/admin/model-route-decisions) is compliance's, which an org admin
 * does not hold (separation of duties): without it the log tab and the Provider tab's log card
 * are left out and the log is not loaded.
 */
const RATE_LIMITS = [
  { value: '30', label: '30 yêu cầu/phút' },
  { value: '60', label: '60 yêu cầu/phút' },
  { value: '120', label: '120 yêu cầu/phút' },
];

type ModelsTab = 'roles' | 'tasks' | 'policy' | 'providers' | 'routing';

const TAB_LABELS: Record<ModelsTab, string> = {
  roles: 'Vai trò & model',
  tasks: 'Mô hình theo tác vụ',
  policy: 'Chính sách AI',
  providers: 'Provider',
  routing: 'Nhật ký định tuyến',
};

export default function ModelsPage() {
  const toast = useToast();
  const { me } = useAuth();
  const auditsRouting = me?.capabilities.includes('compliance') ?? false;
  const [tab, setTab] = useState<ModelsTab>('roles');
  const routes = useV1(['listModelRoutes'], listModelRoutes);
  const policy = useV1(['getAiPolicy'], getAiPolicy);
  const gpu = useV1(['getGpuLoad'], getGpuLoad);
  // The week's counts name the log tab and fill the Provider tab's card; three rows are enough.
  const routing = useV1(
    ['getRoutingLog', { page_size: 3 }],
    auditsRouting ? () => getRoutingLog({ page_size: 3 }) : null,
  );
  const [adding, setAdding] = useState(false);
  const [addingProvider, setAddingProvider] = useState(false);
  const [rollback, setRollback] = useState<ModelRoute | null>(null);

  const evaluate = useV1Mutation(runModelEvals, {
    onSuccess: () =>
      toast({ tone: 'success', message: 'Đã bắt đầu chạy bộ đánh giá cho mọi tác vụ.' }),
    onError: (e) => toast({ tone: 'error', message: e.message }),
  });

  const rollBack = useV1Mutation(rollbackModel, {
    invalidates: [['listModelRoutes']],
    onSuccess: (_, route) => {
      toast({
        tone: 'success',
        message: `“${route.task}” đã quay lại ${route.previous?.model_name}.`,
      });
      setRollback(null);
    },
  });
  const busy = evaluate.pending || rollBack.pending;

  const tabs = (Object.keys(TAB_LABELS) as ModelsTab[])
    .filter((value) => value !== 'routing' || auditsRouting)
    .map((value) => ({
      value,
      label:
        value === 'routing' && routing.data
          ? `${TAB_LABELS.routing} · ${formatNumber(routing.data.frontier_calls)}`
          : TAB_LABELS[value],
    }));

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Quản trị', 'Mô hình AI', TAB_LABELS[tab]]}
        title="Mô hình & chính sách AI"
        description="Mặc định chạy tại chỗ · frontier chỉ nhận ngữ cảnh nhãn Công khai · mỗi lời gọi ghi kiểm toán"
        actions={
          tab === 'tasks' ? (
            <>
              <Button onClick={() => evaluate.run()} disabled={busy}>
                Chạy bộ đánh giá
              </Button>
              <Unavailable reason={MODEL_CHANGE_PENDING}>
                <Button
                  kind="primary"
                  disabled={MODEL_CHANGE_PENDING !== null}
                  onClick={() => setAdding(true)}
                >
                  Thêm mô hình
                </Button>
              </Unavailable>
            </>
          ) : tab === 'providers' ? (
            <Button kind="primary" onClick={() => setAddingProvider(true)}>
              Thêm provider
            </Button>
          ) : undefined
        }
      />
      <div className="px-da-3xl pt-da-xl">
        <Tabs<ModelsTab>
          label="Mô hình và chính sách AI"
          items={tabs}
          value={tab}
          onChange={setTab}
        />
      </div>

      {tab === 'roles' && <RolesTab policy={policy} />}

      {tab === 'tasks' && (
        <div className="flex flex-1 max-[1279px]:flex-col">
          <div className="flex min-w-0 flex-1 flex-col gap-[14px] pl-da-3xl pr-da-2xl pt-da-xl pb-da-3xl">
            <h2 className="text-foreground da-heading-3">Mô hình theo tác vụ</h2>
            {MODEL_CHANGE_PENDING && (
              <p className="text-muted-foreground da-body-small">{MODEL_CHANGE_PENDING}</p>
            )}
            <ModelRoutesTable
              state={routes}
              onRollback={(route) => {
                rollBack.reset();
                setRollback(route);
              }}
            />
          </div>

          <aside
            aria-labelledby="gpu-title"
            className="flex w-[320px] shrink-0 flex-col gap-[10px] border-l border-border bg-background px-da-2xl pt-[20px] max-[1279px]:w-full max-[1279px]:border-l-0 max-[1279px]:border-t"
          >
            <h2 id="gpu-title" className="text-foreground da-heading-3">
              Tải GPU hiện tại
            </h2>
            <AsyncRegion state={gpu} what="tải GPU" skeletonRows={2}>
              {(data) => <GpuPanel data={data} />}
            </AsyncRegion>
          </aside>
        </div>
      )}

      {tab === 'policy' && (
        <div className="flex flex-col gap-[14px] px-da-3xl pt-da-xl pb-da-3xl">
          <AsyncRegion state={policy} what="chính sách AI" skeletonRows={4}>
            {(data) => <PolicyEditor policy={data} />}
          </AsyncRegion>
        </div>
      )}

      {tab === 'providers' && (
        <ProvidersTab policy={policy} routing={auditsRouting ? routing : null} />
      )}

      {tab === 'routing' && auditsRouting && <RoutingLogTab />}

      {adding && (
        <AddModelDialog
          onClose={() => setAdding(false)}
          onAdded={(route) => {
            setAdding(false);
            toast({
              tone: 'success',
              message: `Đã thêm ${route.model_name}; bộ đánh giá đang chạy trước khi định tuyến.`,
            });
          }}
        />
      )}

      {addingProvider && (
        <AddProviderDialog
          onClose={() => setAddingProvider(false)}
          onAdded={(provider) => {
            setAddingProvider(false);
            toast({
              tone: 'success',
              message:
                provider.kind === 'frontier'
                  ? `Đã thêm ${provider.name}; chỉ được định tuyến sau khi AC06 duyệt.`
                  : `Đã thêm ${provider.name}.`,
            });
          }}
        />
      )}

      <ConfirmDialog
        open={rollback !== null}
        tone="primary"
        title={`Quay lại ${rollback?.previous?.model_name ?? ''}?`}
        confirmLabel="Quay lại"
        loading={busy}
        error={rollBack.error?.message}
        onConfirm={() => rollback && rollBack.run(rollback)}
        onCancel={() => setRollback(null)}
      >
        {rollback?.previous && <RollbackConsequence route={rollback} />}
      </ConfirmDialog>
    </div>
  );
}

const RULE_HINT: Record<string, string> = {
  max_cost_per_run: 'Đồng. Lượt agent vượt mức thì dừng và trả lời từ phần đã có.',
  prompt_log_retention_days: 'Số ngày.',
};

const ruleText = (rule: AiPolicyRule) => (rule.value === null ? '' : String(rule.value));

/** The four guardrails an admin can set. Cost is what a turn may spend; the other rows are the org's words. */
function PolicyEditor({ policy }: { policy: AiPolicy }) {
  const toast = useToast();
  const serverKey = policy.rules.map((rule) => `${rule.key}=${ruleText(rule)}`).join('\n');
  const [seen, setSeen] = useState(serverKey);
  const [draft, setDraft] = useState<Record<string, string>>(() =>
    Object.fromEntries(policy.rules.map((rule) => [rule.key, ruleText(rule)])),
  );
  const [errors, setErrors] = useState<Record<string, string>>({});
  if (seen !== serverKey) {
    setSeen(serverKey);
    setDraft(Object.fromEntries(policy.rules.map((rule) => [rule.key, ruleText(rule)])));
    setErrors({});
  }

  const dirty = policy.rules.some((rule) => {
    const text = draft[rule.key] ?? '';
    return rule.kind === 'text' ? text !== ruleText(rule) : text.trim() !== ruleText(rule);
  });
  const save = useV1Mutation(saveAiPolicyRules, {
    invalidates: [['getAiPolicy']],
    onSuccess: () => toast({ tone: 'success', message: 'Đã lưu chính sách AI.' }),
    onError: (e) => toast({ tone: 'error', message: e.message }),
  });

  const onSave = () => {
    const nextErrors: Record<string, string> = {};
    const changes: { key: string; value: number | string }[] = [];
    for (const rule of policy.rules) {
      const raw = draft[rule.key] ?? '';
      const text = rule.kind === 'text' ? raw : raw.trim();
      if (text === ruleText(rule)) continue;
      if (rule.kind === 'text') {
        changes.push({ key: rule.key, value: raw });
        continue;
      }
      if (!/^\d+$/.test(text)) {
        nextErrors[rule.key] =
          rule.value === null
            ? 'Nhập một số từ 0 trở lên.'
            : 'Nhập một số từ 0 trở lên. Một mức đã lưu chưa xoá được.';
        continue;
      }
      changes.push({ key: rule.key, value: Number(text) });
    }
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0 || changes.length === 0) return;
    save.run(changes);
  };

  return (
    <>
      <div className="flex items-center justify-between gap-da-lg">
        <h2 className="text-foreground da-heading-3">Chính sách AI</h2>
        <Button
          kind="primary"
          disabled={!dirty || save.pending}
          loading={save.pending}
          onClick={onSave}
        >
          Lưu chính sách
        </Button>
      </div>
      <Table className="w-full border-collapse">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground da-caption">
            <th className="px-da-lg py-da-md font-normal">Quy định</th>
            <th className="w-[320px] py-da-md pr-da-lg font-normal">Giá trị</th>
          </tr>
        </thead>
        <tbody>
          {policy.rules.map((rule) => (
            <tr key={rule.key} className="border-b border-border text-foreground da-body-small">
              <td className="px-da-lg py-da-md align-top">{rule.label}</td>
              <td className="py-da-md pr-da-lg">
                <Field label={rule.label} hideLabel hint={RULE_HINT[rule.key]}>
                  <Input
                    value={draft[rule.key] ?? ''}
                    inputMode={rule.kind === 'text' ? 'text' : 'numeric'}
                    placeholder={rule.value === null ? 'Mặc định của gateway' : undefined}
                    error={errors[rule.key]}
                    onChange={(e) => {
                      const value = e.target.value;
                      setDraft((all) => ({ ...all, [rule.key]: value }));
                      setErrors((all) => {
                        if (!all[rule.key]) return all;
                        const next = { ...all };
                        delete next[rule.key];
                        return next;
                      });
                    }}
                  />
                </Field>
              </td>
            </tr>
          ))}
        </tbody>
      </Table>
    </>
  );
}

function ModelRoutesTable({
  state,
  onRollback,
}: {
  state: V1State<Page<ModelRoute>>;
  onRollback: (route: ModelRoute) => void;
}) {
  const items = state.data?.items ?? [];
  const view = useTableView(items, {
    search: (route) =>
      `${route.task} ${route.model_name} ${route.placement ?? ''} ${route.status === 'testing' ? 'đang đánh giá' : ''} ${route.fallback_name ?? ''} ${route.latency_p95_ms ? formatLatency(route.latency_p95_ms, true) : ''} ${pct(route.eval_score)}`,
    filters: [{ id: 'model', label: 'Mô hình', value: (route) => route.model_name }],
    sorts: [
      { id: 'task', value: (route) => route.task },
      { id: 'model', value: (route) => route.model_name },
      { id: 'fallback', value: (route) => route.fallback_name },
      { id: 'latency', value: (route) => route.latency_p95_ms },
      { id: 'eval', value: (route) => route.eval_score },
    ],
    pageSize: 50,
  });
  return (
    <AsyncRegion
      state={state}
      what="mô hình"
      skeletonRows={5}
      isEmpty={(p) => p.items.length === 0}
      empty={<p className="text-muted-foreground da-body-small">Chưa có tác vụ nào.</p>}
    >
      {() => (
        <div className="flex flex-col gap-da-lg">
          <TableToolbar view={view} placeholder="Tìm tác vụ, mô hình…" searchLabel="Tìm tác vụ" />
          <Table className="w-full border-collapse">
            <thead>
              <tr className="border-b border-border text-left text-muted-foreground da-caption">
                <SortableTh view={view} column="task" className="px-da-lg py-da-md font-normal">
                  Tác vụ
                </SortableTh>
                <SortableTh view={view} column="model" className="w-[212px] py-da-md font-normal">
                  Mô hình
                </SortableTh>
                <SortableTh
                  view={view}
                  column="fallback"
                  className="w-[192px] py-da-md font-normal"
                >
                  Dự phòng
                </SortableTh>
                <SortableTh view={view} column="latency" className="w-[112px] py-da-md font-normal">
                  Độ trễ p95
                </SortableTh>
                <SortableTh view={view} column="eval" className="w-[110px] py-da-md font-normal">
                  Bộ đánh giá
                </SortableTh>
                <SortableTh view={view} className="w-[40px]">
                  <span className="sr-only">Thao tác</span>
                </SortableTh>
              </tr>
            </thead>
            <tbody>
              {view.rows.map((route) => (
                <tr key={route.id} className="border-b border-border">
                  <td className="px-da-lg py-da-md text-foreground da-body-strong">{route.task}</td>
                  <td className="py-da-md text-foreground da-mono">
                    {route.model_name}
                    {route.placement && ` · ${route.placement}`}
                    {/* governance.model_config status: draft | testing | active | retired */}
                    {route.status === 'testing' && (
                      <span className="text-muted-foreground"> · đang đánh giá</span>
                    )}
                  </td>
                  <td className="py-da-md text-muted-foreground da-mono">
                    {route.fallback_name ?? '—'}
                  </td>
                  <td className="py-da-md text-foreground da-mono">
                    {route.latency_p95_ms ? formatLatency(route.latency_p95_ms, true) : '—'}
                  </td>
                  <td className="py-da-md text-foreground da-mono">{pct(route.eval_score)}</td>
                  <td className="py-da-xs text-right">
                    {/* Rolling back is the same PUT as adding, refused with 501 for now. */}
                    {route.previous && MODEL_CHANGE_PENDING === null && (
                      <Menu
                        label={`Thao tác với ${route.task}`}
                        items={[
                          {
                            label: `Quay lại ${route.previous.model_name}`,
                            icon: 'rollback',
                            onSelect: () => onRollback(route),
                          },
                        ]}
                      />
                    )}
                  </td>
                </tr>
              ))}
              {view.total === 0 && tableEmptyRow(6)}
            </tbody>
          </Table>
          <TablePager view={view} />
        </div>
      )}
    </AsyncRegion>
  );
}

function RollbackConsequence({ route }: { route: ModelRoute }) {
  const ratio = route.previous?.cost_ratio ?? 1;
  const cost =
    ratio === 1
      ? `Chi phí ${route.task.toLowerCase()} không đổi.`
      : `Chi phí ${route.task.toLowerCase()} ${ratio > 1 ? 'tăng' : 'giảm'} khoảng ${formatNumber(
          ratio > 1 ? ratio : 1 / ratio,
          { maxFractionDigits: 1 },
        )} lần.`;
  return (
    <>
      {cost}
      {route.eval_suite_name && ` Bộ đánh giá của ${route.eval_suite_name} sẽ chạy lại.`}
    </>
  );
}

/*
 * The load of each card at the health check, with the average. The health call is one instant
 * query, so there is no curve over the day and no peak to name.
 */
function GpuPanel({ data }: { data: GpuLoad }) {
  if (data.cards.length === 0)
    return <p className="text-muted-foreground da-body-small">Chưa có số liệu GPU.</p>;
  return (
    <>
      <ul className="flex flex-col gap-da-sm">
        {data.cards.map((card) => (
          <li key={card.name} className="flex flex-col gap-da-xs">
            <span className="flex justify-between text-foreground da-body-small">
              <span className="truncate">{card.name}</span>
              <span className="da-mono">{pct(card.utilization, 0)}</span>
            </span>
            <span className="h-1.5 overflow-hidden rounded-full bg-subtle" aria-hidden>
              <span
                className="block h-full bg-primary"
                style={{ width: `${Math.min(100, Math.max(0, card.utilization * 100))}%` }}
              />
            </span>
          </li>
        ))}
      </ul>
      <p className="text-muted-foreground da-body-small">
        Trung bình {pct(data.average, 0)} trên {data.cards.length} card · đo lúc{' '}
        {formatHour(data.checked_at)}.
      </p>
    </>
  );
}

function AddModelDialog({
  onClose,
  onAdded,
}: {
  onClose: () => void;
  onAdded: (route: { model_name: string }) => void;
}) {
  const [name, setName] = useState('');
  const [endpoint, setEndpoint] = useState('');
  const [tasks, setTasks] = useState('');
  const [limit, setLimit] = useState('60');
  const add = useV1Mutation(
    () =>
      addModel({
        name: name.trim(),
        endpoint: endpoint.trim(),
        task: tasks.trim(),
        rate_limit_per_min: Number(limit),
      }),
    { invalidates: [['listModelRoutes']], onSuccess: onAdded },
  );

  return (
    <Dialog
      size="sm"
      open
      title="Thêm mô hình"
      description="Mô hình chạy nội bộ; sẽ chạy bộ đánh giá trước khi được định tuyến."
      submitLabel="Thêm & đánh giá"
      submitting={add.pending}
      canSubmit={Boolean(name.trim() && endpoint.trim())}
      error={add.error?.message}
      onSubmit={() => add.run()}
      onClose={onClose}
    >
      <Field label="Tên">
        <Input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="LLM-M 24B (2026.10)"
        />
      </Field>
      <Field label="Địa chỉ">
        <Input
          value={endpoint}
          onChange={(e) => setEndpoint(e.target.value)}
          placeholder="http://llm-gw.noibo/m24"
        />
      </Field>
      <Field label="Tác vụ thử">
        <Input
          value={tasks}
          onChange={(e) => setTasks(e.target.value)}
          placeholder="Soạn báo cáo, tóm tắt"
        />
      </Field>
      <Field label="Giới hạn">
        <Select label="Giới hạn" options={RATE_LIMITS} value={limit} onChange={setLimit} />
      </Field>
      <p className="flex items-start gap-da-md rounded-md bg-info-subtle px-da-md py-da-sm text-foreground da-caption">
        <Icon name="agent" className="shrink-0 text-info" />
        Agent sẽ chạy bộ đánh giá của các tác vụ thử để so sánh với mô hình đang dùng.
      </p>
    </Dialog>
  );
}
