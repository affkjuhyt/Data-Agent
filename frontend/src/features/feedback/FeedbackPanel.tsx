import { useId, useState, type ReactNode } from 'react';
import { useAppState } from '../../AppStateContext';
import { Button } from '../../design-system/Button';
import { DetailPanel } from '../../design-system/DetailPanel';
import { Dialog } from '../../design-system/Dialog';
import { FormRow } from '../../design-system/Form';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { StatusChip } from '../../design-system/StatusChip';
import { Textarea } from '../../design-system/Textarea';
import { useToast } from '../../design-system/Toast';
import { formatDateTime } from '../../lib/formatVN';
import {
  ERROR_KINDS,
  reviewFeedback,
  sendFeedbackToEval,
  type ExpectedAction,
  type FeedbackRow,
} from '../../lib/v1/feedback';
import { listEvalSets } from '../../lib/v1/semanticLayer';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { SubjectRequests } from '../inbox/SubjectRequests';

export const RATING_LABEL = { up: 'Tốt', down: 'Chưa tốt', wrong: 'Báo sai' } as const;
export const KIND_LABEL = new Map<string, string>(ERROR_KINDS.map((k) => [k.value, k.label]));
export const STATUS = {
  open: { label: 'Mới', tone: 'neutral' },
  in_review: { label: 'Đang xem xét', tone: 'warning' },
  confirmed: { label: 'Đã xác nhận', tone: 'success' },
  rejected: { label: 'Đã từ chối', tone: 'idle' },
} as const;

const ACTIONS: { value: ExpectedAction; label: string }[] = [
  { value: 'answer', label: 'Trả lời đúng con số' },
  { value: 'clarify', label: 'Hỏi lại cho rõ' },
  { value: 'refuse_missing_source', label: 'Từ chối: thiếu nguồn' },
  { value: 'refuse_permission', label: 'Từ chối: thiếu quyền' },
  { value: 'handover', label: 'Chuyển cho người' },
  { value: 'flag_conflict', label: 'Báo số liệu mâu thuẫn' },
];
const INVALIDATES = [['listFeedback']];

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[120px_minmax(0,1fr)] gap-2 text-[13px]">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="m-0 break-words">{children}</dd>
    </div>
  );
}

/*
 * One feedback for its reviewer: question, answer as the reviewer may read it, what the reporter
 * said, then the decision (BR-62: never on one's own feedback; a rejection says why). A row in
 * review opened an inbox request, and that request decides it (the server refuses a PATCH); the
 * buttons here decide an open down vote. Confirming into an eval set is PATCH then :to-eval, in
 * that order, since only a confirmed row goes in.
 */
export function FeedbackPanel({
  row,
  loading,
  onClose,
}: {
  row: FeedbackRow | undefined;
  loading: boolean;
  onClose: () => void;
}) {
  return (
    <DetailPanel label="Chi tiết phản hồi" title={row?.question ?? 'Phản hồi'} onClose={onClose}>
      {row ? (
        <FeedbackDetail key={row.id} row={row} />
      ) : loading ? null : (
        <Notice tone="warning">Không tìm thấy phản hồi này</Notice>
      )}
    </DetailPanel>
  );
}

function FeedbackDetail({ row }: { row: FeedbackRow }) {
  const { navigate, user } = useAppState();
  const toast = useToast();
  const [reason, setReason] = useState('');
  const [reasonError, setReasonError] = useState<string>();
  const [adding, setAdding] = useState(false);
  const reasonId = useId();
  const failed = (error: Error) => toast({ tone: 'error', message: error.message });
  const decide = useV1Mutation(
    (body: { status: 'confirmed' | 'rejected'; reason?: string }) => reviewFeedback(row.id, body),
    {
      invalidates: INVALIDATES,
      onError: failed,
      onSuccess: (_, body) =>
        toast({
          tone: 'success',
          message: body.status === 'confirmed' ? 'Đã xác nhận' : 'Đã từ chối',
        }),
    },
  );

  const own = row.user_id === user.id;
  const decidable = row.status === 'open' && row.rating !== 'up';
  const status = STATUS[row.status as keyof typeof STATUS];

  const reject = () => {
    const why = reason.trim();
    if (!why) {
      setReasonError('Nhập lý do từ chối.');
      return;
    }
    decide.run({ status: 'rejected', reason: why });
  };

  return (
    <div className="flex flex-col gap-5">
      <SubjectRequests subjectKind="feedback" subjectId={row.id} className="mx-0 mt-0" />
      <section className="flex flex-col gap-1">
        <h3 className="text-[13px] font-medium text-muted-foreground">Câu hỏi</h3>
        <p className="m-0 text-[14px]">
          {row.question}
          {row.conversation_deleted && (
            <span className="text-muted-foreground"> (hội thoại đã xoá)</span>
          )}
        </p>
      </section>
      <section className="flex flex-col items-start gap-1">
        <h3 className="text-[13px] font-medium text-muted-foreground">Câu trả lời</h3>
        <p className="m-0 text-[14px]">{row.answer_summary ?? '—'}</p>
        {row.has_receipt && (
          <Button
            kind="ghost"
            size="sm"
            icon="file"
            onClick={() => navigate('analyst', 'RECEIPT', row.answer_id)}
          >
            Mở biên nhận
          </Button>
        )}
      </section>
      <dl className="m-0 flex flex-col gap-2">
        <Fact label="Đánh giá">
          {RATING_LABEL[row.rating as keyof typeof RATING_LABEL] ?? row.rating}
        </Fact>
        <Fact label="Lý do">
          {row.error_kind ? (KIND_LABEL.get(row.error_kind) ?? row.error_kind) : '—'}
        </Fact>
        <Fact label="Ghi chú">{row.comment ?? '—'}</Fact>
        <Fact label="Con số đúng">{row.expected_value ?? '—'}</Fact>
        <Fact label="Người gửi">
          {row.reporter_name ?? '—'}, {formatDateTime(row.created_at)}
        </Fact>
        <Fact label="Trạng thái">
          {status ? <StatusChip tone={status.tone}>{status.label}</StatusChip> : row.status}
        </Fact>
        {row.reason && <Fact label="Lý do quyết định">{row.reason}</Fact>}
        {row.eval_item_id && <Fact label="Bộ eval">Đã thêm thành một mục</Fact>}
      </dl>

      {own ? (
        <p className="m-0 text-[13px] text-muted-foreground">
          Đây là phản hồi của bạn: người khác duyệt nó.
        </p>
      ) : row.status === 'in_review' ? (
        <p className="m-0 border-t border-border pt-4 text-[13px] text-muted-foreground">
          Phản hồi này đã mở một yêu cầu duyệt trong Hộp việc: quyết ở yêu cầu đó. Khi đã xác nhận,
          thêm nó vào bộ eval ở đây.
        </p>
      ) : decidable ? (
        <section className="flex flex-col gap-3 border-t border-border pt-4">
          <div className="flex flex-col gap-1">
            <label htmlFor={reasonId} className="text-[13px]">
              Lý do từ chối
            </label>
            <Textarea
              id={reasonId}
              rows={2}
              value={reason}
              error={reasonError}
              onChange={(event) => {
                setReason(event.target.value);
                setReasonError(undefined);
              }}
            />
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            <Button kind="secondary" size="sm" disabled={decide.pending} onClick={reject}>
              Từ chối
            </Button>
            <Button
              kind="secondary"
              size="sm"
              disabled={decide.pending}
              onClick={() => decide.run({ status: 'confirmed' })}
            >
              Xác nhận
            </Button>
            <Button
              kind="primary"
              size="sm"
              disabled={decide.pending}
              onClick={() => setAdding(true)}
            >
              Xác nhận và thêm vào bộ eval
            </Button>
          </div>
        </section>
      ) : row.status === 'confirmed' && !row.eval_item_id ? (
        <div className="flex justify-end border-t border-border pt-4">
          <Button kind="primary" size="sm" onClick={() => setAdding(true)}>
            Thêm vào bộ eval
          </Button>
        </div>
      ) : null}

      {adding && <AddToEvalDialog row={row} onClose={() => setAdding(false)} />}
    </div>
  );
}

