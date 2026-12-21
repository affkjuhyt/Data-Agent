import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Checkbox } from '../../design-system/Checkbox';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { Dialog } from '../../design-system/Dialog';
import { EmptyState } from '../../design-system/EmptyState';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { Field } from '../../design-system/Field';
import { Segmented } from '../../design-system/Segmented';
import { StatusChip } from '../../design-system/StatusChip';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { Textarea } from '../../design-system/Textarea';
import { Tabs } from '../../design-system/Tabs';
import { useToast } from '../../design-system/Toast';
import { Tooltip } from '../../design-system/Tooltip';
import { useCapabilities } from '../../components/shell/useCapabilities';
import { formatMoneyShort } from '../../lib/formatVN';
import { patchAgent, startEvalRun } from '../../lib/v1/agentControl';
import { listRuns } from '../../lib/v1/api';
import { V1Error } from '../../lib/v1/client';
import type { AgentRun } from '../../lib/v1/types';
import {
  activateAgent,
  getAgent,
  saveConfig,
  saveTriggers,
  type AgentConfig,
  type AgentDetail,
  type AgentTool,
  type AgentTrigger,
  type Autonomy,
  type Checkpoint,
  type TriggerKind,
} from '../../lib/v1/agentBuilder';
import { listSkills, listTools } from '../../lib/v1/skills';
import { ToolLibrary } from '../skills/ToolLibrary';
import { SkillPickerDialog } from './SkillPickerDialog';
import { invalidateV1, useV1, useV1Mutation } from '../../lib/v1/useV1';
import { agentStatus } from '../agents/agentStatus';
import { runStatus } from '../agents/runStatus';
import { CopyAgentDialog } from '../agents/CopyAgentDialog';
import { SaveTemplateDialog } from '../agents/SaveTemplateDialog';
import { MemoryTab } from './MemoryTab';
import { VersionsTab } from './VersionsTab';
import { isAskable } from '../../lib/sampleQuestion';
import { SuggestedQuestions } from './SuggestedQuestions';
import { TestRunDrawer, useTestRun } from './TestRunDrawer';
import { AccessDenied, forbiddenOf } from '../access/AccessDenied';
import { SubjectRequests } from '../inbox/SubjectRequests';
import { Table } from '../../design-system/Table';

/*
 * One agent, addressed /agents/agent/<id>, with the tabs of the P13 agent frames: "Cấu hình"
 * (2309:20146, UC-13-02/03: triggers, autonomy, when to stop and ask, permissions and tools) and
 * "Bộ nhớ" (2310:20345, UC-13-07). "Phiên bản" holds the config history and the rollback;
 * "Lượt chạy" lists this agent's runs.
 *
 * Saving never edits a version in place (BR-69): config changes, the goal included, become version
 * n+1, which must pass its test suite before it runs for real. Only the name and the monthly
 * budget are edited in place (PATCH, If-Match).
 *
 * Triggers are shown, not edited: A2 has no read of the trigger rows (only AgentView.trigger_text
 * in words) and PUT /triggers replaces the whole set with TriggerIn rows, which carry no wording
 * for the server to parse. An edit here would either wipe rows the page never read or save a
 * schedule without its cron.
 */
type Tab = 'config' | 'versions' | 'runs' | 'memory';
type SkillMode = 'off' | 'all' | 'selected';

const SKILL_MODE: { value: SkillMode; label: string }[] = [
  { value: 'off', label: 'Không dùng' },
  { value: 'all', label: 'Tất cả' },
  { value: 'selected', label: 'Chọn riêng' },
];

const TABS: { value: Tab; label: string }[] = [
  { value: 'config', label: 'Cấu hình' },
  { value: 'versions', label: 'Phiên bản' },
  { value: 'runs', label: 'Lượt chạy' },
  { value: 'memory', label: 'Bộ nhớ' },
];

