import { useEffect, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { Badge } from '../../design-system/Badge';
import { Button } from '../../design-system/Button';
import { DateField } from '../../design-system/DateField';
import { Dialog } from '../../design-system/Dialog';
import { Input } from '../../design-system/Input';
import { ManagePage } from '../../design-system/ManagePage';
import type { MenuEntry } from '../../design-system/Menu';
import { Notice } from '../../design-system/Notice';
import { Segmented } from '../../design-system/Segmented';
import { Select } from '../../design-system/Select';
import { useTableView } from '../../design-system/tableView';
import { useBulkAction } from '../../design-system/useBulkAction';
import { formatDateTime } from '../../lib/formatVN';
import { deleteConversation, restoreConversation, type Conversation } from '../../lib/v1/questions';
import { titleOf } from './chat/ConversationRow';
import { TITLE_MAX, useConversationActions, useConversations } from './chat/useConversations';

const SEARCH_DEBOUNCE_MS = 250;
const INVALIDATES = [['conversations']];
const VIETNAM_OFFSET = '+07:00';

const CHANNELS = [
  { value: 'all', label: 'Tất cả kênh (trừ API)' },
  { value: 'web', label: 'Web' },
  { value: 'mobile', label: 'Mobile' },
  { value: 'teams', label: 'Teams' },
  { value: 'zalo', label: 'Zalo' },
  { value: 'mcp', label: 'MCP' },
  { value: 'api', label: 'API' },
];
const CHANNEL_LABEL = new Map(CHANNELS.map((channel) => [channel.value, channel.label]));

/** The server bounds with `< to`, so the chosen last day is closed by the start of the next one. */
function nextDay(isoDay: string): string {
  const [year, month, day] = isoDay.split('-').map(Number);
  return new Date(Date.UTC(year, month - 1, day + 1)).toISOString().slice(0, 10);
}

type StateFilter = 'active' | 'deleted';
type PinFilter = 'all' | 'pinned';

const SORTS = [
  { id: 'title', value: (row: Conversation) => titleOf(row) },
  { id: 'count', value: (row: Conversation) => row.question_count },
  { id: 'last', value: (row: Conversation) => row.last_question_at },
  { id: 'channel', value: (row: Conversation) => row.channel },
];

/*
 * Tất cả hội thoại, pattern A over the caller's conversations. State, pin, channel, dates and the
 * search text are the server's filters (they reach past the loaded pages); the table only sorts
 * and pages what has loaded.
 */
export default function ConversationsPage() {
  const { navigate } = useAppState();
  const [state, setState] = useState<StateFilter>('active');
  const [pin, setPin] = useState<PinFilter>('all');
  const [channel, setChannel] = useState('all');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [serverQuery, setServerQuery] = useState('');
  const [renaming, setRenaming] = useState<Conversation | null>(null);
  const [draftTitle, setDraftTitle] = useState('');

  const conversations = useConversations(
    {
      q: serverQuery || undefined,
      state,
      pinned: pin === 'pinned' ? true : undefined,
      channel: channel === 'all' ? undefined : [channel],
      from: from ? `${from}T00:00:00${VIETNAM_OFFSET}` : undefined,
      to: to ? `${nextDay(to)}T00:00:00${VIETNAM_OFFSET}` : undefined,
    },
    { pageSize: 50 },
  );
  const actions = useConversationActions();

  const view = useTableView(conversations.rows, {
    // The server already matched by content: its text rides along so those rows stay.
    search: (row) => `${titleOf(row)} ${serverQuery}`,
    sorts: SORTS,
  });
  useEffect(() => {
    const timer = setTimeout(() => setServerQuery(view.query.trim()), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [view.query]);

  const remove = useBulkAction<Conversation>({
    act: (row) => deleteConversation(row.id),
    invalidates: INVALIDATES,
    verb: 'xoá',
    noun: 'hội thoại',
    name: titleOf,
    confirm: 'Hội thoại rời danh sách; vào "Đã xoá" để khôi phục.',
  });
  const restore = useBulkAction<Conversation>({
    act: (row) => restoreConversation(row.id),
    invalidates: INVALIDATES,
    verb: 'khôi phục',
    noun: 'hội thoại',
    name: titleOf,
  });

  const open = (row: Conversation) => navigate('analyst', 'ASK', row.id);
  const rowActions = (row: Conversation): MenuEntry[] =>
    row.deleted_at
      ? [
          { label: 'Mở', onSelect: () => open(row) },
          { label: 'Khôi phục', onSelect: () => void actions.restore(row.id) },
        ]
      : [
          { label: 'Mở', onSelect: () => open(row) },
          {
            label: 'Đổi tên',
            onSelect: () => {
              setRenaming(row);
              setDraftTitle(row.title ?? '');
            },
          },
          {
            label: row.pinned_at ? 'Bỏ ghim' : 'Ghim',
            onSelect: () => actions.setPinned(row.id, !row.pinned_at),
          },
          { kind: 'separator' },
          { label: 'Xoá', danger: true, onSelect: () => actions.remove(row.id) },
        ];

  const saveTitle = () => {
    const next = draftTitle.trim();
    if (renaming && next && next !== renaming.title) actions.rename(renaming.id, next);
    setRenaming(null);
  };

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Phân tích', 'Agent Chat', 'Tất cả hội thoại']}
        title="Tất cả hội thoại"
        description="Mọi hội thoại của bạn với agent: tìm theo tiêu đề hoặc nội dung câu hỏi, ghim, đổi tên, xoá và khôi phục."
      />
      <ManagePage
        view={view}
        noun="hội thoại"
        searchPlaceholder="Tìm tiêu đề hoặc nội dung câu hỏi"
        rowKey={(row) => row.id}
        rowLabel={titleOf}
        loading={conversations.firstLoad}
        error={
          conversations.error ? (
            <Notice
              tone="error"
              action={
                <Button kind="secondary" size="sm" onClick={conversations.reload}>
                  Thử lại
                </Button>
              }
            >
              Không tải được hội thoại. {conversations.error.message}
            </Notice>
          ) : undefined
        }
        onOpen={open}
        rowActions={rowActions}
        bulkActions={(rows, clear) =>
          state === 'deleted' ? (
            <Button kind="secondary" size="sm" onClick={() => restore.run(rows, clear)}>
              Khôi phục
            </Button>
          ) : (
            <Button kind="secondary" size="sm" onClick={() => remove.run(rows, clear)}>
              Xoá
            </Button>
          )
        }
        toolbar={
          <>
            <Segmented
              label="Trạng thái"
              value={state}
              onChange={setState}
              items={[
                { value: 'active', label: 'Đang dùng' },
                { value: 'deleted', label: 'Đã xoá' },
              ]}
            />
            <Select
              size="sm"
              label="Ghim"
              value={pin}
              onChange={setPin}
              options={[
                { value: 'all', label: 'Tất cả' },
                { value: 'pinned', label: 'Đã ghim' },
              ]}
            />
            <Select
              size="sm"
              label="Kênh"
              value={channel}
              onChange={setChannel}
              options={CHANNELS}
            />
            <DateField
              label="Từ ngày"
              value={from}
              onChange={setFrom}
              max={to || undefined}
              clearable
            />
            <DateField
              label="Đến ngày"
              value={to}
              onChange={setTo}
              min={from || undefined}
              clearable
            />
          </>
        }
        columns={[
          {
            id: 'title',
            header: 'Tiêu đề',
            className: 'max-w-[420px]',
            cell: (row) => (
              <span className="flex items-center gap-2">
                <span className="truncate">{titleOf(row)}</span>
                {row.pinned_at && <Badge>Đã ghim</Badge>}
                {row.running && <Badge tone="info">Đang chạy</Badge>}
              </span>
            ),
          },
          {
            id: 'count',
            header: 'Số câu',
            className: 'tabular-nums',
            cell: (row) => row.question_count,
          },
          {
            id: 'last',
            header: 'Lần hỏi cuối',
            className: 'whitespace-nowrap',
            cell: (row) => formatDateTime(row.last_question_at),
          },
          {
            id: 'channel',
            header: 'Kênh',
            cell: (row) => CHANNEL_LABEL.get(row.channel) ?? row.channel,
          },
          {
            header: 'Phiên',
            cell: (row) => (row.workspace_id ? 'Trong phiên' : '—'),
          },
        ]}
      />
      {(conversations.hasMore || conversations.loadingMore) && (
        <div className="flex justify-center border-t border-border py-3">
          <Button
            kind="secondary"
            loading={conversations.loadingMore}
            onClick={conversations.loadMore}
          >
            Tải thêm
          </Button>
        </div>
      )}
      {remove.dialog}
      <Dialog
        open={renaming !== null}
        title="Đổi tên hội thoại"
        size="sm"
        onClose={() => setRenaming(null)}
        onSubmit={saveTitle}
        submitLabel="Lưu"
        canSubmit={draftTitle.trim() !== ''}
      >
        <Input
          aria-label="Tiêu đề hội thoại"
          maxLength={TITLE_MAX}
          value={draftTitle}
          onChange={(event) => setDraftTitle(event.target.value)}
          className="w-full"
        />
      </Dialog>
    </div>
  );
}