function AddToEvalDialog({ row, onClose }: { row: FeedbackRow; onClose: () => void }) {
  const toast = useToast();
  const sets = useV1(['listEvalSets'], listEvalSets);
  const open = (sets.data?.items ?? []).filter((set) => set.status === 'active');
  const [picked, setPicked] = useState<string | null>(null);
  // The only open set is the obvious choice.
  const setId = picked ?? (open.length === 1 ? open[0].id : null);
  // A figure hidden from this reader ("…") is no answer key: left empty, :to-eval takes the
  // reporter's own value.
  const [expected, setExpected] = useState(row.numbers_hidden ? '' : (row.expected_value ?? ''));
  const reported = row.numbers_hidden && Boolean(row.expected_value);
  const [action, setAction] = useState<ExpectedAction>('answer');
  const [tried, setTried] = useState(false);

  // Once confirmed here, a retry after a failed :to-eval only sends it again (a second PATCH is 409).
  const [confirmed, setConfirmed] = useState(row.status === 'confirmed');
  const add = useV1Mutation(
    async () => {
      if (!confirmed) {
        await reviewFeedback(row.id, { status: 'confirmed' });
        setConfirmed(true);
      }
      return sendFeedbackToEval(row.id, {
        eval_set_id: setId!,
        ...(expected.trim() && { expected: expected.trim() }),
        expected_action: action,
      });
    },
    {
      invalidates: INVALIDATES,
      onSuccess: () => {
        toast({ tone: 'success', message: 'Đã thêm vào bộ eval' });
        onClose();
      },
    },
  );
  const missingSet = !setId ? 'Chọn bộ eval.' : undefined;
  const missingExpected =
    action === 'answer' && !expected.trim() && !reported ? 'Nhập đáp án đúng.' : undefined;

  return (
    <Dialog
      open
      size="md"
      title="Thêm vào bộ eval"
      description="Câu hỏi thành một mục của bộ, được chấm từ lượt eval kế tiếp."
      onClose={onClose}
      onSubmit={() => {
        setTried(true);
        if (!missingSet && !missingExpected) add.run();
      }}
      submitLabel={confirmed ? 'Thêm' : 'Xác nhận và thêm'}
      submitting={add.pending}
      error={add.error && `Chưa thêm được: ${add.error.message}`}
    >
      {sets.data && open.length === 0 && (
        <Notice tone="warning">Data Space chưa có bộ eval nào đang mở.</Notice>
      )}
      <FormRow label="Bộ eval" error={tried ? missingSet : undefined}>
        {() => (
          <Select
            label="Bộ eval"
            placeholder="Chọn bộ eval"
            value={setId}
            onChange={setPicked}
            options={open.map((set) => ({ value: set.id, label: set.data_space_name }))}
          />
        )}
      </FormRow>
      <FormRow label="Đáp án" error={tried ? missingExpected : undefined}>
        {(field) => (
          <Input
            {...field}
            aria-label="Đáp án"
            placeholder={reported ? 'Để trống: dùng con số người báo' : undefined}
            value={expected}
            onChange={(event) => setExpected(event.target.value)}
          />
        )}
      </FormRow>
      <FormRow label="Hành động đúng">
        {() => (
          <Select label="Hành động đúng" value={action} onChange={setAction} options={ACTIONS} />
        )}
      </FormRow>
    </Dialog>
  );
}
