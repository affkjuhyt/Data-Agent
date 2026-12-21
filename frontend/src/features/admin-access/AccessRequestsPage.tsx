import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { EmptyState } from '../../design-system/EmptyState';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { StatusChip } from '../../design-system/StatusChip';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { Textarea } from '../../design-system/Textarea';
import { useToast } from '../../design-system/Toast';
import { cn } from '../../lib/utils';
import { formatTime } from '../../lib/formatVN';
import {
  CAPABILITY_ASKED,
  NARROWER_CAPABILITIES,
  decideAccessRequest,
  getAccessRequest,
  listAccessRequests,
  type AccessCapability,
  type AccessRequest,
  type DecideAccess,
} from '../../lib/v1/adminAccess';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { dayMonth, daysUntil } from './format';
import { Table } from '../../design-system/Table';

/*
 * "P11 · Yêu cầu quyền · Người duyệt" (2305:19774, UC-11-07): one pending request with what is
 * asked, why, for how long and the current scope; the agent's suggestion; "Nếu cấp" before and
 * after. On the right, the approver's queue. Without an id the first request of the queue opens.
 * Từ chối needs a reason; Cấp hẹp hơn picks one of the capabilities the api narrows the request to.
 * The api's request holds ids and a capability, not the frame's sentences: what it cannot say
 * (current scope, origin, approver, "Nếu cấp", a decision deadline) is left out, not drawn empty.
 */
const STATUS_LABEL: Record<AccessRequest['status'], string> = {
  pending: 'Chờ duyệt',
  approved: 'Đã cấp',
  narrowed: 'Đã cấp hẹp hơn',
  rejected: 'Đã từ chối',
  expired: 'Hết hạn',
  cancelled: 'Đã huỷ',
};

type Dialog = 'reject' | 'narrow' | null;

