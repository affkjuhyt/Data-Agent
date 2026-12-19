import { useRef, useState } from 'react';
import { Badge } from '../../../design-system/Badge';
import { Input } from '../../../design-system/Input';
import { Menu } from '../../../design-system/Menu';
import { cn } from '../../../lib/utils';
import type { Conversation } from '../../../lib/v1/questions';
import { TITLE_MAX, useConversationActions } from './useConversations';

const TIME_ZONE = 'Asia/Ho_Chi_Minh';
const timeFormat = new Intl.DateTimeFormat('vi-VN', {
  timeZone: TIME_ZONE,
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
});
const dayFormat = new Intl.DateTimeFormat('vi-VN', {
  timeZone: TIME_ZONE,
  day: '2-digit',
  month: '2-digit',
});
const calendarDay = new Intl.DateTimeFormat('en-CA', { timeZone: TIME_ZONE });

/** Today shows the time, any other day dd/MM. */
function relativeTime(iso: string): string {
  const at = new Date(iso);
  return calendarDay.format(at) === calendarDay.format(new Date())
    ? timeFormat.format(at)
    : dayFormat.format(at);
}

export const titleOf = (row: Conversation): string =>
  row.title?.trim() || 'Hội thoại không tiêu đề';

export function ConversationRow({
  row,
  active,
  onOpen,
  onDeleted,
}: {
  row: Conversation;
  active: boolean;
  onOpen: (id: string) => void;
  onDeleted?: (id: string) => void;
}) {
  const actions = useConversationActions({ onDeleted });
  const [draft, setDraft] = useState<string | null>(null);
  const pinned = row.pinned_at !== null;

  const settled = useRef(false);

  const finishRename = (save: boolean) => {
    // Removing the focused input may fire blur with a stale draft: commit once per edit.
    if (settled.current) return;
    settled.current = true;
    const next = draft?.trim();
    setDraft(null);
    if (save && next && next !== row.title) actions.rename(row.id, next);
  };

  return (
    <li
      className={cn(
        'group flex items-center gap-da-xs rounded-md pr-da-xs hover:bg-subtle',
        active && 'bg-accent text-primary',
      )}
    >
      {draft === null ? (
        <button
          type="button"
          aria-current={active ? 'page' : undefined}
          onClick={() => onOpen(row.id)}
          className="flex min-w-0 flex-1 items-center gap-da-sm rounded-md px-da-md py-da-sm text-left da-body-small"
        >
          {row.running && (
            <span
              role="img"
              aria-label="Đang chạy"
              className="size-2 shrink-0 animate-pulse rounded-full bg-primary"
            />
          )}
          <span className="min-w-0 flex-1 truncate">{titleOf(row)}</span>
          {row.workspace_id && <Badge>Phiên</Badge>}
          <span className="shrink-0 text-muted-foreground da-caption">
            {relativeTime(row.last_question_at)}
          </span>
        </button>
      ) : (
        <Input
          autoFocus
          aria-label="Tên cuộc trò chuyện"
          maxLength={TITLE_MAX}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={() => finishRename(true)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') finishRename(true);
            else if (e.key === 'Escape') finishRename(false);
          }}
          className="min-w-0 flex-1"
        />
      )}
      <Menu
        label={`Tác vụ: ${titleOf(row)}`}
        items={[
          {
            label: 'Đổi tên',
            icon: 'edit',
            onSelect: () => {
              settled.current = false;
              setDraft(row.title ?? '');
            },
          },
          {
            label: pinned ? 'Bỏ ghim' : 'Ghim',
            onSelect: () => actions.setPinned(row.id, !pinned),
          },
          { kind: 'separator' },
          { label: 'Xoá', icon: 'trash', danger: true, onSelect: () => actions.remove(row.id) },
        ]}
      />
    </li>
  );
}
