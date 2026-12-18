import { useEffect, useMemo, useState } from 'react';
import {
  Autocomplete,
  Dialog,
  Header,
  Input,
  ListBox,
  ListBoxItem,
  ListBoxSection,
  Modal,
  ModalOverlay,
  TextField,
} from 'react-aria-components';
import { fold, folds } from '../../lib/fold';
import { cn } from '../../lib/utils';
import { Icon, type IconName } from '../../design-system/Icon';
import { railFor, visibleRails, type Surface } from '../../constants';
import { AREAS, type AreaId } from './areas';

/*
 * "v3.1 · Chi tiết · Command palette" (2072:4148): a 680px panel 120px from the top over a 32%
 * scrim. Input row (agent mark, mono text, ↵ key), a list with Overline group headers and
 * 6×8 rows, a 260px preview on subtle saying what the selected command will do, and a footer
 * of the shortcuts. ↑/↓ move, Enter runs, Esc closes.
 *
 * React Aria's Modal, Dialog and Autocomplete over a ListBox: the focus stays inside while it is
 * open and goes back to what opened it, and the list is driven from the field. Matching ignores
 * case and Vietnamese marks ("trang chu" finds "Trang chủ"); a slash command matches its start.
 *
 * Only commands that land on a working screen are listed; "/giao" (hand a task to an agent)
 * arrives with the agent task API.
 */
interface Command {
  id: string;
  group: 'Lệnh' | 'Đi tới';
  label: string;
  icon: IconName;
  slash?: string;
  preview: string;
  area: AreaId;
  page?: string;
  query?: Record<string, string>;
}

/** Actions; the screens themselves come from the rails (goTo). */
const ACTIONS: Command[] = [
  {
    id: 'ask',
    group: 'Lệnh',
    label: 'Hỏi trong phiên mới',
    icon: 'chat',
    slash: '/hoi',
    preview:
      'Mở Hỏi đáp; agent trả lời bằng số liệu đã chứng nhận, tài liệu có trích dẫn hoặc dự báo có khoảng tin cậy, và hỏi lại khi câu hỏi mơ hồ.',
    area: 'analyst',
    page: 'ASK',
  },
  {
    id: 'review',
    group: 'Lệnh',
    label: 'Mở yêu cầu cần bạn',
    icon: 'approve',
    slash: '/duyet',
    preview: 'Mở các việc agent đang chờ bạn quyết định.',
    area: 'home',
    query: { inbox: 'open' },
  },
  {
    id: 'agent',
    group: 'Lệnh',
    label: 'Mở đội agent',
    icon: 'agent',
    slash: '/agent',
    preview: 'Xem agent nào đang chạy, đang chờ, hoặc lỗi.',
    area: 'agents',
    page: 'TEAM',
  },
];

const AREA_ICON: Record<AreaId, IconName> = {
  home: 'home',
  agents: 'agent',
  analyst: 'chart',
  data: 'database',
  admin: 'settings',
  account: 'settings',
};

const AREA_PREVIEW: Partial<Record<AreaId, string>> = {
  home: 'Việc cần bạn, agent đang làm gì và dữ liệu hôm nay.',
  agents: 'Đội agent, lượt chạy, đánh giá và kỹ năng.',
  analyst: 'Hỏi đáp, dashboard, khám phá, dự báo, theo dõi và báo cáo.',
  data: 'Nguồn đã kết nối, dữ liệu đã chuẩn bị và định nghĩa nghiệp vụ.',
  admin: 'Người dùng, quyền, mô hình AI và nhật ký.',
};

/*
 * "Đi tới": every app and every rail screen the viewer may open, built from the
 * rails the shell draws (railFor). A hand-written list of four had left most screens out of ⌘K
 * and could drift from the rails.
 */
function goTo(capabilities: string[], surface: Surface): Command[] {
  return AREAS.filter((area) => !area.hidden).flatMap((area) => [
    {
      id: `go:${area.id}`,
      group: 'Đi tới' as const,
      label: area.label,
      icon: AREA_ICON[area.id],
      preview: AREA_PREVIEW[area.id] ?? area.label,
      area: area.id,
    },
    ...(railFor(visibleRails(area.id, surface), capabilities) ?? []).flatMap((group) =>
      group.items.map((item) => ({
        id: `go:${area.id}:${item.id}`,
        group: 'Đi tới' as const,
        label: item.label,
        icon: AREA_ICON[area.id],
        preview: group.label === area.label ? area.label : `${area.label} › ${group.label}`,
        area: area.id,
        page: item.id,
      })),
    ),
  ]);
}

const GROUPS: Command['group'][] = ['Lệnh', 'Đi tới'];

// A command matches by its name (any part, marks ignored) or by the start of its slash command.
const matches = (command: Command, query: string) => {
  const q = query.trim();
  return !q || folds(command.label, q) || Boolean(command.slash?.startsWith(fold(q)));
};

/** Reports which command has the list's (virtual) focus, so the preview can say what it does. */
function FocusReport({
  id,
  focused,
  onFocus,
}: {
  id: string;
  focused: boolean;
  onFocus: (id: string) => void;
}) {
  useEffect(() => {
    if (focused) onFocus(id);
  }, [focused, id, onFocus]);
  return null;
}

