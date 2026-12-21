import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { useCapabilities } from '../../components/shell/useCapabilities';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Dialog } from '../../design-system/Dialog';
import { EmptyState } from '../../design-system/EmptyState';
import { Field } from '../../design-system/Field';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { StatusChip } from '../../design-system/StatusChip';
import { Tabs } from '../../design-system/Tabs';
import { Textarea } from '../../design-system/Textarea';
import { useToast } from '../../design-system/Toast';
import { cn } from '../../lib/utils';
import { V1Error } from '../../lib/v1/client';
import {
  getAgent,
  listConfigs,
  saveConfig,
  startTrial,
  type AgentConfig,
  type AgentDetail,
} from '../../lib/v1/agentBuilder';
import { getRun, listRuns } from '../../lib/v1/api';
import { getAnswer } from '../../lib/v1/questions';
import type { AgentRun } from '../../lib/v1/types';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { AccessDenied, forbiddenOf } from '../access/AccessDenied';
import { trustOfCode } from '../ask/trust';
import { SpanDetail, TraceWaterfall, useSpanPick } from './RunTrace';
import { resultParts } from './runResults';
import { LIVE_RUN, runDuration, runStatus, shortCost } from './runStatus';

/*
 * Prompt Studio (docs/design/ui.md §4.5, pattern B): the test runs of one agent on the left, the
 * goal box and the comparison of two runs on the right. A trial is a test run of an unsaved
 * goal; nothing becomes a config version until "Lưu thành phiên bản".
 */
const TRIAL_BLOCKING: ReadonlySet<string> = new Set(['queued', 'planning', 'running']);
const POLL_MS = 3000;
const UNSAVED = 'bản đang sửa';

type Tab = 'result' | 'trace';
const TABS: { value: Tab; label: string }[] = [
  { value: 'result', label: 'Kết quả' },
  { value: 'trace', label: 'Vết' },
];

const clock = (iso: string | null) =>
  iso ? new Date(iso).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' }) : '—';
const goalOf = (run: AgentRun) => run.goal ?? run.title;
/** 409 with errors[0].field "run_id": another test run of the agent is open. */
const isOpenTrial = (error: unknown) =>
  error instanceof V1Error && error.status === 409 && error.field === 'run_id';

export default function PromptStudioPage() {
  const { routeId } = useAppState();
  const agent = useV1(['getAgent', routeId], routeId ? () => getAgent(routeId) : null);
  const forbidden = forbiddenOf(agent.error);
  if (forbidden) return <AccessDenied access={forbidden} />;
  return (
    <AsyncRegion state={agent} what="agent">
      {(detail) =>
        detail.config ? (
          <StudioBody agent={{ ...detail, config: detail.config }} />
        ) : (
          <EmptyState
            title={`${detail.name} chưa có cấu hình`}
            description="Agent chưa có phiên bản cấu hình nào để thử mục tiêu."
          />
        )
      }
    </AsyncRegion>
  );
}

type StudioAgent = AgentDetail & { config: AgentConfig };