const AUTONOMY: { value: Autonomy; label: string }[] = [
  { value: 'suggest_only', label: 'Chỉ gợi ý' },
  { value: 'propose_approve', label: 'Đề xuất, người duyệt' },
  { value: 'act_then_report', label: 'Tự làm, báo sau' },
];

const TRIGGER_KIND: Record<TriggerKind, string> = {
  schedule: 'Theo lịch',
  event: 'Sự kiện',
  threshold: 'Ngưỡng',
  agent_call: 'Agent khác gọi',
  manual: 'Thủ công',
};

const TRIGGERS_APPLY = 'Trigger áp dụng ngay khi lưu, không tạo phiên bản cấu hình mới.';

export default function AgentConfigPage() {
  const { routeId } = useAppState();
  const agent = useV1(['getAgent', routeId], routeId ? () => getAgent(routeId) : null);
  // A agent in a Data Space the viewer may not read: the designed "Thiếu quyền" state.
  const forbidden = forbiddenOf(agent.error);
  if (forbidden) return <AccessDenied access={forbidden} />;
  return (
    <>
      <SubjectRequests subjectKind="agent" subjectId={routeId} />
      <AsyncRegion state={agent} what="agent">
        {(detail) =>
          detail.config ? (
            <AgentBody key={detail.config.id} agent={{ ...detail, config: detail.config }} />
          ) : (
            <EmptyState
              title={`${detail.name} chưa có cấu hình`}
              description="Agent chưa có phiên bản cấu hình nào để xem hay chạy thử."
            />
          )
        }
      </AsyncRegion>
    </>
  );
}

