import { useState } from 'react';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { Icon } from '../../design-system/Icon';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { useToast } from '../../design-system/Toast';
import { decideProposal, getProposal } from '../../lib/v1/api';
import type { DecideProposal, Proposal, ProposalImpact } from '../../lib/v1/types';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { Outcome, PROPOSAL_WORD } from './Outcome';
import { Table } from '../../design-system/Table';

/*
 * "P07 · Duyệt đề xuất" (2301:19369, UC-07-03): one proposed change, decided by a person through
 * POST /v1/proposals/{id}:decide. The title with the three decisions (Từ chối, Yêu cầu sửa, Chấp
 * nhận), the change, its reason and a backtest of its effect, then the checks it passed and who
 * must approve it. Rejecting needs a reason. When the eval run changed the result of some items,
 * accepting waits until the reviewer says they looked at each (BR-28). "Thay đổi" is the api's
 * `summary` (inbox/describe.py); the raw `diff` waits behind "Chi tiết kỹ thuật".
 */
type Dialog = { decision: 'reject' | 'request_changes' } | null;

const dueText = (iso: string) => {
  const d = new Date(iso);
  const weekday = ['Chủ Nhật', 'thứ Hai', 'thứ Ba', 'thứ Tư', 'thứ Năm', 'thứ Sáu', 'thứ Bảy'][
    d.getDay()
  ];
  return `hạn ${d.toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' })} ${weekday}`;
};

const DONE_WORD = {
  accept: 'Đã chấp nhận',
  accept_with_edit: 'Đã chấp nhận',
  reject: 'Đã từ chối',
  request_changes: 'Đã yêu cầu sửa',
} as const;

