import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { SideRail } from '../../components/shell/SideRail';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { Icon } from '../../design-system/Icon';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { decideProposal, getProposal, listInbox } from '../../lib/v1/api';
import type { DecideProposal, Proposal, ProposalImpact } from '../../lib/v1/types';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { decisionKindOf } from './decision';
import { LinkButton } from '../../components/shell/AppLink';

/*
 * "P07 · Duyệt đề xuất" (2301:19369, UC-07-03): one proposed change, decided by a person.
 * The Cần bạn rail (counts by kind), a bordered header with the three decisions (Từ chối,
 * Yêu cầu sửa, Chấp nhận), the change side by side, its reason and a backtest of its effect;
 * on the right, on --background, the checks it passed and who must approve it.
 * Rejecting needs a reason (proposal_review: note required for reject). When the eval run changed
 * the result of some items, accepting waits until the reviewer says they looked at each (BR-28).
 * "Thay đổi" is the api's `summary` (inbox/describe.py): one sentence saying what accepting does
 * and the fields it changes, current against proposed, with ids already turned into names. The
 * raw `diff` waits behind "Chi tiết kỹ thuật" for whoever needs it; `impact` without the drawn
 * shape is left out, never invented.
 */
type Dialog = { decision: 'reject' | 'request_changes' } | null;

const dueText = (iso: string) => {
  const d = new Date(iso);
  const weekday = ['Chủ Nhật', 'thứ Hai', 'thứ Ba', 'thứ Tư', 'thứ Năm', 'thứ Sáu', 'thứ Bảy'][
    d.getDay()
  ];
  return `hạn ${d.toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' })} ${weekday}`;
};