function AgentBody({ agent }: { agent: AgentDetail & { config: AgentConfig } }) {
  const { navigate } = useAppState();
  const toast = useToast();
  // Prompt Studio's save opens the versions tab (?tab=versions).
  const [tab, setTab] = useState<Tab>(() =>
    new URLSearchParams(window.location.search).get('tab') === 'versions' ? 'versions' : 'config',
  );
  const [autonomy, setAutonomy] = useState<Autonomy>(agent.config.autonomy);
  const [checkpoints, setCheckpoints] = useState<Checkpoint[]>(agent.config.checkpoints);
  const [tools, setTools] = useState<AgentTool[]>(agent.config.tools);
  // "All" is a save-time snapshot (owner decision), so a loaded config with ids reads as Selected.
  const [skillMode, setSkillMode] = useState<SkillMode>(
    agent.config.skill_ids.length ? 'selected' : 'off',
  );
  const [skillIds, setSkillIds] = useState<string[]>(agent.config.skill_ids);
  const [picker, setPicker] = useState<'tools' | 'skills' | null>(null);
  const skills = useV1(['listSkills'], () => listSkills());
  const toolsCatalog = useV1(['listTools'], listTools);
  const allSkillIds = skills.data?.items.map((s) => s.id) ?? [];
  const effectiveSkillIds = skillMode === 'all' ? allSkillIds : skillMode === 'off' ? [] : skillIds;
  const [addingMemory, setAddingMemory] = useState(false);
  const test = useTestRun();
  const [dialog, setDialog] = useState<'copy' | 'template' | null>(null);
  const canManage = useCapabilities().has('create_agent');
  const [goal, setGoal] = useState(agent.config.goal);
  const [name, setName] = useState(agent.name);
  const savedBudget = agent.monthly_budget === null ? '' : String(agent.monthly_budget);
  const [budget, setBudget] = useState(savedBudget);
  // GET /v1/agents/{id} carries every trigger with every field, and PUT replaces the set: the
  // page edits schedules and on/off, and sends the whole set back (lib/v1 saveTriggers).
  const savedTriggers = agent.triggers ?? [];
  const [triggers, setTriggers] = useState<AgentTrigger[]>(savedTriggers);
  const triggersDirty = triggers.some(
    (t, i) => t.cron !== savedTriggers[i]?.cron || t.enabled !== savedTriggers[i]?.enabled,
  );
  const saveTriggerEdits = useV1Mutation(() => saveTriggers(agent.id, triggers), {
    invalidates: [['getAgent']],
    onSuccess: () => toast({ tone: 'success', message: 'Đã lưu trigger' }),
  });

  const budgetValid = /^(\d+(\.\d+)?)?$/.test(budget.trim());
  const infoDirty = name.trim() !== agent.name || budget.trim() !== savedBudget;
  const saveInfo = useV1Mutation(
    () =>
      patchAgent(agent.id, {
        name: name.trim(),
        monthly_budget: budget.trim() === '' ? null : budget.trim(),
      }),
    {
      invalidates: [['getAgent'], ['listAgents']],
      onSuccess: () => toast({ tone: 'success', message: 'Đã lưu thông tin agent' }),
      // The etag hashes the whole agent, runs included: read it again and let the user retry.
      onError: (e) => {
        if (e instanceof V1Error && e.status === 412) invalidateV1([['getAgent']]);
      },
    },
  );
  const evaluate = useV1Mutation(() => startEvalRun(agent.id, agent.config.version), {
    onSuccess: () => {
      toast({ tone: 'success', message: `Đã bắt đầu đánh giá v${agent.config.version}` });
      navigate('agents', 'EVALUATE', agent.id);
    },
  });

  const toolsChanged =
    tools.length !== agent.config.tools.length ||
    tools.some(
      (t, i) =>
        t.tool !== agent.config.tools[i]?.tool ||
        t.permission_level !== agent.config.tools[i]?.permission_level ||
        t.requires_checkpoint !== agent.config.tools[i]?.requires_checkpoint,
    );
  const sortedIds = (ids: string[]) => [...ids].sort().join(',');
  const skillsChanged = sortedIds(effectiveSkillIds) !== sortedIds(agent.config.skill_ids);
  const configDirty =
    goal !== agent.config.goal ||
    autonomy !== agent.config.autonomy ||
    checkpoints.some((c, i) => c.enabled !== agent.config.checkpoints[i]?.enabled) ||
    toolsChanged ||
    skillsChanged;
  const nextVersion = agent.config.version + 1;

  // Leaving "Cấu hình" with unsaved edits asks first ("Xác nhận · cancelEdit" 2094:8561);
  // confirming drops the edits so coming back shows the saved version.
  const [leavingTo, setLeavingTo] = useState<Tab | null>(null);
  const changeTab = (next: Tab) => {
    if (tab === 'config' && next !== 'config' && (configDirty || triggersDirty)) setLeavingTo(next);
    else setTab(next);
  };
  const discard = () => {
    setGoal(agent.config.goal);
    setAutonomy(agent.config.autonomy);
    setCheckpoints(agent.config.checkpoints);
    setTools(agent.config.tools);
    setSkillMode(agent.config.skill_ids.length ? 'selected' : 'off');
    setSkillIds(agent.config.skill_ids);
    setTriggers(savedTriggers);
    if (leavingTo) setTab(leavingTo);
    setLeavingTo(null);
  };
  const status =
    agent.status === 'draft' ? { label: 'Nháp', tone: 'idle' as const } : agentStatus(agent);

  const saveEdits = useV1Mutation(
    () => {
      const { denied_actions, limits, data_scope } = agent.config;
      return saveConfig(agent.id, {
        goal,
        autonomy,
        checkpoints,
        denied_actions,
        tools,
        skill_ids: effectiveSkillIds,
        limits,
        data_scope,
      });
    },
    {
      invalidates: [['getAgent']],
      onSuccess: () => toast({ tone: 'success', message: `Đã lưu phiên bản v${nextVersion}` }),
    },
  );
  const activation = useV1Mutation(
    (configVersion: number) => activateAgent(agent.id, configVersion),
    {
      onSuccess: () => {
        toast({ tone: 'success', message: 'Đã gửi yêu cầu kích hoạt cho chủ sở hữu dữ liệu' });
        test.close();
      },
      onError: () => test.close(),
    },
  );
  const error =
    activation.error?.message ??
    saveEdits.error?.message ??
    saveTriggerEdits.error?.message ??
    saveInfo.error?.message ??
    evaluate.error?.message;
  const save = () => {
    // Saving starts over: an earlier activation failure is not this save's.
    activation.reset();
    saveEdits.run();
  };
  const activate = () => {
    if (test.run) activation.run(test.run.config_version);
  };

  const tabLabel = TABS.find((t) => t.value === tab)!.label;
  const evaluateButton = canManage && (
    <Button loading={evaluate.pending} onClick={() => evaluate.run()}>
      Đánh giá
    </Button>
  );
  const actions =
    tab === 'config' ? (
      <>
        {evaluateButton}
        <Button
          loading={test.starting}
          onClick={() => test.start(agent.id, agent.config.version, agent.name)}
        >
          Chạy thử
        </Button>
        <Tooltip
          content={
            configDirty
              ? 'Phiên bản mới phải qua bộ đánh giá trước khi chạy thật.'
              : 'Chưa có thay đổi.'
          }
        >
          <Button
            kind="primary"
            disabled={!configDirty || !canManage}
            loading={saveEdits.pending}
            onClick={save}
          >
            {`Lưu thành phiên bản v${nextVersion}`}
          </Button>
        </Tooltip>
      </>
    ) : tab === 'versions' ? (
      evaluateButton
    ) : tab === 'memory' ? (
      <Button onClick={() => setAddingMemory(true)}>Thêm ghi nhớ</Button>
    ) : undefined;

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Agents', agent.name, tabLabel]}
        title={
          <span className="flex items-center gap-[10px]">
            {agent.name}
            <StatusChip tone={status.tone}>{status.label}</StatusChip>
          </span>
        }
        actions={
          <>
            <Button kind="ghost" onClick={() => navigate('agents', 'STUDIO', agent.id)}>
              Thử mục tiêu
            </Button>
            {isAskable(agent) && (
              <Button
                kind="ghost"
                onClick={() =>
                  navigate('analyst', 'ASK', undefined, { query: { agent: agent.id } })
                }
              >
                Hỏi agent này
              </Button>
            )}
            {canManage && (
              <Button kind="ghost" onClick={() => setDialog('copy')}>
                Sao chép
              </Button>
            )}
            {canManage && agent.can_manage && (
              <Button kind="ghost" onClick={() => setDialog('template')}>
                Lưu thành mẫu
              </Button>
            )}
            {actions}
          </>
        }
      />
      <Tabs<Tab>
        label="Phần của agent"
        items={TABS}
        value={tab}
        onChange={changeTab}
        className="pl-da-2xl"
      />
      {(error ?? test.error) && !test.run && (
        <div className="px-da-3xl pt-da-lg">
          <Notice tone="error">Không thực hiện được: {error ?? test.error}</Notice>
        </div>
      )}

      {tab === 'config' && (
        <div className="flex min-h-0 flex-1 max-[1023px]:flex-col">
          <div className="flex min-w-0 flex-1 flex-col pl-da-3xl pr-da-2xl">
            <Section title="Thông tin">
              <div className="grid w-full max-w-[560px] grid-cols-2 gap-da-lg max-[639px]:grid-cols-1">
                <Field label="Tên agent">
                  <Input
                    value={name}
                    disabled={!canManage}
                    onChange={(e) => setName(e.target.value)}
                  />
                </Field>
                <Field label="Ngân sách tháng (đ)" hint="Để trống nếu không giới hạn.">
                  <Input
                    inputMode="numeric"
                    value={budget}
                    disabled={!canManage}
                    onChange={(e) => setBudget(e.target.value)}
                  />
                </Field>
              </div>
              {canManage && (
                <Button
                  disabled={!infoDirty || !budgetValid || name.trim() === ''}
                  loading={saveInfo.pending}
                  onClick={() => saveInfo.run()}
                >
                  Lưu thông tin
                </Button>
              )}
            </Section>
            <Section title="Câu hỏi gợi ý">
              <SuggestedQuestions
                agentId={agent.id}
                saved={agent.suggested_questions ?? []}
                editable={canManage && agent.can_manage}
              />
            </Section>
            <Section title="Mục tiêu">
              <Textarea
                className="w-full"
                aria-label="Mục tiêu"
                disabled={!canManage}
                rows={3}
                value={goal}
                onChange={(e) => setGoal(e.target.value)}
              />
              <p className="text-muted-foreground da-caption">
                Sửa mục tiêu tạo phiên bản cấu hình mới, không sửa tại chỗ.
              </p>
            </Section>
            <Section title="Khi nào chạy">
              {triggers.length > 0 ? (
                <>
                  <TriggerTable triggers={triggers} onChange={setTriggers} />
                  <div className="flex items-center gap-da-md pt-da-md">
                    <Button
                      disabled={!triggersDirty}
                      loading={saveTriggerEdits.pending}
                      onClick={() => {
                        activation.reset();
                        saveTriggerEdits.run();
                      }}
                    >
                      Lưu trigger
                    </Button>
                    <p className="text-muted-foreground da-caption">{TRIGGERS_APPLY}</p>
                  </div>
                </>
              ) : (
                <p className="text-foreground da-body-small">
                  {agent.trigger_text ??
                    'Agent chưa có trigger nào; agent chỉ chạy khi được giao việc.'}
                </p>
              )}
            </Section>
            <Section title="Mức tự chủ">
              <Segmented<Autonomy>
                variant="outline"
                label="Mức tự chủ"
                items={AUTONOMY}
                value={autonomy}
                onChange={setAutonomy}
              />
              <p className="text-muted-foreground da-caption">
                Lên “Tự làm, báo sau” cần bộ đánh giá đạt từ 95% và chủ sở hữu Data Space duyệt.
              </p>
            </Section>
            <Section title="Agent phải dừng và hỏi khi">
              {checkpoints.map((checkpoint) => (
                <Checkbox
                  key={checkpoint.id}
                  checked={checkpoint.enabled}
                  onChange={(enabled) =>
                    setCheckpoints((list) =>
                      list.map((c) => (c.id === checkpoint.id ? { ...c, enabled } : c)),
                    )
                  }
                >
                  {checkpoint.text}
                </Checkbox>
              ))}
            </Section>
          </div>
          <aside className="flex w-[340px] shrink-0 flex-col gap-[10px] border-l border-border bg-background px-da-2xl pb-da-2xl pt-[20px] max-[1023px]:w-full max-[1023px]:border-l-0">
            <h2 className="text-foreground da-heading-3">Quyền và công cụ</h2>
            <Fact
              label="Chạy theo quyền của"
              value={agent.owner.name ? `${agent.owner.name} (chủ sở hữu)` : 'Chủ sở hữu agent'}
            />
            <Fact label="Dữ liệu" value={agent.config.data_scope_text} />
            {canManage ? (
              <ToolsField
                tools={tools}
                onAdd={() => setPicker('tools')}
                onRemove={(name) => setTools((list) => list.filter((t) => t.tool !== name))}
              />
            ) : (
              <Fact
                label="Công cụ"
                value={agent.config.tools.map((t) => t.tool).join(', ') || 'Chưa gắn công cụ'}
              />
            )}
            {canManage ? (
              <SkillsField
                mode={skillMode}
                selectedCount={skillIds.length}
                allCount={allSkillIds.length}
                onMode={(m) => {
                  setSkillMode(m);
                  if (m === 'off') setSkillIds([]);
                  if (m === 'selected') setPicker('skills');
                }}
                onPick={() => setPicker('skills')}
              />
            ) : (
              agent.config.skill_ids.length > 0 && (
                <Fact label="Kỹ năng" value={`${agent.config.skill_ids.length} kỹ năng`} />
              )
            )}
            {Object.entries(agent.config.limits).map(([key, value]) => (
              <Fact key={key} label={`Giới hạn ${key}`} value={String(value)} />
            ))}
            <Fact
              label="Ngân sách tháng"
              value={
                agent.monthly_budget === null
                  ? 'Không giới hạn'
                  : formatMoneyShort(agent.monthly_budget)
              }
            />
            {agent.config.denied_actions.length > 0 && (
              <Fact label="Không được" value={agent.config.denied_actions.join(', ')} />
            )}
            <p className="text-foreground da-body-small">
              Lưu thay đổi tạo phiên bản mới; phiên bản mới phải qua bộ đánh giá trước khi chạy
              thật.
            </p>
          </aside>
        </div>
      )}

      {tab === 'memory' && (
        <MemoryTab
          agentId={agent.id}
          adding={addingMemory}
          onAddingDone={() => setAddingMemory(false)}
        />
      )}

      {tab === 'versions' && <VersionsTab agentId={agent.id} canManage={canManage} />}

      {tab === 'runs' && (
        <AgentRuns agentId={agent.id} onOpen={(id) => navigate('agents', 'RUN', id)} />
      )}

      {test.run && (
        <TestRunDrawer
          run={test.run}
          error={error ?? test.error}
          activating={activation.pending}
          onActivate={activate}
          onEdit={() => {
            test.close();
            setTab('config');
          }}
          onClose={test.close}
        />
      )}
      <ConfirmDialog
        open={leavingTo !== null}
        title="Bỏ thay đổi chưa lưu?"
        confirmLabel="Bỏ thay đổi"
        onConfirm={discard}
        onCancel={() => setLeavingTo(null)}
      >
        Các thay đổi trong bản nháp sẽ mất.
      </ConfirmDialog>
      <CopyAgentDialog agent={dialog === 'copy' ? agent : null} onClose={() => setDialog(null)} />
      <SaveTemplateDialog
        agent={dialog === 'template' ? agent : null}
        onClose={() => setDialog(null)}
      />
      <Dialog
        open={picker === 'tools'}
        size="lg"
        title="Thêm công cụ"
        description="Công cụ gửi ra ngoài luôn cần duyệt; lưu tạo phiên bản mới phải qua bộ đánh giá."
        onClose={() => setPicker(null)}
        footer={
          <Button kind="primary" onClick={() => setPicker(null)}>
            Xong
          </Button>
        }
      >
        <div className="flex min-h-[360px] flex-col">
          <ToolLibrary
            mode="pick"
            tools={toolsCatalog.data?.items ?? []}
            value={tools}
            onChange={setTools}
            agentKind={agent.kind}
            autonomy={autonomy}
          />
        </div>
      </Dialog>
      <SkillPickerDialog
        open={picker === 'skills'}
        value={skillIds}
        skills={skills.data?.items ?? []}
        onClose={() => setPicker(null)}
        onSave={(ids) => {
          setSkillIds(ids);
          setSkillMode(ids.length ? 'selected' : 'off');
          setPicker(null);
        }}
      />
    </div>
  );
}