export function CommandPalette({
  capabilities,
  surface = 'ask',
  open,
  onClose,
  onNavigate,
}: {
  /** What the viewer holds (the shell's): a rail screen they may not open is not offered. */
  capabilities: string[];
  /** Which rail the shell is drawing. Defaults to the asker rail. */
  surface?: Surface;
  open: boolean;
  onClose: () => void;
  onNavigate: (area: AreaId, page?: string, query?: Record<string, string>) => void;
}) {
  const [query, setQuery] = useState('');
  const commands = useMemo(
    () => [...ACTIONS, ...goTo(capabilities, surface)],
    [capabilities, surface],
  );
  const byId = useMemo(() => new Map(commands.map((c) => [c.id, c])), [commands]);
  const [focusedId, setFocusedId] = useState<string>(ACTIONS[0].id);

  useEffect(() => {
    if (!open) return;
    setQuery('');
    setFocusedId(ACTIONS[0].id);
  }, [open]);

  const shown = commands.filter((c) => matches(c, query));
  const selected = shown.find((c) => c.id === focusedId) ?? shown[0];
  const run = (id: string) => {
    const command = byId.get(id);
    if (command) onNavigate(command.area, command.page, command.query);
  };

  return (
    <ModalOverlay
      isOpen={open}
      isDismissable
      onOpenChange={(next) => !next && onClose()}
      className="fixed inset-0 z-[var(--z-dialog)] bg-foreground/[0.32]"
    >
      <Modal className="absolute left-1/2 top-[120px] w-[680px] max-w-[calc(100vw-32px)] -translate-x-1/2">
        <Dialog
          aria-label="Bảng lệnh"
          className="flex flex-col overflow-hidden rounded-lg border border-border bg-card shadow-lg outline-none"
        >
          <Autocomplete
            inputValue={query}
            onInputChange={setQuery}
            filter={(text, input) => {
              const command = byId.get(text);
              return command ? matches(command, input) : folds(text, input);
            }}
          >
            <TextField
              aria-label="Lệnh"
              autoFocus
              className="flex items-center gap-da-md border-b border-border px-da-xl py-da-lg"
            >
              <Icon name="agent" className="text-primary" />
              <Input
                placeholder="Gõ lệnh hoặc tên màn hình…"
                className="min-w-0 flex-1 bg-transparent text-foreground outline-none da-mono placeholder:text-muted-foreground focus-visible:shadow-none"
              />
              <kbd className="rounded-sm border border-border px-da-sm py-da-xs text-muted-foreground da-mono">
                ↵
              </kbd>
            </TextField>

            <div className="flex min-h-0">
              <ListBox
                aria-label="Lệnh"
                onAction={(key) => run(String(key))}
                renderEmptyState={() => (
                  <p className="px-da-md py-da-sm text-muted-foreground da-body-small">
                    Không có lệnh nào khớp “{query}”.
                  </p>
                )}
                className="flex max-h-[360px] min-w-0 flex-1 flex-col gap-da-xs overflow-y-auto p-da-md outline-none"
              >
                {GROUPS.map((group) => (
                  <ListBoxSection key={group} id={group} className="flex flex-col gap-da-xs">
                    <Header className="px-da-md uppercase text-muted-foreground da-overline">
                      {group}
                    </Header>
                    {commands
                      .filter((c) => c.group === group)
                      .map((command) => (
                        <ListBoxItem
                          key={command.id}
                          id={command.id}
                          textValue={command.id}
                          className={({ isFocused }) =>
                            cn(
                              'flex cursor-pointer items-center gap-da-md rounded-md px-da-md py-da-sm outline-none',
                              isFocused
                                ? 'bg-subtle text-primary da-body-strong'
                                : 'text-foreground da-body-small',
                            )
                          }
                        >
                          {({ isFocused }) => (
                            <>
                              <FocusReport
                                id={command.id}
                                focused={isFocused}
                                onFocus={setFocusedId}
                              />
                              <Icon
                                name={command.icon}
                                className={isFocused ? 'text-primary' : 'text-muted-foreground'}
                              />
                              <span className="min-w-0 flex-1 truncate">{command.label}</span>
                              {command.slash && (
                                <span className="text-muted-foreground da-mono">
                                  {command.slash}
                                </span>
                              )}
                            </>
                          )}
                        </ListBoxItem>
                      ))}
                  </ListBoxSection>
                ))}
              </ListBox>
              {selected && (
                <aside className="flex w-[260px] shrink-0 flex-col gap-da-sm border-l border-border bg-subtle p-da-lg max-[719px]:hidden">
                  <span className="text-muted-foreground da-label">{selected.label}</span>
                  <p className="text-foreground da-body-small">{selected.preview}</p>
                </aside>
              )}
            </div>
          </Autocomplete>

          <footer className="flex gap-da-lg whitespace-nowrap border-t border-border bg-subtle px-da-xl py-da-sm text-muted-foreground da-caption">
            <span>/ lệnh</span>
            <span>↑↓ chọn</span>
            <span>↵ mở</span>
            <span>Esc đóng</span>
          </footer>
        </Dialog>
      </Modal>
    </ModalOverlay>
  );
}