export function ProposalBody({
  proposalId,
  canDecide = true,
  onDone,
  onOpenChain,
}: {
  proposalId: string;
  /** false: the request is someone else's to decide, so the decisions are not offered. */
  canDecide?: boolean;
  onDone: () => void;
  /** Opens the chain of reviewers, offered when more than one must approve. */
  onOpenChain?: () => void;
}) {
  const toast = useToast();
  const proposal = useV1(['getProposal', proposalId], () => getProposal(proposalId));
  const [dialog, setDialog] = useState<Dialog>(null);
  const [note, setNote] = useState('');
  const [noteMissing, setNoteMissing] = useState(false);
  const [reviewedRegressions, setReviewedRegressions] = useState(false);

  const decision = useV1Mutation(
    ({ p, body }: { p: Proposal; body: DecideProposal }) => decideProposal(p.id, body),
    {
      onSuccess: (_, { p, body }) => {
        toast({ tone: 'success', message: `${DONE_WORD[body.decision]} ${p.code ?? p.title}` });
        setDialog(null);
        onDone();
      },
      // The dialog closes either way; a failure shows under the title.
      onError: () => setDialog(null),
    },
  );
  const decide = (p: Proposal, body: DecideProposal) => decision.run({ p, body });
  const sending = decision.pending;
  const error = decision.error?.message;

  return (
    <AsyncRegion state={proposal} what="đề xuất">
      {(p) => {
        const open = p.status === 'pending_review';
        const decidable = open && canDecide;
        const regressions = p.eval_run?.regressions ?? 0;
        const name = p.code ?? 'đề xuất';
        return (
          <div className="flex flex-col gap-da-xl">
            <header className="flex flex-col gap-da-sm">
              <h2 className="flex items-center gap-[10px] text-foreground da-heading-2">
                {p.title}
                {decidable && <StatusChip tone="warning">Chờ bạn</StatusChip>}
              </h2>
              <p className="text-muted-foreground da-caption">
                {[
                  p.proposed_by_label && `Đề xuất bởi ${p.proposed_by_label}`,
                  dueText(p.expires_at),
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </p>
              {open && (
                <div className="flex flex-wrap gap-da-md">
                  {onOpenChain && p.approval && p.approval.steps.length > 1 && (
                    <Button kind="ghost" onClick={onOpenChain}>
                      Người duyệt & thảo luận
                    </Button>
                  )}
                  {decidable && (
                    <>
                      <Button kind="ghost" onClick={() => setDialog({ decision: 'reject' })}>
                        Từ chối
                      </Button>
                      <Button onClick={() => setDialog({ decision: 'request_changes' })}>
                        Yêu cầu sửa
                      </Button>
                      <Button
                        kind="primary"
                        loading={sending && !dialog}
                        disabled={p.diff_stale || (regressions > 0 && !reviewedRegressions)}
                        title={
                          p.diff_stale
                            ? (p.stale_reason ?? 'Đối tượng đã đổi: tính lại diff trước')
                            : regressions > 0 && !reviewedRegressions
                              ? 'Xem các câu đổi kết quả trước khi chấp nhận'
                              : undefined
                        }
                        onClick={() =>
                          decide(p, {
                            decision: 'accept',
                            reviewed_regressions: regressions > 0 && reviewedRegressions,
                          })
                        }
                      >
                        Chấp nhận
                      </Button>
                    </>
                  )}
                </div>
              )}
            </header>
            {!open && <Notice tone="info">Đề xuất này đã được xử lý.</Notice>}
            {!open && (
              <Outcome
                word={PROPOSAL_WORD[p.status] ?? 'Đã xử lý'}
                byId={p.reviews?.at(-1)?.reviewer_id}
                at={p.reviews?.at(-1)?.decided_at ?? p.applied_at}
              />
            )}
            {open && p.diff_stale && (
              // AC-07-03-05: another proposal changed this object since; the diff is stale.
              <Notice tone="warning">
                {p.stale_reason ?? 'Đối tượng đã đổi sau khi đề xuất được tạo.'}
              </Notice>
            )}
            {error && <Notice tone="error">Không gửi được quyết định: {error}</Notice>}
            {decidable && regressions > 0 && (
              // Chấp nhận stays off until this is ticked (BR-28).
              <div className="flex flex-col gap-da-sm rounded-md border border-warning/30 bg-warning-subtle px-da-md py-da-sm">
                <span className="text-foreground da-body-small">
                  {regressions} câu đánh giá đổi kết quả khi áp thay đổi này. Xem từng câu trước khi
                  chấp nhận.
                </span>
                <label className="flex items-start gap-da-md text-foreground da-body-small">
                  <input
                    type="checkbox"
                    checked={reviewedRegressions}
                    onChange={(e) => setReviewedRegressions(e.target.checked)}
                    className="mt-[3px]"
                  />
                  Tôi đã xem từng câu đổi kết quả ({regressions}) trước khi chấp nhận.
                </label>
              </div>
            )}
            <section className="flex flex-col gap-[10px]">
              <h3 className="text-foreground da-heading-3">Thay đổi</h3>
              <ChangeSummary summary={p.summary} diff={p.diff} />
              {p.reason && <p className="text-foreground da-body-small">Lý do: {p.reason}</p>}
            </section>
            {p.impact ? (
              <ImpactSection impact={p.impact} level={p.impact_level} />
            ) : (
              p.summary.preview_note && (
                <section className="flex flex-col gap-[10px]">
                  <h3 className="text-foreground da-heading-3">Ảnh hưởng</h3>
                  <p className="text-muted-foreground da-body-small">{p.summary.preview_note}</p>
                </section>
              )
            )}
            <section className="flex flex-col gap-[10px]">
              <h3 className="text-foreground da-heading-3">Kiểm thử</h3>
              {p.summary.checks_note && (
                <p className="text-foreground da-body-small">{p.summary.checks_note}</p>
              )}
              {p.checks.length === 0 && !p.summary.checks_note && (
                <p className="text-muted-foreground da-body-small">
                  Đề xuất này chưa chạy bộ đánh giá.
                </p>
              )}
              {p.checks.map((check) => (
                <p
                  key={check.text}
                  className="flex items-center gap-da-md text-foreground da-body-small"
                >
                  <Icon
                    name={check.ok ? 'check' : 'alert'}
                    size={14}
                    className={check.ok ? 'text-success' : 'text-warning'}
                  />
                  <span className="sr-only">{check.ok ? 'Đạt:' : 'Cần chú ý:'}</span>
                  {check.text}
                </p>
              ))}
            </section>
            {(p.approval || p.requires_compliance) && (
              <section className="flex flex-col gap-[10px]">
                <h3 className="text-foreground da-heading-3">Duyệt nhiều bước</h3>
                {p.approval ? (
                  <>
                    <p className="text-foreground da-body-small">
                      {p.approval.reason}:{' '}
                      {p.approval.steps.map((s) => `${s.name} (${s.role})`).join(' → ')}.
                    </p>
                    <p className="text-muted-foreground da-caption">{p.approval.note}</p>
                  </>
                ) : (
                  <p className="text-foreground da-body-small">{complianceText(p)}</p>
                )}
              </section>
            )}
            <ConfirmDialog
              open={dialog !== null}
              title={dialog?.decision === 'reject' ? `Từ chối ${name}?` : `Yêu cầu sửa ${name}?`}
              confirmLabel={dialog?.decision === 'reject' ? 'Từ chối' : 'Gửi yêu cầu sửa'}
              tone={dialog?.decision === 'reject' ? 'danger' : 'primary'}
              loading={sending}
              error={noteMissing ? 'Ghi lý do từ chối để agent biết cần sửa gì.' : undefined}
              onCancel={() => {
                setDialog(null);
                setNoteMissing(false);
              }}
              onConfirm={() => {
                if (dialog?.decision === 'reject' && !note.trim()) {
                  setNoteMissing(true);
                  return;
                }
                setNoteMissing(false);
                decide(p, { decision: dialog!.decision, note: note.trim() || undefined });
              }}
            >
              <div className="flex flex-col gap-da-sm">
                <span>
                  {dialog?.decision === 'reject'
                    ? 'Đề xuất sẽ đóng; agent đề xuất nhận lý do của bạn.'
                    : 'Đề xuất quay lại cho agent sửa theo ghi chú của bạn.'}
                </span>
                <textarea
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  aria-label={
                    dialog?.decision === 'reject' ? 'Lý do từ chối (bắt buộc)' : 'Ghi chú cho agent'
                  }
                  placeholder={
                    dialog?.decision === 'reject' ? 'Lý do từ chối (bắt buộc)' : 'Cần sửa gì?'
                  }
                  rows={3}
                  className="w-full rounded-md border border-border-strong bg-card px-da-lg py-da-md text-foreground outline-none da-body-small focus-visible:border-ring"
                />
              </div>
            </ConfirmDialog>
          </div>
        );
      }}
    </AsyncRegion>
  );
}

/** The change in words, then the raw diff folded away (the disclosure of AlertPage's query). */
function ChangeSummary({ summary, diff }: { summary: Proposal['summary']; diff: unknown }) {
  const [showDiff, setShowDiff] = useState(false);
  return (
    <>
      <p className="text-foreground da-body">{summary.headline}</p>
      {summary.fields && summary.fields.length > 0 && (
        <Table aria-label="Thay đổi" className="w-full border-collapse">
          <thead>
            <tr className="border-b border-border text-left text-muted-foreground da-caption">
              <th className="w-[160px] px-da-lg py-da-md font-normal">Mục</th>
              <th className="px-da-lg py-da-md font-normal">Hiện tại</th>
              <th className="px-da-lg py-da-md font-normal">Đề xuất</th>
            </tr>
          </thead>
          <tbody>
            {summary.fields.map((field, i) => (
              <tr key={`${field.label}-${i}`} className="border-b border-border">
                <td className="px-da-lg py-da-md text-muted-foreground da-body-small">
                  {field.label}
                </td>
                <td className="whitespace-pre-wrap px-da-lg py-da-md text-muted-foreground da-body-small">
                  {field.before ?? '—'}
                </td>
                <td className="whitespace-pre-wrap px-da-lg py-da-md text-foreground da-body-small">
                  {field.after ?? '—'}
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      <Button
        kind="ghost"
        size="sm"
        aria-expanded={showDiff}
        onClick={() => setShowDiff((v) => !v)}
        className="h-auto self-start px-0 py-0 text-primary da-body-small underline-offset-2 hover:underline"
      >
        Chi tiết kỹ thuật
      </Button>
      {showDiff && (
        <pre className="overflow-x-auto whitespace-pre-wrap rounded-md bg-subtle p-da-md text-foreground da-mono">
          {JSON.stringify(diff, null, 2)}
        </pre>
      )}
    </>
  );
}

/** "Ảnh hưởng": the backtest of the change over past periods, when the proposal carries one. */
function ImpactSection({
  impact,
  level,
}: {
  impact: ProposalImpact;
  level: Proposal['impact_level'];
}) {
  return (
    <section className="flex flex-col gap-[10px]">
      <div className="flex items-center gap-da-md">
        <h3 className="flex-1 text-foreground da-heading-3">Ảnh hưởng</h3>
        <span className="text-muted-foreground da-caption">{impact.window_label}</span>
      </div>
      <Table className="w-full border-collapse">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground da-caption">
            <th className="w-[90px] px-da-lg py-da-md font-normal">Kỳ</th>
            <th className="w-[100px] px-da-lg py-da-md font-normal">{impact.columns[0]}</th>
            <th className="w-[100px] px-da-lg py-da-md font-normal">{impact.columns[1]}</th>
            <th className="px-da-lg py-da-md font-normal">Chênh</th>
          </tr>
        </thead>
        <tbody>
          {impact.rows.map((row) => (
            <tr key={row.period} className="border-b border-border">
              <td className="px-da-lg py-da-md text-muted-foreground da-mono">{row.period}</td>
              <td className="px-da-lg py-da-md text-foreground da-mono">{row.before}</td>
              <td className="px-da-lg py-da-md text-foreground da-mono">{row.after}</td>
              <td className="px-da-lg py-da-md text-foreground da-body-small">{row.delta}</td>
            </tr>
          ))}
        </tbody>
      </Table>
      <p className={`da-body-small ${level === 'low' ? 'text-foreground' : 'text-warning'}`}>
        {impact.summary}
      </p>
    </section>
  );
}

/*
 * BR-119 as inbox/routes.py applies it: the first acceptance moves the request to the holders of
 * the compliance capability, and the second step must be someone else. The api names no person
 * for that step, so the text names the role, and says whether step one is already done.
 */
function complianceText(p: Proposal): string {
  const firstDone = (p.reviews ?? []).some(
    (r) => r.decision === 'accept' || r.decision === 'accept_with_edit',
  );
  return firstDone
    ? 'Bước 1 đã được duyệt. Bước 2 cần một người có quyền kiểm soát (compliance), khác người duyệt bước 1; thay đổi chỉ áp dụng sau bước này.'
    : 'Bước 1: bạn duyệt. Bước 2: một người có quyền kiểm soát (compliance), khác bạn, duyệt rồi thay đổi mới được áp dụng.';
}