export default function ProposalPage() {
  const { routeId, navigate } = useAppState();
  const toast = useToast();
  const proposal = useV1(['getProposal', routeId], routeId ? () => getProposal(routeId) : null);
  const inbox = useV1(['listInbox', 'pending'], () => listInbox());
  const [dialog, setDialog] = useState<Dialog>(null);
  const [note, setNote] = useState('');
  const [noteMissing, setNoteMissing] = useState(false);
  const [reviewedRegressions, setReviewedRegressions] = useState(false);

  const decision = useV1Mutation(
    ({ p, body }: { p: Proposal; body: DecideProposal }) => decideProposal(p.id, body),
    {
      onSuccess: (_, { p, body }) => {
        const word = {
          accept: 'Đã chấp nhận',
          accept_with_edit: 'Đã chấp nhận',
          reject: 'Đã từ chối',
          request_changes: 'Đã yêu cầu sửa',
        }[body.decision];
        toast({ tone: 'success', message: `${word} ${p.code ?? p.title}` });
        navigate('needs-you');
        setDialog(null);
      },
      // The dialog closes either way; a failure shows under the header.
      onError: () => setDialog(null),
    },
  );
  const decide = (p: Proposal, body: DecideProposal) => decision.run({ p, body });
  const sending = decision.pending;
  const error = decision.error?.message;

  const items = inbox.data?.items ?? [];
  const countOf = (kind: string) => items.filter((r) => decisionKindOf(r) === kind).length;

  return (
    <div className="flex min-h-full">
      <SideRail
        label="Cần bạn"
        active="APPROVE"
        onSelect={() => navigate('needs-you')}
        counts={
          inbox.data
            ? {
                ALL: items.length,
                APPROVE: countOf('approve'),
                CHOOSE: countOf('choose'),
                COMPARE: countOf('compare'),
              }
            : undefined
        }
        groups={[
          {
            label: 'Cần bạn',
            items: [
              { id: 'ALL', label: 'Tất cả' },
              { id: 'APPROVE', label: 'Duyệt thay đổi' },
              { id: 'CHOOSE', label: 'Chọn phương án' },
              { id: 'COMPARE', label: 'So sánh nguồn' },
            ],
          },
        ]}
      />
      <div className="flex min-w-0 flex-1 flex-col">
        <AsyncRegion state={proposal} what="đề xuất">
          {(p) => {
            const open = p.status === 'pending_review';
            const regressions = p.eval_run?.regressions ?? 0;
            const name = p.code ?? 'đề xuất';
            return (
              <>
                <PageHeader
                  bordered
                  breadcrumb={['Cần bạn', 'Duyệt thay đổi', ...(p.code ? [p.code] : [])]}
                  title={
                    <span className="flex items-center gap-[10px]">
                      {p.title}
                      {open && <StatusChip tone="warning">Chờ bạn</StatusChip>}
                    </span>
                  }
                  description={[
                    p.proposed_by_label && `Đề xuất bởi ${p.proposed_by_label}`,
                    dueText(p.expires_at),
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                  actions={
                    open && (
                      <>
                        {p.approval && p.approval.steps.length > 1 && (
                          <LinkButton area="needs-you" page="APPROVAL" id={p.id} kind="ghost">
                            Người duyệt & thảo luận
                          </LinkButton>
                        )}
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
                    )
                  }
                />
                {!open && (
                  <div className="px-da-3xl pt-da-xl">
                    <Notice tone="info">Đề xuất này đã được xử lý.</Notice>
                  </div>
                )}
                {open && p.diff_stale && (
                  // AC-07-03-05: another proposal changed this object since; the diff is stale.
                  <div className="px-da-3xl pt-da-xl">
                    <Notice tone="warning">
                      {p.stale_reason ?? 'Đối tượng đã đổi sau khi đề xuất được tạo.'}
                    </Notice>
                  </div>
                )}
                {error && (
                  <div className="px-da-3xl pt-da-xl">
                    <Notice tone="error">Không gửi được quyết định: {error}</Notice>
                  </div>
                )}
                <div className="flex min-h-0 flex-1 max-[1279px]:flex-col">
                  <div className="flex min-w-0 flex-1 flex-col pl-da-3xl pr-da-2xl">
                    {open && regressions > 0 && (
                      // In the main column, where it is always seen: on a narrow window the side
                      // panel goes below, and Chấp nhận stays off until this is ticked (BR-28).
                      <div className="mt-da-xl flex flex-col gap-da-sm rounded-md border border-warning/30 bg-warning-subtle px-da-md py-da-sm">
                        <span className="text-foreground da-body-small">
                          {regressions} câu đánh giá đổi kết quả khi áp thay đổi này. Xem từng câu
                          trước khi chấp nhận.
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
                    <section className="flex flex-col gap-[10px] border-b border-border py-da-xl">
                      <h2 className="text-foreground da-heading-3">Thay đổi</h2>
                      <ChangeSummary summary={p.summary} diff={p.diff} />
                      {p.reason && (
                        <p className="text-foreground da-body-small">Lý do: {p.reason}</p>
                      )}
                    </section>
                    {p.impact ? (
                      <ImpactSection impact={p.impact} level={p.impact_level} />
                    ) : (
                      p.summary.preview_note && (
                        <section className="flex flex-col gap-[10px] border-b border-border py-da-xl">
                          <h2 className="text-foreground da-heading-3">Ảnh hưởng</h2>
                          <p className="text-muted-foreground da-body-small">
                            {p.summary.preview_note}
                          </p>
                        </section>
                      )
                    )}
                  </div>
                  <aside className="flex w-[340px] shrink-0 flex-col gap-[10px] border-l border-border bg-background px-da-2xl pt-[20px] max-[1279px]:w-full max-[1279px]:border-l-0 max-[1279px]:border-t max-[1279px]:pb-da-xl">
                    <h2 className="text-foreground da-heading-3">Kiểm thử</h2>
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
                    {p.approval ? (
                      <>
                        <h2 className="text-foreground da-heading-3">Duyệt nhiều bước</h2>
                        <p className="text-foreground da-body-small">
                          {p.approval.reason}:{' '}
                          {p.approval.steps.map((s) => `${s.name} (${s.role})`).join(' → ')}.
                        </p>
                        <p className="text-muted-foreground da-caption">{p.approval.note}</p>
                      </>
                    ) : (
                      p.requires_compliance && (
                        <>
                          <h2 className="text-foreground da-heading-3">Duyệt nhiều bước</h2>
                          <p className="text-foreground da-body-small">{complianceText(p)}</p>
                        </>
                      )
                    )}
                  </aside>
                </div>
                <ConfirmDialog
                  open={dialog !== null}
                  title={
                    dialog?.decision === 'reject' ? `Từ chối ${name}?` : `Yêu cầu sửa ${name}?`
                  }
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
                        dialog?.decision === 'reject'
                          ? 'Lý do từ chối (bắt buộc)'
                          : 'Ghi chú cho agent'
                      }
                      placeholder={
                        dialog?.decision === 'reject' ? 'Lý do từ chối (bắt buộc)' : 'Cần sửa gì?'
                      }
                      rows={3}
                      className="w-full rounded-md border border-border-strong bg-card px-da-lg py-da-md text-foreground outline-none da-body-small focus-visible:border-ring"
                    />
                  </div>
                </ConfirmDialog>
              </>
            );
          }}
        </AsyncRegion>
      </div>
    </div>
  );
}

/** The change in words, then the raw diff folded away (the disclosure of AlertPage's query). */
function ChangeSummary({ summary, diff }: { summary: Proposal['summary']; diff: unknown }) {
  const [showDiff, setShowDiff] = useState(false);
  return (
    <>
      <p className="text-foreground da-body">{summary.headline}</p>
      {summary.fields && summary.fields.length > 0 && (
        <table aria-label="Thay đổi" className="w-full border-collapse">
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
        </table>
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
    <section className="flex flex-col gap-[10px] border-b border-border py-da-xl">
      <div className="flex items-center gap-da-md">
        <h2 className="flex-1 text-foreground da-heading-3">Ảnh hưởng</h2>
        <span className="text-muted-foreground da-caption">{impact.window_label}</span>
      </div>
      <table className="w-full border-collapse">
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
      </table>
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
