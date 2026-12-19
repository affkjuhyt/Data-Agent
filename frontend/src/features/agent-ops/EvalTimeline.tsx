import { useEffect, useState } from 'react';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Dialog } from '../../design-system/Dialog';
import { EmptyState } from '../../design-system/EmptyState';
import { Field } from '../../design-system/Field';
import { Input } from '../../design-system/Input';
import { Select } from '../../design-system/Select';
import { StatusChip } from '../../design-system/StatusChip';
import { useToast } from '../../design-system/Toast';
import { formatDate } from '../../lib/formatVN';
import { editEvalCase, getEvalSet, listAgentEvalSets, runEvalSet } from '../../lib/v1/agentOps';
import type { components } from '../../lib/v1/schema';
import { textFrom } from '../../lib/v1/semanticLayer';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';

type Item = components['schemas']['EvalItemView'];

/*
 * "Dòng thời gian": the runs of an agent's eval set, newest first, the cases the latest run
 * missed, "Chạy lại" for the set and a case's text edited in place. Running and editing need
 * `steward`, as the routes do; without it the page only reads.
 */
export function EvalTimeline({ agentId, canEdit }: { agentId: string; canEdit: boolean }) {
  const sets = useV1(['listEvalSets', 'agent', agentId], () => listAgentEvalSets(agentId));
  const [chosen, setChosen] = useState<string>();
  const setId = chosen ?? sets.data?.items[0]?.id;
  return (
    <div className="flex flex-col gap-da-lg px-da-3xl py-da-xl">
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

const percent = (rate: number | string | null) =>
  rate === null ? '—' : `${(Math.round(Number(rate) * 1000) / 10).toString().replace('.', ',')}%`;

function SetTimeline({ setId, canEdit }: { setId: string; canEdit: boolean }) {
  const toast = useToast();
  const detail = useV1(['getEvalSet', setId], () => getEvalSet(setId));
  const [editing, setEditing] = useState<Item | null>(null);
  const rerun = useV1Mutation(() => runEvalSet(setId), {
    invalidates: [['getEvalSet']],
    onSuccess: () => toast({ tone: 'success', message: 'Đã bắt đầu một lượt đánh giá mới' }),
  });
  return (
    <AsyncRegion state={detail} what="lượt đánh giá" skeletonRows={4}>
      {(set) => (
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
          <table aria-label="Các lượt đánh giá" className="w-full table-fixed border-collapse">
            <thead>
              <tr className="border-b border-border text-left text-muted-foreground da-caption">
                {['Lượt', 'Phiên bản', 'Tỷ lệ đạt', 'Đạt / lỗi', 'Đổi so với bản trước', ''].map(
                  (label) => (
                    <th key={label} className="px-da-lg py-da-md font-normal">
                      {label}
                    </th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>
              {(set.runs ?? []).map((run) => (
                <tr key={run.id} className="border-b border-border text-foreground da-body-small">
                  <td className="px-da-lg py-[9px]">
                    #{run.id.slice(0, 8)} · {formatDate(run.started_at)}
                  </td>
                  <td className="px-da-lg py-[9px] da-mono">v{run.subject_version}</td>
                  <td className="px-da-lg py-[9px] da-mono">{percent(run.pass_rate)}</td>
                  <td className="px-da-lg py-[9px] da-mono">
                    {run.passed} / {run.failed}
                  </td>
                  <td className="px-da-lg py-[9px] da-mono">{run.regressions} câu</td>
                  <td className="px-da-lg py-[9px]">
                    {run.status !== 'completed' && (
                      <StatusChip tone={run.status === 'failed' ? 'error' : 'info'}>
                        {run.status === 'failed' ? 'Lỗi' : 'Đang chấm'}
                      </StatusChip>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!set.runs?.length && (
            <p className="text-muted-foreground da-body-small">Bộ này chưa chạy lần nào.</p>
          )}
          {Boolean(set.failures?.length) && (
            <>
              <h2 className="text-foreground da-heading-3">Câu chưa đạt ở lượt gần nhất</h2>
              <ul aria-label="Câu chưa đạt" className="flex flex-col">
                {set.failures?.map(({ item, result }) => (
                  <li
                    key={item.id}
                    className="flex items-start gap-da-lg border-b border-border py-da-md da-body-small"
                  >
                    <div className="flex min-w-0 flex-1 flex-col gap-da-xs">
                      <span className="text-foreground">{textFrom(item.input)}</span>
                      <span className="text-muted-foreground">
                        Kỳ vọng: {textFrom(item.expected)} · Agent trả lời:{' '}
                        {textFrom(result.actual)}
                        {result.cause && ` · ${result.cause}`}
                      </span>
                    </div>
                    {canEdit && (
                      <Button size="sm" kind="ghost" onClick={() => setEditing(item)}>
                        Sửa
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}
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
  useEffect(() => {
    setInput(item ? textFrom(item.input) : '');
    setExpected(item ? textFrom(item.expected) : '');
  }, [item]);
  const save = useV1Mutation(
    (target: Item) => editEvalCase(target, { input: input.trim(), expected: expected.trim() }),
    {
      invalidates: [['getEvalSet']],
      onSuccess: () => {
        toast({ tone: 'success', message: 'Đã sửa tình huống' });
        onClose();
      },
    },
  );
  if (!item) return null;
  return (
    <Dialog
      open
      title="Sửa tình huống"
      description="Lượt đánh giá sau chấm theo nội dung mới."
      onClose={onClose}
      onSubmit={() => save.run(item)}
      submitLabel="Lưu"
      submitting={save.pending}
      canSubmit={Boolean(input.trim() && expected.trim())}
      error={save.error?.message}
    >
      <Field label="Đầu vào">
        <Input value={input} onChange={(e) => setInput(e.target.value)} className="w-full" />
      </Field>
      <Field label="Kỳ vọng">
        <Input value={expected} onChange={(e) => setExpected(e.target.value)} className="w-full" />
      </Field>
    </Dialog>
  );
}
