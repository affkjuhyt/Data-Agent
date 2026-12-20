import { useEffect, useState } from 'react';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Dialog } from '../../design-system/Dialog';
import { EmptyState } from '../../design-system/EmptyState';
import { Field } from '../../design-system/Field';
import { Input } from '../../design-system/Input';
import { Select } from '../../design-system/Select';
import { useToast } from '../../design-system/Toast';
import { editEvalCase, getEvalSet, listAgentEvalSets, runEvalSet } from '../../lib/v1/agentOps';
import type { components } from '../../lib/v1/schema';
import { readContextEval, textFrom } from '../../lib/v1/semanticLayer';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { EvalReport } from '../semantics/EvalReport';

type Item = components['schemas']['EvalItemView'];

/*
 * "Dòng thời gian": the runs of an agent's eval set and the cases its latest run missed (the
 * report the context layer's evaluation shares), "Chạy lại" for the set and a case's text edited
 * in place. Several agents (the list view) are picked from a select. Running and editing need
 * `steward`, as the routes do; without it the page only reads.
 */
export function EvalTimeline({
  agents,
  canEdit,
}: {
  agents: [id: string, name: string][];
  canEdit: boolean;
}) {
  const [chosenAgent, setChosenAgent] = useState<string>();
  const agentId = chosenAgent ?? agents[0]?.[0];
  const sets = useV1(
    ['listEvalSets', 'agent', agentId],
    agentId ? () => listAgentEvalSets(agentId) : null,
  );
  const [chosen, setChosen] = useState<string>();
  const setId = chosen ?? sets.data?.items[0]?.id;
  if (!agentId)
    return (
      <div className="px-da-3xl pt-da-xl">
        <EmptyState
          icon="layers"
          title="Chưa có agent nào để xem"
          description="Các lượt đánh giá hiện ở đây khi có agent đang được thử hoặc chờ duyệt."
        />
      </div>
    );
  return (
    <div className="flex flex-col gap-da-lg px-da-3xl py-da-xl">
      {agents.length > 1 && (
        <Select<string>
          label="Agent"
          options={agents.map(([value, label]) => ({ value, label }))}
          value={agentId}
          onChange={(next) => {
            setChosenAgent(next);
            setChosen(undefined);
          }}
        />
      )}
      <AsyncRegion
        state={sets}
        what="bộ đánh giá của agent"
        isEmpty={(page) => page.items.length === 0}
        empty={
          <EmptyState
            icon="layers"
            title="Agent này chưa có bộ đánh giá"
            description="Bộ đánh giá được tạo cùng phiên bản đầu tiên của agent."
          />
        }
      >
        {(page) => (
          <>
            {page.items.length > 1 && (
              <Select<string>
                label="Bộ đánh giá"
                options={page.items.map((s) => ({ value: s.id, label: s.name }))}
                value={setId ?? ''}
                onChange={setChosen}
              />
            )}
            {setId && <SetTimeline key={setId} setId={setId} canEdit={canEdit} />}
          </>
        )}
      </AsyncRegion>
    </div>
  );
}

function SetTimeline({ setId, canEdit }: { setId: string; canEdit: boolean }) {
  const toast = useToast();
  const detail = useV1(['getEvalSet', setId], async () => {
    const set = await getEvalSet(setId);
    return { set, evaluation: readContextEval(set) };
  });
  const [editing, setEditing] = useState<Item | null>(null);
  const rerun = useV1Mutation(() => runEvalSet(setId), {
    invalidates: [['getEvalSet']],
    onSuccess: () => toast({ tone: 'success', message: 'Đã bắt đầu một lượt đánh giá mới' }),
  });
  return (
    <AsyncRegion state={detail} what="lượt đánh giá" skeletonRows={4}>
      {({ set, evaluation }) => (
        <>
          <div className="flex items-center gap-da-md">
            <h2 className="flex-1 text-foreground da-heading-3">
              {set.name} · {set.item_count} tình huống
            </h2>
            {canEdit && (
              <Button size="sm" loading={rerun.pending} onClick={() => rerun.run()}>
                Chạy lại
              </Button>
            )}
          </div>
          {rerun.error && (
            <p role="alert" className="text-error da-caption">
              {rerun.error.message}
            </p>
          )}
          <EvalReport
            evaluation={evaluation}
            versioned
            onEdit={
              canEdit
                ? (itemId) =>
                    setEditing(set.failures?.find((f) => f.item.id === itemId)?.item ?? null)
                : undefined
            }
          />
          <EditCaseDialog item={editing} onClose={() => setEditing(null)} />
        </>
      )}
    </AsyncRegion>
  );
}

function EditCaseDialog({ item, onClose }: { item: Item | null; onClose: () => void }) {
  const toast = useToast();
  const [input, setInput] = useState('');
  const [expected, setExpected] = useState('');
  const [reason, setReason] = useState('');
  useEffect(() => {
    setInput(item ? textFrom(item.input) : '');
    setExpected(item ? textFrom(item.expected) : '');
    setReason('');
  }, [item]);
  const save = useV1Mutation(
    (target: Item) =>
      editEvalCase(target, {
        input: input.trim() === textFrom(target.input) ? undefined : input.trim(),
        expected: expected.trim() === textFrom(target.expected) ? undefined : expected.trim(),
        reason: reason.trim(),
      }),
    {
      invalidates: [['getEvalSet']],
      onSuccess: () => {
        toast({ tone: 'success', message: 'Đã sửa tình huống' });
        onClose();
      },
    },
  );
  if (!item) return null;
  const changed =
    input.trim() !== textFrom(item.input) || expected.trim() !== textFrom(item.expected);
  return (
    <Dialog
      open
      title="Sửa tình huống"
      description="Đổi đầu vào hoặc kỳ vọng thì phải ghi lý do; lượt đánh giá sau chấm theo nội dung mới."
      onClose={onClose}
      onSubmit={() => save.run(item)}
      submitLabel="Lưu"
      submitting={save.pending}
      canSubmit={Boolean(input.trim() && expected.trim() && reason.trim() && changed)}
      error={save.error?.message}
    >
      <Field label="Đầu vào">
        <Input value={input} onChange={(e) => setInput(e.target.value)} className="w-full" />
      </Field>
      <Field label="Kỳ vọng">
        <Input value={expected} onChange={(e) => setExpected(e.target.value)} className="w-full" />
      </Field>
      <Field label="Lý do">
        <Input value={reason} onChange={(e) => setReason(e.target.value)} className="w-full" />
      </Field>
    </Dialog>
  );
}