function StudioBody({ agent }: { agent: StudioAgent }) {
  const { navigate } = useAppState();
  const toast = useToast();
  const canManage = useCapabilities().has('create_agent') && agent.can_manage;
  const serving = agent.config;
  const [goal, setGoal] = useState(serving.goal);
  const [pickedId, setPickedId] = useState<string>();
  const [againstId, setAgainstId] = useState<string>();
  const [tab, setTab] = useState<Tab>('result');
  const [saving, setSaving] = useState(false);

  const runs = useV1(
    ['listRuns', 'studio', agent.id],
    () => listRuns({ agent_id: agent.id, is_test: true }),
    {
      refetchInterval: (page) =>
        page?.items.some((r) => TRIAL_BLOCKING.has(r.status)) ? POLL_MS : false,
    },
  );
  const configs = useV1(['listConfigs', agent.id], () => listConfigs(agent.id));
  // The api lists the newest first; a queued run has no started_at yet.
  const items = runs.data?.items ?? [];
  const labelOf = (run: AgentRun) => {
    const matching = (configs.data?.items ?? []).filter((c) => c.goal === goalOf(run));
    const newest = matching.reduce<number | null>(
      (best, c) => (best === null || c.version > best ? c.version : best),
      null,
    );
    return newest === null ? UNSAVED : `v${newest}`;
  };

  const open = items.find((r) => TRIAL_BLOCKING.has(r.status));
  const primary = items.find((r) => r.id === pickedId) ?? items[0];
  const servingRun = items.find((r) => goalOf(r) === serving.goal);
  const against = items.find((r) => r.id === againstId) ?? servingRun;

  const trial = useV1Mutation((text: string) => startTrial(agent.id, { goal: text }), {
    invalidates: [['listRuns']],
    onSuccess: (accepted) => {
      setPickedId(accepted.id);
      setAgainstId(undefined);
    },
    onError: (e) => {
      if (isOpenTrial(e)) runs.reload();
    },
  });
  const blocked = Boolean(open) || trial.pending;
  const conflict = isOpenTrial(trial.error);

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Agents', agent.name, 'Prompt Studio']}
        title={`Prompt Studio · ${agent.name}`}
        actions={
          canManage && (
            <Button
              kind="primary"
              disabled={goal.trim() === '' || goal === serving.goal}
              onClick={() => setSaving(true)}
            >
              Lưu thành phiên bản
            </Button>
          )
        }
      />
      <div className="flex min-h-0 flex-1">
        <nav
          aria-label="Lượt thử"
          className="flex w-[280px] shrink-0 flex-col border-r border-border px-da-lg pt-da-lg"
        >
          <h2 className="pb-da-sm text-foreground da-heading-3">Lượt thử</h2>
          {runs.data && items.length === 0 && (
            <p className="text-muted-foreground da-body-small">Chưa có lượt thử nào.</p>
          )}
          <ul className="flex flex-col">
            {items.map((run) => {
              const status = runStatus(run);
              return (
                <li key={run.id}>
                  <button
                    type="button"
                    aria-pressed={run.id === primary?.id}
                    onClick={() => {
                      setPickedId(run.id);
                      setAgainstId(undefined);
                    }}
                    className={cn(
                      'flex w-full flex-col gap-da-xs border-b border-border px-da-sm py-da-md text-left',
                      run.id === primary?.id && 'bg-subtle',
                    )}
                  >
                    <span className="flex items-center gap-da-sm text-foreground da-body-small">
                      <span className="da-mono">{clock(run.started_at)}</span>
                      <span className="min-w-0 flex-1 truncate">{labelOf(run)}</span>
                    </span>
                    <span className="flex items-center gap-da-sm">
                      <StatusChip tone={status.tone}>{status.label}</StatusChip>
                      <span className="text-muted-foreground da-body-small">
                        {shortCost(run.cost)}
                      </span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>
        <div className="flex min-w-0 flex-1 flex-col gap-da-xl px-da-3xl py-da-lg">
          <section className="flex flex-col gap-da-sm">
            <Field label="Mục tiêu">
              <Textarea
                rows={4}
                value={goal}
                maxLength={4000}
                disabled={!canManage}
                onChange={(e) => setGoal(e.target.value)}
              />
            </Field>
            {(open || conflict) && (
              <Notice
                tone="info"
                action={
                  open && (
                    <Button
                      size="sm"
                      onClick={() => {
                        setPickedId(open.id);
                        setAgainstId(undefined);
                      }}
                    >
                      Xem lượt này
                    </Button>
                  )
                }
              >
                Agent đang có một lượt thử; đợi lượt đó xong rồi thử tiếp.
              </Notice>
            )}
            {trial.error && !conflict && (
              <Notice tone="error">Không thử được: {trial.error.message}</Notice>
            )}
            {canManage && (
              <div className="flex justify-end">
                <Button
                  kind="primary"
                  loading={trial.pending}
                  disabled={blocked || goal.trim() === ''}
                  onClick={() => trial.run(goal.trim())}
                >
                  Thử
                </Button>
              </div>
            )}
          </section>
          {primary && (
            <section aria-label="So sánh" className="flex flex-col gap-da-md">
              <div className="flex flex-wrap items-center gap-da-lg">
                <h2 className="text-foreground da-heading-3">
                  So sánh: {clock(primary.started_at)} ({labelOf(primary)})
                  {against && against.id !== primary.id
                    ? ` ↔ ${clock(against.started_at)} (${labelOf(against)})`
                    : ''}
                </h2>
                {items.length > 1 && (
                  <Select
                    label="So với"
                    size="sm"
                    value={against?.id ?? null}
                    placeholder="So với"
                    onChange={setAgainstId}
                    options={items
                      .filter((r) => r.id !== primary.id)
                      .map((r) => ({
                        value: r.id,
                        label: `${clock(r.started_at)} · ${labelOf(r)}`,
                      }))}
                  />
                )}
              </div>
              {!servingRun && canManage && (
                <Notice
                  tone="info"
                  action={
                    <Button size="sm" disabled={blocked} onClick={() => trial.run(serving.goal)}>
                      {`Chạy mục tiêu của v${serving.version}`}
                    </Button>
                  }
                >
                  Chưa có lượt thử nào của mục tiêu đang chạy (v{serving.version}) để so sánh.
                </Notice>
              )}
              <Tabs<Tab> label="Phần của lượt thử" items={TABS} value={tab} onChange={setTab} />
              <div
                className={cn(
                  'grid gap-da-2xl',
                  against && against.id !== primary.id ? 'grid-cols-2' : 'grid-cols-1',
                )}
              >
                <Side runId={primary.id} label={labelOf(primary)} tab={tab} />
                {against && against.id !== primary.id && (
                  <Side runId={against.id} label={labelOf(against)} tab={tab} />
                )}
              </div>
            </section>
          )}
        </div>
      </div>
      <SaveVersionDialog
        open={saving}
        onClose={() => setSaving(false)}
        goal={goal.trim()}
        agent={agent}
        onSaved={(version) => {
          setSaving(false);
          toast({ tone: 'success', message: `Đã lưu phiên bản v${version}` });
          navigate('agents', 'AGENT', agent.id, { query: { tab: 'versions' } });
        }}
      />
    </div>
  );
}

function Side({ runId, label, tab }: { runId: string; label: string; tab: Tab }) {
  const run = useV1(['getRun', 'technical', runId], () => getRun(runId, 'technical'), {
    refetchInterval: (data) => (data && LIVE_RUN.has(data.status) ? POLL_MS : false),
  });
  return (
    <AsyncRegion state={run} what="lượt thử">
      {(r) => <SideBody run={r} label={label} tab={tab} />}
    </AsyncRegion>
  );
}

function SideBody({ run, label, tab }: { run: AgentRun; label: string; tab: Tab }) {
  const steps = run.steps ?? [];
  const { seq, step, pick } = useSpanPick(steps);
  const parts = resultParts(steps);
  const answerIdOf = (key: string) => {
    const output = steps.find((s) => String(s.seq) === key)?.output;
    const id = (output as { answer_id?: unknown } | undefined)?.answer_id;
    return typeof id === 'string' ? id : null;
  };
  return (
    <article
      aria-label={`Lượt ${clock(run.started_at)} ${label}`}
      className="flex flex-col gap-da-md"
    >
      <p className="text-muted-foreground da-body-small">
        {label} · {steps.length} bước · {runDuration(run)} · {shortCost(run.cost)}
      </p>
      {tab === 'trace' ? (
        <>
          <TraceWaterfall run={run} steps={steps} selected={seq} onSelect={pick} />
          {step && <SpanDetail step={step} />}
        </>
      ) : parts.length === 0 ? (
        <p className="text-muted-foreground da-body-small">
          {LIVE_RUN.has(run.status) ? 'Lượt thử đang chạy.' : 'Lượt thử chưa có kết quả.'}
        </p>
      ) : (
        parts.map((p) => (
          <div key={p.key} className="flex flex-col gap-da-xs">
            {p.question && <h3 className="text-foreground da-body-strong">{p.question}</h3>}
            <p className="text-foreground da-body">{p.summary}</p>
            <AnswerTrustChip answerId={answerIdOf(p.key)} />
          </div>
        ))
      )}
    </article>
  );
}

function AnswerTrustChip({ answerId }: { answerId: string | null }) {
  const answer = useV1(['getAnswer', answerId], answerId ? () => getAnswer(answerId) : null);
  if (!answer.data) return null;
  const trust = trustOfCode(answer.data.trust_code, answer.data.trust);
  return (
    <span>
      <StatusChip tone={trust.tone}>{trust.label}</StatusChip>
    </span>
  );
}

function SaveVersionDialog({
  open,
  onClose,
  goal,
  agent,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  goal: string;
  agent: StudioAgent;
  onSaved: (version: number) => void;
}) {
  const [note, setNote] = useState('');
  const save = useV1Mutation(
    () => saveConfig(agent.id, { ...agent.config, goal, change_note: note.trim() }),
    {
      invalidates: [['getAgent'], ['listConfigs']],
      onSuccess: (config) => onSaved(config.version),
    },
  );
  return (
    <Dialog
      open={open}
      title="Lưu thành phiên bản"
      description="Phiên bản mới giữ cấu hình đang chạy, chỉ đổi mục tiêu. Nó phải qua bộ đánh giá trước khi chạy thật."
      onClose={onClose}
      onSubmit={() => save.run()}
      submitLabel="Lưu"
      submitting={save.pending}
      canSubmit={note.trim() !== ''}
      error={save.error?.message}
    >
      <Field label="Ghi chú thay đổi">
        <Textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
    </Dialog>
  );
}
