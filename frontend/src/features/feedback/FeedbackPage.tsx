import { useInfiniteQuery } from '@tanstack/react-query';
import { useEffect, useMemo, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { Button } from '../../design-system/Button';
import { ManagePage } from '../../design-system/ManagePage';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { StatusChip } from '../../design-system/StatusChip';
import { useTableView } from '../../design-system/tableView';
import { formatDateTime } from '../../lib/formatVN';
import { currentDataSpace } from '../../lib/v1/client';
import {
  ERROR_KINDS,
  listFeedback,
  type ErrorKind,
  type FeedbackFilter,
  type FeedbackRow,
} from '../../lib/v1/feedback';
import { queryClient } from '../../lib/v1/queryClient';
import { useV1 } from '../../lib/v1/useV1';
import { AccessDenied, forbiddenOf } from '../access/AccessDenied';
import { FeedbackPanel, KIND_LABEL, RATING_LABEL, STATUS } from './FeedbackPanel';

/*
 * Phản hồi câu trả lời: pattern A over the Data Space's 👍/👎 and
 * reports, for whoever holds `approve`. Rating, reason, status and period are the server's filters
 * and its counts; the table searches, sorts and pages what has loaded. /data/feedback/<id> opens
 * that feedback's panel, read by id whatever the filters (an inbox link may name an old one).
 */
const PAGE_SIZE = 50;
const DAY_MS = 86_400_000;
// Its inbox request is decided elsewhere; then the panel offers the eval step.
const IN_REVIEW_POLL_MS = 5_000;

type Status = NonNullable<FeedbackFilter['status']>[number];

const RATINGS = [
  { value: 'all', label: 'Mọi đánh giá' },
  { value: 'up', label: 'Tốt' },
  { value: 'down', label: 'Chưa tốt' },
  { value: 'wrong', label: 'Báo sai' },
] as const;
const KINDS: { value: ErrorKind | 'all'; label: string }[] = [
  { value: 'all', label: 'Mọi lý do' },
  ...ERROR_KINDS,
];
const STATUSES: { value: Status | 'all'; label: string }[] = [
  { value: 'all', label: 'Mọi trạng thái' },
  ...(['open', 'in_review', 'confirmed', 'rejected'] as const).map((value) => ({
    value,
    label: STATUS[value].label,
  })),
];
const PERIODS = [
  { value: '30', label: '30 ngày' },
  { value: '7', label: '7 ngày' },
  { value: '90', label: '90 ngày' },
  { value: 'all', label: 'Mọi lúc' },
];

const SORTS = [
  { id: 'created', value: (row: FeedbackRow) => row.created_at },
  { id: 'rating', value: (row: FeedbackRow) => row.rating },
  { id: 'status', value: (row: FeedbackRow) => row.status },
];

function sinceDays(period: string): string | undefined {
  return period === 'all'
    ? undefined
    : new Date(Date.now() - Number(period) * DAY_MS).toISOString();
}

export default function FeedbackPage() {
  const { navigate, routeId } = useAppState();
  const [rating, setRating] = useState<(typeof RATINGS)[number]['value']>('all');
  const [kind, setKind] = useState<ErrorKind | 'all'>('all');
  const [status, setStatus] = useState<Status | 'all'>('all');
  const [period, setPeriod] = useState('30');
  const from = useMemo(() => sinceDays(period), [period]);
  const [openId, setOpenId] = useState<string | null>(routeId ?? null);
  useEffect(() => setOpenId(routeId ?? null), [routeId]);

  const filter: FeedbackFilter = {
    rating: rating === 'all' ? undefined : rating,
    error_kind: kind === 'all' ? undefined : kind,
    status: status === 'all' ? undefined : [status],
    from,
  };
  const list = useInfiniteQuery(
    {
      queryKey: ['v1', currentDataSpace(), 'listFeedback', filter],
      queryFn: ({ pageParam }) =>
        listFeedback({ ...filter, page_size: PAGE_SIZE, page_token: pageParam }),
      initialPageParam: '',
      getNextPageParam: (last) => last.next_page_token || undefined,
    },
    queryClient,
  );
  const rows = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]);
  const opened = useV1(
    ['listFeedback', { id: openId }],
    openId ? () => listFeedback({ id: openId }) : null,
    {
      keepPrevious: false,
      refetchInterval: (page) =>
        page?.items[0]?.status === 'in_review' ? IN_REVIEW_POLL_MS : false,
    },
  );
  const openRow = opened.data?.items[0] ?? rows.find((row) => row.id === openId);
  const counts = list.data?.pages[0]?.counts;

  const view = useTableView(rows, {
    search: (row) => `${row.question} ${row.reporter_name ?? ''} ${row.comment ?? ''}`,
    sorts: SORTS,
  });

  const forbidden = forbiddenOf(list.error ?? undefined, 'phản hồi câu trả lời');
  if (forbidden) return <AccessDenied access={forbidden} />;

  const open = (id: string | null) => {
    setOpenId(id);
    if (id) navigate('data', 'FEEDBACK', id);
    else navigate('data', 'FEEDBACK');
  };
  const periodLabel = PERIODS.find((p) => p.value === period)?.label.toLowerCase();

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Chỉ số', 'Phản hồi câu trả lời']}
        title="Phản hồi câu trả lời"
        description="Đánh giá và báo sai của người hỏi trên các câu trả lời của Data Space: xác nhận, từ chối, hoặc đưa câu đã xác nhận vào bộ eval."
      />
      <div
        role="group"
        aria-label={`Số phản hồi trong ${periodLabel}`}
        className="flex flex-wrap items-baseline gap-6 border-b border-border px-8 py-3 max-[767px]:px-3"
      >
        {(['up', 'down', 'wrong'] as const).map((key) => (
          <p key={key} className="m-0 flex items-baseline gap-2">
            <span className="text-[13px] text-muted-foreground">{RATING_LABEL[key]}</span>
            <span className="text-[20px] font-semibold tabular-nums">{counts?.[key] ?? '—'}</span>
          </p>
        ))}
        <span className="text-[13px] text-muted-foreground">trong {periodLabel}</span>
      </div>
      <ManagePage
        view={view}
        noun="phản hồi"
        searchPlaceholder="Tìm câu hỏi, người gửi, ghi chú"
        rowKey={(row) => row.id}
        rowLabel={(row) => row.question}
        loading={list.isPending}
        error={
          list.error ? (
            <Notice
              tone="error"
              action={
                <Button kind="secondary" size="sm" onClick={() => void list.refetch()}>
                  Thử lại
                </Button>
              }
            >
              Không tải được phản hồi. {list.error.message}
            </Notice>
          ) : undefined
        }
        onOpen={(row) => open(row.id)}
        openKey={openId}
        toolbar={
          <>
            <Select
              size="sm"
              label="Đánh giá"
              value={rating}
              onChange={setRating}
              options={[...RATINGS]}
            />
            <Select size="sm" label="Lý do" value={kind} onChange={setKind} options={KINDS} />
            <Select
              size="sm"
              label="Trạng thái"
              value={status}
              onChange={setStatus}
              options={STATUSES}
            />
            <Select size="sm" label="Kỳ" value={period} onChange={setPeriod} options={PERIODS} />
          </>
        }
        columns={[
          {
            id: 'created',
            header: 'Thời điểm',
            className: 'whitespace-nowrap',
            cell: (row) => formatDateTime(row.created_at),
          },
          {
            header: 'Câu hỏi',
            className: 'max-w-[380px]',
            cell: (row) => (
              <span className="flex min-w-0 items-center gap-2">
                <span className="truncate">{row.question}</span>
                {row.conversation_deleted && (
                  <span className="shrink-0 text-muted-foreground">(hội thoại đã xoá)</span>
                )}
              </span>
            ),
          },
          {
            id: 'rating',
            header: 'Đánh giá',
            cell: (row) => RATING_LABEL[row.rating as keyof typeof RATING_LABEL] ?? row.rating,
          },
          {
            header: 'Lý do',
            cell: (row) =>
              row.error_kind ? (KIND_LABEL.get(row.error_kind) ?? row.error_kind) : '—',
          },
          { header: 'Người gửi', cell: (row) => row.reporter_name ?? '—' },
          {
            id: 'status',
            header: 'Trạng thái',
            cell: (row) => {
              const shown = STATUS[row.status as keyof typeof STATUS];
              return shown ? <StatusChip tone={shown.tone}>{shown.label}</StatusChip> : row.status;
            },
          },
        ]}
        detail={
          openId ? (
            <FeedbackPanel row={openRow} loading={opened.loading} onClose={() => open(null)} />
          ) : undefined
        }
      />
      {list.hasNextPage && (
        <div className="flex justify-center border-t border-border py-3">
          <Button
            kind="secondary"
            loading={list.isFetchingNextPage}
            onClick={() => void list.fetchNextPage()}
          >
            Tải thêm
          </Button>
        </div>
      )}
    </div>
  );
}