function ToolsField({
  tools,
  onAdd,
  onRemove,
}: {
  tools: AgentTool[];
  onAdd: () => void;
  onRemove: (tool: string) => void;
}) {
  return (
    <div className="flex flex-col gap-da-xs">
      <div className="flex items-center gap-da-sm">
        <span className="min-w-0 flex-1 text-muted-foreground da-caption">Công cụ</span>
        <Button size="sm" kind="ghost" onClick={onAdd}>
          Thêm công cụ
        </Button>
      </div>
      {tools.length === 0 ? (
        <span className="text-muted-foreground da-body-small">Chưa gắn công cụ.</span>
      ) : (
        <ul className="flex flex-col gap-da-xs">
          {tools.map((t) => (
            <li key={t.tool} className="flex items-center gap-da-sm">
              <span className="min-w-0 flex-1 truncate da-mono">{t.tool}</span>
              {t.requires_checkpoint && <StatusChip tone="warning">cần duyệt</StatusChip>}
              <Button
                size="sm"
                kind="ghost"
                aria-label={`Bỏ ${t.tool}`}
                onClick={() => onRemove(t.tool)}
              >
                Bỏ
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function SkillsField({
  mode,
  selectedCount,
  allCount,
  onMode,
  onPick,
}: {
  mode: SkillMode;
  selectedCount: number;
  allCount: number;
  onMode: (mode: SkillMode) => void;
  onPick: () => void;
}) {
  return (
    <div className="flex flex-col gap-da-xs">
      <span className="text-muted-foreground da-caption">Kỹ năng</span>
      <Segmented<SkillMode>
        variant="outline"
        label="Chế độ kỹ năng"
        items={SKILL_MODE}
        value={mode}
        onChange={onMode}
      />
      {mode === 'all' && (
        <span className="text-muted-foreground da-caption">
          Chụp tất cả {allCount} kỹ năng trong phạm vi khi lưu.
        </span>
      )}
      {mode === 'selected' && (
        <div className="flex items-center gap-da-sm">
          <span className="min-w-0 flex-1 text-foreground da-body-small">
            {selectedCount} kỹ năng đã chọn
          </span>
          <Button size="sm" kind="ghost" onClick={onPick}>
            Chọn kỹ năng
          </Button>
        </div>
      )}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col items-start gap-[10px] border-b border-border py-[14px]">
      <h2 className="text-foreground da-heading-3">{title}</h2>
      {children}
    </section>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col gap-[2px] pb-da-sm">
      <span className="text-muted-foreground da-caption">{label}</span>
      <span className="text-foreground da-body-small">{value}</span>
    </div>
  );
}

function RunsTable({ runs, onOpen }: { runs: AgentRun[]; onOpen: (id: string) => void }) {
  const view = useTableView(runs, {
    search: (run) => `${run.code} ${run.title} ${runStatus(run).label}`,
    filters: [{ id: 'status', label: 'Trạng thái', value: (run) => runStatus(run).label }],
    sorts: [
      { id: 'code', value: (run) => run.code },
      { id: 'title', value: (run) => run.title },
      { id: 'status', value: (run) => runStatus(run).label },
    ],
    pageSize: 50,
  });
  return (
    <>
      <TableToolbar view={view} placeholder="Tìm lượt chạy…" searchLabel="Tìm lượt chạy" />
      <Table className="w-full border-collapse">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground da-caption">
            <SortableTh
              view={view}
              column="code"
              className="w-[80px] px-da-lg py-da-md font-normal"
            >
              Lượt
            </SortableTh>
            <SortableTh view={view} column="title" className="px-da-lg py-da-md font-normal">
              Việc
            </SortableTh>
            <SortableTh
              view={view}
              column="status"
              className="w-[160px] px-da-lg py-da-md font-normal"
            >
              Trạng thái
            </SortableTh>
          </tr>
        </thead>
        <tbody>
          {view.rows.map((run) => {
            const s = runStatus(run);
            return (
              <tr key={run.id} className="border-b border-border align-middle da-body-small">
                <td className="px-da-lg py-[9px] text-muted-foreground da-mono">{run.code}</td>
                <td className="px-da-lg py-[9px]">
                  <Button
                    wrap
                    kind="ghost"
                    size="sm"
                    type="button"
                    onClick={() => onOpen(run.id)}
                    className="text-left text-foreground hover:underline"
                  >
                    {run.title}
                  </Button>
                </td>
                <td className="px-da-lg py-[9px]">
                  <StatusChip tone={s.tone}>{s.label}</StatusChip>
                </td>
              </tr>
            );
          })}
        </tbody>
      </Table>
      <TablePager view={view} />
    </>
  );
}

function TriggerTable({
  triggers,
  onChange,
}: {
  triggers: AgentTrigger[];
  onChange: (next: AgentTrigger[]) => void;
}) {
  const edit = (id: string, change: Partial<Pick<AgentTrigger, 'cron' | 'enabled'>>) =>
    onChange(triggers.map((t) => (t.id === id ? { ...t, ...change } : t)));
  const view = useTableView(triggers, {
    search: (trigger) => `${TRIGGER_KIND[trigger.kind]} ${trigger.description}`,
    filters: [{ id: 'kind', label: 'Loại', value: (trigger) => TRIGGER_KIND[trigger.kind] }],
    sorts: [
      { id: 'kind', value: (trigger) => TRIGGER_KIND[trigger.kind] },
      { id: 'condition', value: (trigger) => trigger.description },
    ],
    pageSize: 50,
  });

  return (
    <>
      <TableToolbar view={view} placeholder="Tìm trigger…" searchLabel="Tìm trigger" />
      <Table className="w-full border-collapse">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground da-caption">
            <SortableTh view={view} column="kind" className="px-da-lg py-da-md font-normal">
              Trigger
            </SortableTh>
            <SortableTh
              view={view}
              column="condition"
              className="w-[300px] px-da-lg py-da-md font-normal"
            >
              Điều kiện
            </SortableTh>
            <th className="w-[80px] px-da-lg py-da-md font-normal">Bật</th>
          </tr>
        </thead>
        <tbody>
          {view.rows.map((trigger) => (
            <tr key={trigger.id} className="border-b border-border align-middle da-body-small">
              <td className="px-da-lg py-[9px] text-foreground da-body-strong">
                {TRIGGER_KIND[trigger.kind]}
              </td>
              <td className="px-da-lg py-[9px] text-foreground">
                {trigger.kind === 'schedule' ? (
                  // A five-field cron; the api checks it and names the trigger it refuses.
                  <Input
                    mono
                    aria-label={`Lịch của trigger ${TRIGGER_KIND[trigger.kind]}`}
                    value={trigger.cron ?? ''}
                    onChange={(e) => edit(trigger.id, { cron: e.target.value.trim() || null })}
                  />
                ) : (
                  trigger.description
                )}
              </td>
              <td className="px-da-lg py-[9px]">
                <Checkbox
                  checked={trigger.enabled}
                  onChange={(enabled) => edit(trigger.id, { enabled })}
                >
                  <span className="sr-only">{`Bật trigger ${trigger.description}`}</span>
                </Checkbox>
              </td>
            </tr>
          ))}
        </tbody>
      </Table>
      <TablePager view={view} />
    </>
  );
}

function AgentRuns({ agentId, onOpen }: { agentId: string; onOpen: (id: string) => void }) {
  const runs = useV1(['listRuns', { agent_id: agentId }, agentId], () =>
    listRuns({ agent_id: agentId }),
  );
  return (
    <div className="px-da-3xl pt-da-xl">
      <AsyncRegion
        state={runs}
        what="lượt chạy"
        skeletonRows={4}
        isEmpty={(page) => !page.items.some((r) => r.agent_id === agentId)}
        empty={
          <EmptyState
            icon="play"
            title="Agent chưa chạy lượt nào"
            description="Lượt chạy hiện ở đây khi trigger khớp hoặc khi bạn giao việc."
          />
        }
      >
        {(page) => (
          <RunsTable runs={page.items.filter((r) => r.agent_id === agentId)} onOpen={onOpen} />
        )}
      </AsyncRegion>
    </div>
  );
}
