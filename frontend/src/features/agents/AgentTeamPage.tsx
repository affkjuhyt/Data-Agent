import { useMemo, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { LinkButton } from '../../components/shell/AppLink';
import { useCapabilities } from '../../components/shell/useCapabilities';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { DetailPanel } from '../../design-system/DetailPanel';
import { EmptyState } from '../../design-system/EmptyState';
import { ManagePage } from '../../design-system/ManagePage';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { useBulkAction } from '../../design-system/useBulkAction';
import { formatMoneyShort } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import { isLocked, lockAgent, retireAgent, unlockAgent } from '../../lib/v1/agentControl';
import { controlRun, listAgents, listRuns } from '../../lib/v1/api';
import { personNames } from '../../lib/v1/me';
import type { AgentDef, AgentRun, RunStatus } from '../../lib/v1/types';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { SubjectRequests } from '../inbox/SubjectRequests';
import { agentStatus, nowOf, sevenDaysText } from './agentStatus';

/*
 * "P13 · Đội agent" (2309:19811, UC-13-01) on ManagePage: status facet with counts, owner,
 * monthly budget, spent this month and the running config version per row, a detail panel for the
 * open agent, and Khoá / Mở khoá / Cho nghỉ hưu on the selected rows (one call per agent; a
 * refused agent is named with the api's reason). Those need `create_agent`, as the routes do.
 */
const NOW_TONE = {
  normal: 'text-foreground',
  waiting: 'text-warning',
  error: 'text-error',
} as const;
const LIVE: RunStatus[] = ['waiting_human', 'running', 'planning', 'paused', 'queued'];
const AGENT_NOUN = 'agent';

/** The run to show for "Đang làm gì": one waiting on a person first, then the newest live one. */
async function liveRunOf(agentId: string): Promise<string | undefined> {
  const runs = (await listRuns({ agent_id: agentId })).items;
  for (const status of LIVE) {
    const run = runs.find((r) => r.status === status);
    if (run) return run.id;
  }
  return undefined;
}

/** The run "Tạm dừng" stops: one that is actually moving, not one already waiting or paused. */
async function runningRunOf(agentId: string): Promise<AgentRun | undefined> {
  const runs = (await listRuns({ agent_id: agentId })).items;
  return runs.find((r) => r.status === 'running' || r.status === 'planning');
}

export default function AgentTeamPage() {
  const { dataSpace, navigate } = useAppState();
  const toast = useToast();
  const canManage = useCapabilities().has('create_agent');
  const agents = useV1(['listAgents'], listAgents);
  const items = useMemo(() => agents.data?.items ?? [], [agents.data]);
  const owners = useV1(
    ['personNames', 'agents', ...new Set(items.map((a) => a.owner_user_id))],
    items.length ? () => personNames(items.map((a) => a.owner_user_id)) : null,
  );
  const ownerOf = (agent: AgentDef) => owners.data?.get(agent.owner_user_id) ?? '';
  const view = useTableView(items, {
    search: (a) =>
      `${a.name} ${a.goal ?? ''} ${ownerOf(a)} ${nowOf(a).text} ${a.trigger_text ?? ''} ${agentStatus(a).label}`,
    filters: [{ id: 'status', label: 'Trạng thái', value: (a) => agentStatus(a).label }],
    sorts: [
      { id: 'name', value: (a) => a.name },
      { id: 'owner', value: ownerOf },
      { id: 'budget', value: (a) => Number(a.monthly_budget ?? 0) },
      { id: 'spent', value: (a) => Number(a.spent_this_month) },
      { id: 'version', value: (a) => a.current_config_version },
      { id: 'status', value: (a) => agentStatus(a).label },
    ],
  });
  const [openId, setOpenId] = useState<string | null>(null);
  const open = items.find((a) => a.id === openId);
  const [pausing, setPausing] = useState<{ agent: AgentDef; run: AgentRun } | null>(null);
  const pause = useV1Mutation((run: AgentRun) => controlRun(run.id, 'pause'), {
    invalidates: [['listAgents']],
    onSuccess: (_, run) => {
      setPausing(null);
      toast({ tone: 'success', message: `Đã tạm dừng ${run.code}` });
    },
  });
  const bulk = (verb: string, act: (agent: AgentDef) => Promise<unknown>, confirm?: string) => ({
    act,
    invalidates: [['listAgents']],
    verb,
    noun: AGENT_NOUN,
    name: (agent: AgentDef) => agent.name,
    confirm,
  });
  const lock = useBulkAction(
    bulk(
      'khoá',
      (agent) => lockAgent(agent.id),
      'Agent ngừng mọi lượt chạy và trigger; yêu cầu HITL đang mở chuyển cho chủ sở hữu. Có thể mở khoá sau.',
    ),
  );
  const unlock = useBulkAction(bulk('mở khoá', (agent) => unlockAgent(agent.id)));
  const retire = useBulkAction(
    bulk(
      'cho nghỉ hưu',
      (agent) =>
        retireAgent(agent.id).catch((e: Error) => {
          throw new Error(`${agent.name}: ${e.message}`);
        }),
      'Không trigger nào kích hoạt agent nữa; dữ liệu, lượt chạy và tài khoản được giữ nguyên.',
    ),
  );
  const askPause = (agent: AgentDef) =>
    runningRunOf(agent.id)
      .then((r) =>
        r
          ? setPausing({ agent, run: r })
          : toast({ tone: 'info', message: `${agent.name} không có lượt nào đang chạy` }),
      )
      .catch((e: Error) => toast({ tone: 'error', message: e.message }));
  const openLive = (agent: AgentDef) =>
    liveRunOf(agent.id)
      .then((runId) => (runId ? navigate('agents', 'RUN', runId) : navigate('agents', 'RUNS')))
      // The run list still answers the question when the lookup fails.
      .catch(() => navigate('agents', 'RUNS'));

  const summary = (() => {
    if (!agents.data) return undefined;
    const count = (label: string) => items.filter((a) => agentStatus(a).label === label).length;
    const spent = items.reduce((sum, a) => sum + Number(a.spent_this_month || 0), 0);
    return [
      `${items.length} agent trong ${dataSpace?.name ?? 'Data Space này'}`,
      `${count('Đang chạy')} đang chạy`,
      `${count('Chờ bạn')} chờ bạn`,
      `${count('Lỗi')} lỗi`,
      `chi phí tháng này ${formatMoneyShort(spent)}`,
    ].join(' · ');
  })();

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Agents', 'Đội agent']}
        title="Đội agent"
        description={summary}
        actions={
          <LinkButton area="agents" page="BUILDER" kind="primary">
            Tạo agent
          </LinkButton>
        }
      />
      <ManagePage
        view={view}
        noun="agent"
        searchPlaceholder="Tìm agent, chủ sở hữu hoặc việc đang làm"
        rowKey={(a) => a.id}
        rowLabel={(a) => a.name}
        loading={agents.loading && !agents.data}
        error={
          agents.error && !agents.data ? (
            <Notice
              tone="error"
              action={
                <Button kind="secondary" size="sm" onClick={agents.reload}>
                  Thử lại
                </Button>
              }
            >
              Không tải được danh sách agent. {agents.error.message}
            </Notice>
          ) : undefined
        }
        empty={
          <div className="px-6 py-6">
            <EmptyState
              icon="agent"
              title="Chưa có agent nào"
              description="Giao việc đầu tiên bằng lời, hoặc bắt đầu từ một agent mẫu."
              action={
                <LinkButton area="agents" page="BUILDER" kind="primary">
                  Tạo agent
                </LinkButton>
              }
            />
          </div>
        }
        onOpen={(a) => setOpenId(a.id)}
        openKey={openId}
        bulkActions={
          canManage
            ? (rows, clear) => (
                <>
                  <Button size="sm" kind="ghost" onClick={() => lock.run(rows, clear)}>
                    Khoá
                  </Button>
                  <Button size="sm" kind="ghost" onClick={() => unlock.run(rows, clear)}>
                    Mở khoá
                  </Button>
                  <Button size="sm" kind="ghost" onClick={() => retire.run(rows, clear)}>
                    Cho nghỉ hưu
                  </Button>
                </>
              )
            : undefined
        }
        rowActions={(agent) => [
          ...(agent.active_runs + agent.waiting_runs > 0
            ? [{ label: 'Đang làm gì', icon: 'eye' as const, onSelect: () => openLive(agent) }]
            : []),
          {
            label: 'Cấu hình',
            icon: 'settings' as const,
            onSelect: () => navigate('agents', 'AGENT', agent.id),
          },
          {
            label: 'Xem lượt chạy',
            icon: 'play' as const,
            onSelect: () => navigate('agents', 'RUNS'),
          },
          ...(agent.active_runs > 0
            ? [{ label: 'Tạm dừng lượt đang chạy', onSelect: () => askPause(agent) }]
            : []),
          ...(canManage
            ? [
                isLocked(agent)
                  ? {
                      label: 'Mở khoá',
                      icon: 'lock' as const,
                      onSelect: () => unlock.run([agent]),
                    }
                  : {
                      label: 'Khoá agent',
                      icon: 'lock' as const,
                      danger: true,
                      onSelect: () => lock.run([agent]),
                    },
                ...(agent.status === 'retired'
                  ? []
                  : [{ label: 'Cho nghỉ hưu', danger: true, onSelect: () => retire.run([agent]) }]),
              ]
            : []),
        ]}
        columns={[
          {
            id: 'name',
            header: 'Agent',
            cell: (a) => (
              <div className="flex min-w-0 flex-col">
                <span className="truncate font-medium">{a.name}</span>
                <span className="truncate text-[12px] text-muted-foreground">{a.goal}</span>
              </div>
            ),
          },
          { id: 'owner', header: 'Chủ sở hữu', cell: (a) => ownerOf(a) || '—' },
          {
            id: 'budget',
            header: 'Ngân sách tháng',
            cell: (a) => (a.monthly_budget === null ? '—' : formatMoneyShort(a.monthly_budget)),
          },
          {
            id: 'spent',
            header: 'Đã chi tháng này',
            cell: (a) => formatMoneyShort(a.spent_this_month),
          },
          {
            id: 'version',
            header: 'Phiên bản',
            cell: (a) => (a.current_config_version === null ? '—' : `v${a.current_config_version}`),
          },
          {
            header: 'Đang làm gì',
            cell: (a) => <span className={cn(NOW_TONE[nowOf(a).tone])}>{nowOf(a).text}</span>,
          },
          {
            id: 'status',
            header: 'Trạng thái',
            cell: (a) => {
              const status = agentStatus(a);
              return <StatusChip tone={status.tone}>{status.label}</StatusChip>;
            },
          },
        ]}
        detail={
          open && (
            <DetailPanel
              label={`Chi tiết ${open.name}`}
              title={open.name}
              onClose={() => setOpenId(null)}
              actions={
                <Button size="sm" onClick={() => navigate('agents', 'AGENT', open.id)}>
                  Mở cấu hình
                </Button>
              }
            >
              <SubjectRequests subjectKind="agent" subjectId={open.id} className="mx-0 mt-0 mb-3" />
              <dl className="flex flex-col gap-3 text-[13px]">
                {[
                  ['Mục tiêu', open.goal],
                  ['Khi nào chạy', open.trigger_text],
                  ['Được phép', open.permission_text],
                  ['7 ngày', sevenDaysText(open)],
                  ['Đang làm gì', nowOf(open).text],
                  ['Lý do dừng', open.paused_reason],
                ].map(([label, value]) =>
                  value ? (
                    <div key={label} className="flex flex-col gap-0.5">
                      <dt className="text-[12px] text-muted-foreground">{label}</dt>
                      <dd>{value}</dd>
                    </div>
                  ) : null,
                )}
              </dl>
            </DetailPanel>
          )
        }
      />
      <ConfirmDialog
        open={pausing !== null}
        title={`Tạm dừng ${pausing?.agent.name}?`}
        confirmLabel="Tạm dừng"
        loading={pause.pending}
        error={pause.error?.message}
        onCancel={() => {
          setPausing(null);
          pause.reset();
        }}
        onConfirm={() => pausing && pause.run(pausing.run)}
      >
        Lượt {pausing?.run.code} dừng an toàn ở bước hiện tại. Không có dữ liệu bị ghi dở. Có thể
        tiếp tục bất cứ lúc nào.
      </ConfirmDialog>
      {lock.dialog}
      {retire.dialog}
    </div>
  );
}
