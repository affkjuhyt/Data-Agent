import { Avatar } from '../../design-system/Avatar';
import { Icon } from '../../design-system/Icon';
import { Menu } from '../../design-system/Menu';
import { routePath } from '../../routePath';

/*
 * The bar above the viewer sidebar: Data Space, the command field, the bell and the avatar.
 * The six areas used to live here. They are doors in the sidebar now, and ⌘K still reaches
 * every screen. A waiting review shows as one link, because that queue is not a sidebar door
 * for someone who only asks.
 */
interface Workspace {
  id: string;
  name: string;
}

export function AppTopBar({
  needsYouCount,
  runningAgents,
  workspaceName,
  workspaces,
  onWorkspace,
  onOpenCommand,
  onOpenNotifications,
  onOpenNeedsYou,
  onOpenAccount,
  onLogout,
  userName,
}: {
  needsYouCount?: number;
  /** Hidden until there is a source for it; never show a made-up number. */
  runningAgents?: number;
  workspaceName: string;
  workspaces: Workspace[];
  onWorkspace: (id: string) => void;
  onOpenCommand: () => void;
  onOpenNotifications?: () => void;
  onOpenNeedsYou?: () => void;
  /** Avatar menu: a Cài đặt page (PROFILE, NOTIFICATIONS, SHORTCUTS) or sign-out. */
  onOpenAccount?: (page: string) => void;
  onLogout?: () => void;
  userName: string;
}) {
  return (
    <header className="sticky top-0 z-[var(--z-topbar)] flex h-14 shrink-0 items-center gap-da-lg border-b border-border bg-card px-da-xl max-[767px]:h-12 max-[767px]:gap-da-md max-[767px]:px-da-lg">
      <div className="flex shrink-0 items-center gap-da-md max-[767px]:min-w-0 max-[767px]:flex-1">
        <span className="inline-flex size-6 items-center justify-center rounded-md bg-primary text-primary-foreground max-[767px]:hidden">
          <Icon name="agent" />
        </span>
        <span className="font-serif text-foreground da-heading-3 max-[1023px]:hidden">Data Agent</span>
        <span className="text-border-strong da-body max-[1023px]:hidden" aria-hidden>
          /
        </span>
        <WorkspaceSwitcher name={workspaceName} workspaces={workspaces} onSelect={onWorkspace} />
      </div>

      {needsYouCount !== undefined && needsYouCount > 0 && (
        <a
          href={routePath('needs-you')}
          onClick={(event) => {
            if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            onOpenNeedsYou?.();
          }}
          className="inline-flex shrink-0 items-center gap-da-sm rounded-md px-da-md py-da-xs text-foreground da-label hover:bg-subtle"
        >
          Cần bạn
          <span
            className="rounded-full bg-warning px-da-xs text-primary-foreground da-label"
            aria-label={`${needsYouCount} việc chờ bạn`}
          >
            {needsYouCount}
          </span>
        </a>
      )}

      <span className="min-w-2.5 flex-1 max-[767px]:hidden" aria-hidden />

      <button
        type="button"
        onClick={onOpenCommand}
        aria-label="Mở bảng lệnh (⌘K)"
        className="flex h-8 w-[260px] shrink-0 items-center gap-da-sm rounded-md bg-subtle px-da-md text-left max-[1439px]:w-auto max-[767px]:hidden"
      >
        <Icon name="search" className="text-muted-foreground" />
        <span className="flex-1 truncate text-muted-foreground da-body-small max-[1439px]:hidden">
          Hỏi agent hoặc tìm…
        </span>
        <kbd className="rounded-sm border border-border px-da-xs text-muted-foreground da-mono">
          ⌘K
        </kbd>
      </button>

      {runningAgents !== undefined && runningAgents > 0 && (
        <span className="inline-flex shrink-0 items-center gap-da-sm rounded-full bg-accent px-da-md py-da-xs text-primary da-label max-[1023px]:hidden">
          <span className="size-1.5 rounded-full bg-primary" aria-hidden />
          {runningAgents} agent đang chạy
        </span>
      )}

      <button
        type="button"
        onClick={onOpenNotifications}
        aria-label="Thông báo"
        className="inline-flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-subtle"
      >
        <Icon name="bell" />
      </button>
      <Menu
        label="Tài khoản"
        trigger={<Avatar name={userName} />}
        items={[
          { label: 'Hồ sơ', icon: 'users', onSelect: () => onOpenAccount?.('PROFILE') },
          { label: 'Thông báo', icon: 'bell', onSelect: () => onOpenAccount?.('NOTIFICATIONS') },
          { label: 'Phím tắt', onSelect: () => onOpenAccount?.('SHORTCUTS') },
          { kind: 'separator' },
          { label: 'Đăng xuất', onSelect: () => onLogout?.() },
        ]}
      />
    </header>
  );
}

/*
 * The Data Space switcher is the design system's Menu (React Aria): it closes on Esc or a
 * click outside, moves with the arrow keys and returns focus to its button.
 */
function WorkspaceSwitcher({
  name,
  workspaces,
  onSelect,
}: {
  name: string;
  workspaces: Workspace[];
  onSelect: (id: string) => void;
}) {
  if (workspaces.length <= 1)
    return <span className="flex items-center text-foreground da-body-strong">{name}</span>;
  return (
    <Menu
      // The button names the current Data Space, as its text shows; the menu is named after it.
      label={`Data Space: ${name}`}
      triggerKind="custom"
      trigger={
        <>
          {name}
          <Icon name="chevron-down" className="text-muted-foreground" />
        </>
      }
      triggerClassName="flex items-center gap-da-xs text-foreground da-body-strong"
      placement="bottom start"
      items={workspaces.map((ws) => ({
        label: ws.name,
        selected: ws.name === name,
        onSelect: () => onSelect(ws.id),
      }))}
    />
  );
}