export default function AccessRequestsPage() {
  const { routeId, navigate } = useAppState();
  const queue = useV1(['listAccessRequests', { status: 'pending' }], () =>
    listAccessRequests({ status: 'pending' }),
  );
  const queueItems = queue.data?.items ?? [];
  const currentId = routeId ?? queueItems[0]?.id;
  const request = useV1(
    ['getAccessRequest', currentId],
    currentId ? () => getAccessRequest(currentId) : null,
  );

  if (!routeId && queue.data && queueItems.length === 0) {
    return (
      <div className="flex flex-col">
        <PageHeader bordered breadcrumb={['Quản trị', 'Yêu cầu quyền']} title="Yêu cầu quyền" />
        <div className="px-da-3xl pt-da-xl">
          <EmptyState
            icon="lock"
            title="Không có yêu cầu quyền nào đang chờ"
            description="Khi ai đó xin thêm quyền vào Data Space bạn phụ trách, yêu cầu sẽ hiện ở đây."
          />
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-full flex-col">
      {!currentId ? (
        <div className="px-da-3xl pt-da-xl">
          <AsyncRegion state={queue} what="yêu cầu quyền">
            {() => null}
          </AsyncRegion>
        </div>
      ) : (
        <AsyncRegion state={request} what="yêu cầu quyền" skeletonRows={5}>
          {(r) => (
            <RequestDetail
              request={r}
              queue={queueItems}
              onDecided={(next) => {
                queue.reload();
                navigate('admin', 'ACCESS_REQUESTS', next);
                if (!next || next === r.id) request.reload();
              }}
              onOpen={(id) => navigate('admin', 'ACCESS_REQUESTS', id)}
            />
          )}
        </AsyncRegion>
      )}
    </div>
  );
}

function RequestDetail({
  request: r,
  queue,
  onDecided,
  onOpen,
}: {
  request: AccessRequest;
  queue: AccessRequest[];
  onDecided: (nextId: string | undefined) => void;
  onOpen: (id: string) => void;
}) {
  const toast = useToast();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [note, setNote] = useState('');
  const narrower = NARROWER_CAPABILITIES[r.capability as AccessCapability] ?? [];
  const [scope, setScope] = useState<AccessCapability | null>(null);
  const [missing, setMissing] = useState(false);
  const pending = r.status === 'pending';
  // AccessRequestView has no impact; readAccessRequest fills []. Guard here so a raw wire
  // answer cannot crash useTableView on source.map.
  const impactRows = r.impact ?? [];
  const impact = useTableView(impactRows, {
    search: (row) => `${row.label} ${row.before} ${row.after}`,
    filters: [{ id: 'label', label: 'Thay đổi', value: (row) => row.label }],
    sorts: [
      { id: 'label', value: (row) => row.label },
      { id: 'before', value: (row) => row.before },
      { id: 'after', value: (row) => row.after },
    ],
    pageSize: 50,
  });
  const asked = Math.max(1, daysUntil(r.requested_until, new Date(r.created_at)));

  const decision = useV1Mutation(
    (body: DecideAccess) => decideAccessRequest(r.id, body, r.data_space_id),
    {
      onSuccess: (_, body) => {
        const word = { approve: 'Đã cấp quyền', narrow: 'Đã cấp hẹp hơn', reject: 'Đã từ chối' }[
          body.decision
        ];
        toast({ tone: 'success', message: `${word} · ${r.code}. Người xin đã được báo.` });
        setDialog(null);
        onDecided(queue.find((q) => q.id !== r.id)?.id);
      },
      onError: () => setDialog(null),
    },
  );
  const decide = decision.run;
  const sending = decision.pending;
  const error = decision.error?.message;

  const openDialog = (kind: Dialog) => {
    setNote('');
    setScope(narrower[0] ?? null);
    setMissing(false);
    setDialog(kind);
  };

  return (
    <>
      <PageHeader
        bordered
        breadcrumb={['Quản trị', 'Yêu cầu quyền', r.code]}
        title={
          <span className="flex items-center gap-[10px]">
            {r.title}
            <StatusChip tone={pending ? 'warning' : 'neutral'}>{STATUS_LABEL[r.status]}</StatusChip>
          </span>
        }
        description={[
          `Gửi ${dayMonth(r.created_at)} ${formatTime(r.created_at)}${r.origin_text ? ` ${r.origin_text}` : ''}`,
          r.approver_name &&
            `người duyệt: ${r.approver_name}${r.approver_role ? ` (${r.approver_role})` : ''}`,
        ]
          .filter(Boolean)
          .join(' · ')}
        actions={
          pending && (
            <>
              <Button kind="ghost" onClick={() => openDialog('reject')}>
                Từ chối
              </Button>
              {narrower.length > 0 && (
                <Button onClick={() => openDialog('narrow')}>Cấp hẹp hơn</Button>
              )}
              <Button
                kind="primary"
                loading={sending && !dialog}
                onClick={() => decide({ decision: 'approve' })}
              >
                Cấp quyền
              </Button>
            </>
          )
        }
      />
      {error && (
        <div className="px-da-3xl pt-da-xl">
          <Notice tone="error">Không gửi được quyết định: {error}</Notice>
        </div>
      )}
      <div className="flex min-h-0 flex-1">
        <div className="flex min-w-0 flex-1 flex-col gap-[14px] pl-da-3xl pr-da-2xl pt-da-xl pb-da-xl">
          <h2 className="text-foreground da-heading-3">Yêu cầu</h2>
          <dl className="flex flex-col gap-[14px] da-body-small">
            {[
              ['Xin', r.scope_text],
              ['Lý do', `“${r.reason}”`],
              ['Thời hạn xin', `${asked} ngày · tới ${dayMonth(r.requested_until)}`],
              ['Phạm vi hiện tại', r.current_scope_text],
            ]
              .filter(([, value]) => value)
              .map(([label, value]) => (
                <div key={label} className="flex gap-da-xl">
                  <dt className="w-[140px] shrink-0 text-muted-foreground">{label}</dt>
                  <dd className="min-w-0 flex-1 text-foreground">{value}</dd>
                </div>
              ))}
          </dl>
          {r.suggestion && (
            <>
              <h2 className="text-foreground da-heading-3">Agent gợi ý</h2>
              <p className="rounded-md bg-background px-[14px] py-da-lg text-foreground da-body-small">
                {r.suggestion}
              </p>
            </>
          )}
          {impactRows.length > 0 && (
            <>
              <h2 className="text-foreground da-heading-3">Nếu cấp</h2>
              <TableToolbar view={impact} placeholder="Tìm thay đổi…" searchLabel="Tìm thay đổi" />
              <Table className="w-full border-collapse">
                <thead>
                  <tr className="border-b border-border text-left text-muted-foreground da-caption">
                    <SortableTh
                      view={impact}
                      column="label"
                      className="px-da-lg py-da-md font-normal"
                    >
                      Thay đổi
                    </SortableTh>
                    <SortableTh
                      view={impact}
                      column="before"
                      className="w-[160px] px-da-lg py-da-md font-normal"
                    >
                      Trước
                    </SortableTh>
                    <SortableTh
                      view={impact}
                      column="after"
                      className="w-[220px] px-da-lg py-da-md font-normal"
                    >
                      Sau
                    </SortableTh>
                  </tr>
                </thead>
                <tbody>
                  {impact.rows.map((row) => (
                    <tr key={row.label} className="border-b border-border">
                      <td className="px-da-lg py-da-md text-foreground da-body-small">
                        {row.label}
                      </td>
                      <td className="px-da-lg py-da-md text-muted-foreground da-mono">
                        {row.before}
                      </td>
                      <td className="px-da-lg py-da-md text-foreground da-mono">{row.after}</td>
                    </tr>
                  ))}
                </tbody>
              </Table>
              <TablePager view={impact} />
            </>
          )}
        </div>
        <aside className="flex w-[320px] shrink-0 flex-col gap-[10px] border-l border-border bg-background px-da-2xl pt-[20px] max-[1279px]:hidden">
          <h2 className="text-foreground da-heading-3">Hàng chờ của bạn</h2>
          <ul className="flex flex-col">
            {queue.map((q) => (
              <QueueRow key={q.id} item={q} current={q.id === r.id} onOpen={() => onOpen(q.id)} />
            ))}
          </ul>
          <p className="text-muted-foreground da-caption">
            UC-11-07 · quyền cấp tạm có hạn và tự thu hồi; người xin nhận thông báo kết quả
          </p>
        </aside>
      </div>
      <ConfirmDialog
        open={dialog !== null}
        title={dialog === 'reject' ? `Từ chối ${r.code}?` : `Cấp hẹp hơn cho ${r.code}?`}
        confirmLabel={dialog === 'reject' ? 'Từ chối' : 'Cấp hẹp hơn'}
        tone={dialog === 'reject' ? 'danger' : 'primary'}
        loading={sending}
        error={
          missing
            ? dialog === 'reject'
              ? 'Ghi lý do để người xin biết vì sao.'
              : 'Chọn quyền được cấp.'
            : undefined
        }
        onCancel={() => setDialog(null)}
        onConfirm={() => {
          if (dialog === 'reject' ? !note.trim() : !scope) {
            setMissing(true);
            return;
          }
          decide(
            dialog === 'reject' || !scope
              ? { decision: 'reject', note: note.trim() }
              : {
                  decision: 'narrow',
                  granted_scope: { capability: scope },
                  note: note.trim() || undefined,
                },
          );
        }}
      >
        <div className="flex flex-col gap-da-sm">
          <span>
            {dialog === 'reject'
              ? 'Người xin nhận lý do của bạn và có thể gửi lại yêu cầu hẹp hơn.'
              : `Quyền được cấp tới ${dayMonth(r.requested_until)} rồi tự thu hồi.`}
          </span>
          {dialog === 'narrow' && (
            <Select<AccessCapability>
              label="Quyền được cấp"
              options={narrower.map((c) => ({ value: c, label: CAPABILITY_ASKED[c] }))}
              value={scope}
              onChange={setScope}
            />
          )}
          <Textarea
            value={note}
            onChange={(e) => setNote(e.target.value)}
            aria-label={dialog === 'reject' ? 'Lý do từ chối (bắt buộc)' : 'Ghi chú cho người xin'}
            placeholder={dialog === 'reject' ? 'Lý do từ chối (bắt buộc)' : 'Ghi chú cho người xin'}
            rows={3}
            className="w-full"
          />
        </div>
      </ConfirmDialog>
    </>
  );
}

function QueueRow({
  item,
  current,
  onOpen,
}: {
  item: AccessRequest;
  current: boolean;
  onOpen: () => void;
}) {
  const days = item.due_at ? daysUntil(item.due_at) : null;
  // Without a decision deadline the row says when it was sent.
  const due = current
    ? { tone: 'warning' as const, text: 'đang xem' }
    : days === null
      ? { tone: 'idle' as const, text: `gửi ${dayMonth(item.created_at)}` }
      : days <= 0
        ? { tone: 'warning' as const, text: 'hạn hôm nay' }
        : { tone: 'idle' as const, text: `${days} ngày` };
  return (
    <li className="border-b border-border">
      <Button
        wrap
        kind="secondary"
        size="sm"
        type="button"
        aria-current={current || undefined}
        onClick={onOpen}
        className={cn(
          'flex w-full items-center gap-da-md py-da-sm text-left',
          !current && 'hover:bg-subtle',
        )}
      >
        <span className="min-w-0 flex-1 text-foreground da-body-small">{item.queue_label}</span>
        <StatusChip tone={due.tone}>{due.text}</StatusChip>
      </Button>
    </li>
  );
}
